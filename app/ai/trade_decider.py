"""매매 결정 LLM. 풀의 각 코인에 대해 BUY/SELL/HOLD 판단 → executor 호출."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta
from typing import Any

import httpx
from loguru import logger
from sqlalchemy import func, select

from app.ai.coin_selector import UPBIT_TICKER_URL, get_current_pool
from app.core import upbit_client
from app.core.db import SessionLocal
from app.indicators import collect_all as collect_indicators
from app.models.portfolio import Position
from app.models.score import SentimentScore
from app.sentiment.analyzer import call_ollama
from app.trader.allocator import allocate_proportional, buy_score
from app.trader.executor import execute_buy, execute_sell
from app.trader.risk import _buys_total_today_krw, can_buy, get_open_positions
from config.settings import settings

DECIDE_SYSTEM_PROMPT = """너는 신중한 한국 암호화폐 단타 트레이더다.

주어진 한 코인의 현재 상황을 보고 BUY / SELL / HOLD 중 하나 결정.

지표 해석:
- sentiment_24h_avg: -1~+1. + 긍정 뉴스 흐름.
- rsi_14: 0~100. **70 이상 과매수(곧 조정 가능)** → BUY 보류. 30 이하 과매도 → BUY 적극.
- macd_hist: 양수면 상승 모멘텀 진행 중, 음수면 하락 모멘텀.
- orderbook_imbalance: -1~+1. **+0.2 이상이면 매수세 강함** → BUY 호재. -0.2 이하면 매도세 강함.
- kimchi_premium_pct: % 단위. **+3 이상이면 한국 과열** → BUY 자제. - 이거나 0 근처면 정상.
- is_trending: true 면 CoinGecko 글로벌 검색 트렌드 7개 안에 든 코인 (가산점).
- change_24h_pct: 24시간 등락률.
- pnl_pct: 보유 시 평단 대비 손익.

BUY 조건 (보유 안 한 코인, 모두 만족 시):
  ✓ sentiment_24h_avg > 0.15
  ✓ rsi_14 < 70 (또는 None)
  ✓ macd_hist >= 0 (또는 None)
  ✓ orderbook_imbalance >= 0 (또는 None)
  ✓ kimchi_premium_pct < 4 (또는 None)
  → 위 모두 만족이면 confidence 0.75~0.9, size_krw=max_position_krw

SELL 조건 (보유 코인):
  - pnl_pct <= stop_loss_pct OR pnl_pct >= take_profit_pct → 강한 신호
  - sentiment 급락, RSI 80+ + 매도세 강함 등 복합 신호
  → confidence 0.8 이상

애매하면 무조건 HOLD (confidence 0.5 이하).

응답은 STRICT JSON, 다른 설명 금지:
{"action":"BUY|SELL|HOLD","confidence":0.0~1.0,"size_krw":<숫자 or 0>,"reason":"한국어 30자 이내"}"""


async def _fetch_ticker_now(tickers: list[str]) -> dict[str, dict]:
    """Upbit ticker 현재 상태 배치."""
    out: dict[str, dict] = {}
    async with httpx.AsyncClient(timeout=10) as client:
        for i in range(0, len(tickers), 100):
            batch = tickers[i : i + 100]
            try:
                r = await client.get(UPBIT_TICKER_URL, params={"markets": ",".join(batch)})
                r.raise_for_status()
                for row in r.json():
                    out[row["market"]] = row
            except Exception as e:
                logger.warning("ticker fetch 실패: {}", e)
    return out


async def _get_sentiment(ticker: str, hours: int = 24) -> tuple[float | None, int]:
    cutoff = datetime.utcnow() - timedelta(hours=hours)
    async with SessionLocal() as s:
        row = await s.execute(
            select(
                func.avg(SentimentScore.sentiment),
                func.count(SentimentScore.id),
            )
            .where(SentimentScore.ticker == ticker, SentimentScore.ts >= cutoff)
        )
        avg, cnt = row.one()
    return (float(avg) if avg is not None else None, int(cnt or 0))


async def _decide_one(ticker: str, ctx: dict) -> dict | None:
    payload = json.dumps(ctx, ensure_ascii=False)
    text = await call_ollama(
        DECIDE_SYSTEM_PROMPT, payload, json_mode=True,
        temperature=0.1, max_tokens=200,
    )
    if not text:
        return None
    try:
        d = json.loads(text)
        return {
            "action": str(d.get("action", "HOLD")).upper(),
            "confidence": max(0.0, min(1.0, float(d.get("confidence", 0)))),
            "size_krw": float(d.get("size_krw", 0)),
            "reason": str(d.get("reason", ""))[:200],
        }
    except (json.JSONDecodeError, ValueError, TypeError) as e:
        logger.warning("decide JSON 파싱 실패 {}: {} | {}", ticker, e, text[:200])
        return None


async def decide_and_execute() -> dict:
    """풀 + 보유포지션 → 각각 매매 결정 → executor 호출."""
    pool = await get_current_pool()
    positions = await get_open_positions()
    pool_tickers = [p.ticker for p in pool]
    held_tickers = {p.ticker for p in positions}

    # 결정 대상: (1) 보유 중인 모든 코인 (SELL/HOLD 판단)
    #         + (2) 풀 상위 10개 중 미보유 (BUY/HOLD 판단)
    candidates: list[str] = []
    for t in pool_tickers[:10]:
        if t not in held_tickers and t not in candidates:
            candidates.append(t)
    for t in held_tickers:
        if t not in candidates:
            candidates.append(t)

    if not candidates:
        return {"considered": 0, "executed": 0}

    # KRW 잔고 부족이면 BUY 후보 전부 제거. SELL/HOLD 만 진행.
    from app.core import upbit_client

    krw_balance = await upbit_client.get_balance("KRW")
    can_buy_anything = krw_balance >= settings.MIN_ORDER_KRW
    if not can_buy_anything:
        logger.info("KRW 잔고 {:.0f} < {} → BUY 후보 제거", krw_balance, settings.MIN_ORDER_KRW)
        candidates = [t for t in candidates if t in held_tickers]
        if not candidates:
            return {"considered": 0, "executed": 0, "note": "no KRW balance, no positions"}

    tick_map = await _fetch_ticker_now(candidates)
    pos_map = {p.ticker: p for p in positions}

    # USDT/KRW 한 번만 받아서 김프 계산에 재사용
    try:
        usdt_krw_raw = await upbit_client.get_current_price("KRW-USDT")
        usdt_krw = float(usdt_krw_raw) if usdt_krw_raw else None
    except Exception:
        usdt_krw = None

    executed = 0
    by_action: dict[str, int] = {"BUY": 0, "SELL": 0, "HOLD": 0, "SKIP": 0}

    # 1차 패스: 각 코인 LLM 결정 수집. BUY 후보는 점수 매기고 모아서 비례 배분, 즉시 실행 X.
    buy_candidates: list[dict] = []  # {ticker, ctx, conf, reason, score}

    for ticker in candidates:
        tk = tick_map.get(ticker)
        if not tk:
            by_action["SKIP"] += 1
            continue

        price = float(tk.get("trade_price", 0))
        sent_avg, sent_cnt = await _get_sentiment(ticker)
        indicators = await collect_indicators(ticker, usdt_krw=usdt_krw)
        pos = pos_map.get(ticker)
        held = pos is not None and pos.qty > 0
        pnl_pct = ((price - pos.avg_price) / pos.avg_price * 100) if (held and pos.avg_price > 0) else None

        ctx: dict[str, Any] = {
            "ticker": ticker,
            "price": price,
            "change_24h_pct": round(float(tk.get("signed_change_rate", 0)) * 100, 2),
            "volume_24h_krw": int(float(tk.get("acc_trade_price_24h", 0))),
            "sentiment_24h_avg": round(sent_avg, 3) if sent_avg is not None else None,
            "news_count_24h": sent_cnt,
            "rsi_14": indicators["rsi_14"],
            "macd_hist": indicators["macd_hist"],
            "orderbook_imbalance": indicators["orderbook_imbalance"],
            "kimchi_premium_pct": indicators["kimchi_premium_pct"],
            "is_trending": indicators["is_trending"],
            "position": {
                "held": held,
                "qty": pos.qty if pos else 0,
                "avg_price": pos.avg_price if pos else 0,
                "pnl_pct": round(pnl_pct, 2) if pnl_pct is not None else None,
            },
            "risk": {
                "max_position_krw": settings.MAX_POSITION_KRW,
                "stop_loss_pct": settings.STOP_LOSS_PCT,
                "take_profit_pct": settings.TAKE_PROFIT_PCT,
            },
        }

        d = await _decide_one(ticker, ctx)
        if d is None:
            by_action["SKIP"] += 1
            continue

        action = d["action"]
        conf = d["confidence"]
        reason = d["reason"]
        by_action[action] = by_action.get(action, 0) + 1

        if conf < settings.DECIDE_CONFIDENCE_MIN:
            logger.info("{} {} conf={:.2f} 미만 → 건너뜀: {}", ticker, action, conf, reason)
            continue

        if action == "SELL" and held:
            # SELL은 즉시 전량 매도 (배분 없음)
            await execute_sell(ticker, pos.qty, ai_confidence=conf, ai_reason=reason)
            executed += 1
        elif action == "BUY" and not held:
            score = buy_score(ctx, conf)
            buy_candidates.append({"ticker": ticker, "ctx": ctx, "conf": conf, "reason": reason, "score": score})

        await asyncio.sleep(0.2)

    # 2차 패스: BUY 후보들 점수 비례 배분
    if buy_candidates:
        # 사용 가능 예산 = min(현금, 일일 한도 잔여, 남은 슬롯 × 1코인 한도)
        empty_slots = max(0, settings.MAX_POSITIONS - len(positions))
        if empty_slots <= 0:
            logger.info("BUY 후보 {}개 있으나 보유 {}/{} → 신규 매수 불가",
                        len(buy_candidates), len(positions), settings.MAX_POSITIONS)
        else:
            spent_today = await _buys_total_today_krw()
            budget_cash = krw_balance
            budget_daily = max(0, settings.MAX_TOTAL_KRW - spent_today)
            budget_slot = settings.MAX_POSITION_KRW * empty_slots
            budget = min(budget_cash, budget_daily, budget_slot)

            scores = {c["ticker"]: c["score"] for c in buy_candidates}
            allocations = allocate_proportional(
                scores,
                budget=budget,
                min_order=settings.MIN_ORDER_KRW,
                max_order=settings.MAX_POSITION_KRW,
                max_count=empty_slots,
            )
            logger.info(
                "BUY allocation: budget={:.0f} slots={} → {}",
                budget, empty_slots, {t: int(a) for t, a in allocations.items()},
            )

            ctx_by_ticker = {c["ticker"]: c for c in buy_candidates}
            for ticker, amount in allocations.items():
                c = ctx_by_ticker[ticker]
                await execute_buy(
                    ticker, amount,
                    ai_confidence=c["conf"],
                    ai_reason=f"score={c['score']:.2f} | {c['reason']}",
                )
                executed += 1
                await asyncio.sleep(0.3)

    logger.info("decide cycle: considered={}, actions={}, executed={}", len(candidates), by_action, executed)
    return {"considered": len(candidates), "by_action": by_action, "executed": executed}
