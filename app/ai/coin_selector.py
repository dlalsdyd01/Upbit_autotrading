"""AI 코인 풀 선정 — Upbit 261개 KRW 마켓 → 상위 100개 후보 → LLM이 30개 선정."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

import httpx
from loguru import logger
from sqlalchemy import func, select

from app.core import upbit_client
from app.core.db import SessionLocal
from app.models.score import CoinPoolEntry, SentimentScore
from app.sentiment.analyzer import call_ollama
from config.settings import settings

UPBIT_TICKER_URL = "https://api.upbit.com/v1/ticker"
CANDIDATE_SIZE = 100  # Upbit 마켓 중 거래대금 상위 N개를 LLM에 후보로 제공


# LLM은 "왜 이 코인을 매매 후보로 뽑았는지" 한 줄 이유만 생성.
# 선정 자체는 _score_candidates() 로 결정적으로 한다 (작은 모델이 긴 JSON 못 만드는 문제 회피).
REASON_SYSTEM_PROMPT = """너는 한국 암호화폐 트레이딩 분석가다.

각 코인에 대해 **30자 이내 한국어 한 줄 이유**를 작성한다.
- 유동성/변동성/뉴스/감성 데이터 보고 판단
- 30자 넘기면 잘림

응답은 STRICT JSON, 다른 설명 금지:
{"reasons":{"KRW-BTC":"고유동성 메이저","KRW-ETH":"긍정 뉴스 흐름",...}}
입력에 나온 모든 ticker 에 대해 reasons 키를 채워라."""


def _score_candidate(c: dict) -> float:
    """결정적 점수: 유동성(주) + 변동성 적정구간 + 감성 가산."""
    import math

    vol = c.get("volume_24h_krw", 0)
    liq = math.log10(vol + 1) * 10  # 거래대금 1B → 90점, 100M → 80점

    volatility = c.get("volatility_24h_pct", 0)
    # 변동성 sweet spot: 2~15%
    if 2 <= volatility <= 15:
        vlt = 15
    elif volatility < 2:
        vlt = volatility * 3  # 너무 조용
    elif volatility <= 25:
        vlt = 15 - (volatility - 15)  # 약간 감점
    else:
        vlt = -10  # 30% 초과는 도박

    s_avg = c.get("sentiment_24h_avg")
    s_cnt = c.get("news_count_24h", 0)
    sent = 0.0
    if s_avg is not None:
        sent = s_avg * 10 + min(s_cnt, 5) * 2  # 긍정+뉴스 많을수록 가점

    return liq + vlt + sent


async def _fetch_ticker_stats(tickers: list[str]) -> list[dict[str, Any]]:
    """Upbit ticker API 배치 호출 (한 번에 ~100개씩)."""
    out: list[dict] = []
    async with httpx.AsyncClient(timeout=15) as client:
        for i in range(0, len(tickers), 100):
            batch = tickers[i : i + 100]
            try:
                r = await client.get(UPBIT_TICKER_URL, params={"markets": ",".join(batch)})
                r.raise_for_status()
                out.extend(r.json())
            except Exception as e:
                logger.warning("ticker batch {} 실패: {}", i, e)
    return out


async def _enrich_with_sentiment(
    candidates: list[dict], hours: int = 24
) -> list[dict]:
    """sentiment_scores 테이블에서 코인별 24h 평균/카운트를 붙임."""
    cutoff = datetime.utcnow() - timedelta(hours=hours)
    async with SessionLocal() as s:
        rows = await s.execute(
            select(
                SentimentScore.ticker,
                func.avg(SentimentScore.sentiment).label("avg_sent"),
                func.count(SentimentScore.id).label("cnt"),
                func.max(SentimentScore.impact_weight).label("max_w"),
            )
            .where(SentimentScore.ts >= cutoff)
            .group_by(SentimentScore.ticker)
        )
        sent_map = {r.ticker: (float(r.avg_sent), int(r.cnt), float(r.max_w)) for r in rows}

    impact_label = {0.5: "low", 1.0: "medium", 1.5: "high"}
    for c in candidates:
        s = sent_map.get(c["ticker"])
        if s:
            c["sentiment_24h_avg"] = round(s[0], 3)
            c["news_count_24h"] = s[1]
            c["impact_max"] = impact_label.get(s[2], "low")
        else:
            c["sentiment_24h_avg"] = None
            c["news_count_24h"] = 0
            c["impact_max"] = None
    return candidates


def _shape_candidate(raw: dict) -> dict:
    """Upbit ticker 응답에서 LLM에 필요한 필드만 추림."""
    high = float(raw.get("high_price", 0)) or 1
    low = float(raw.get("low_price", 0)) or 1
    volatility = (high - low) / low * 100 if low else 0
    return {
        "ticker": raw["market"],
        "price": float(raw.get("trade_price", 0)),
        "change_24h_pct": round(float(raw.get("signed_change_rate", 0)) * 100, 2),
        "volatility_24h_pct": round(volatility, 2),
        "volume_24h_krw": int(float(raw.get("acc_trade_price_24h", 0))),
    }


async def gather_market_data() -> list[dict]:
    tickers = await upbit_client.get_krw_markets()
    raw = await _fetch_ticker_stats(tickers)
    shaped = [_shape_candidate(r) for r in raw]
    shaped.sort(key=lambda x: x["volume_24h_krw"], reverse=True)
    top = shaped[:CANDIDATE_SIZE]
    return await _enrich_with_sentiment(top)


async def _save_pool(selected: list[dict]) -> int:
    """coin_pool 테이블에 새 배치로 저장. 기존 행은 유지 (이력 추적용)."""
    if not selected:
        return 0
    now = datetime.utcnow()
    async with SessionLocal() as s:
        for item in selected:
            s.add(
                CoinPoolEntry(
                    batch_ts=now,
                    ticker=item["ticker"],
                    rank=int(item.get("rank", 0)),
                    reason=str(item.get("reason", ""))[:512],
                )
            )
        await s.commit()
    return len(selected)


async def _generate_reasons_chunk(chunk: list[dict]) -> dict[str, str]:
    """LLM에 한 청크 보내고 {ticker: reason} 받음. 실패 시 빈 dict."""
    payload = json.dumps({"coins": chunk}, ensure_ascii=False)
    text = await call_ollama(
        REASON_SYSTEM_PROMPT,
        payload,
        json_mode=True,
        temperature=0.3,
        max_tokens=1500,
    )
    if not text:
        return {}
    try:
        data = json.loads(text)
        reasons = data.get("reasons", {})
        return {str(k): str(v)[:120] for k, v in reasons.items()}
    except json.JSONDecodeError as e:
        logger.warning("reason JSON 파싱 실패: {} | {}", e, text[:200])
        return {}


def _fallback_reason(c: dict) -> str:
    """LLM이 못 줬을 때 쓰는 정형 이유."""
    parts = []
    vol_b = c.get("volume_24h_krw", 0) / 1_000_000_000
    if vol_b >= 100:
        parts.append("초고유동성")
    elif vol_b >= 10:
        parts.append("고유동성")
    elif vol_b >= 1:
        parts.append("유동성 양호")
    v = c.get("volatility_24h_pct", 0)
    if 2 <= v <= 15:
        parts.append("적정 변동성")
    elif v > 15:
        parts.append(f"고변동({v:.0f}%)")
    s = c.get("sentiment_24h_avg")
    if s is not None and s > 0.2:
        parts.append(f"긍정 뉴스 {c.get('news_count_24h',0)}건")
    return ", ".join(parts) or "메이저 코인"


async def refresh_pool() -> dict:
    """1) 데이터 수집 → 2) 결정적 점수로 상위 N개 선정 → 3) LLM이 이유 생성 → 4) 저장."""
    candidates = await gather_market_data()
    if not candidates:
        return {"candidates": 0, "selected": 0}

    # 1. 결정적 점수로 정렬해서 상위 N
    scored = sorted(candidates, key=_score_candidate, reverse=True)
    top = scored[: settings.COIN_POOL_SIZE]

    # 2. LLM에 이유 생성 요청 (10개씩 청크)
    chunks = [top[i : i + 10] for i in range(0, len(top), 10)]
    reasons: dict[str, str] = {}
    for ch in chunks:
        slim = [
            {
                "ticker": c["ticker"],
                "volume_24h_krw": c["volume_24h_krw"],
                "volatility_24h_pct": c["volatility_24h_pct"],
                "change_24h_pct": c["change_24h_pct"],
                "sentiment_24h_avg": c.get("sentiment_24h_avg"),
                "news_count_24h": c.get("news_count_24h", 0),
            }
            for c in ch
        ]
        r = await _generate_reasons_chunk(slim)
        reasons.update(r)

    # 3. 최종 풀 구성 (LLM 빠진 코인은 fallback 이유 사용)
    cleaned = [
        {
            "ticker": c["ticker"],
            "rank": i,
            "reason": reasons.get(c["ticker"]) or _fallback_reason(c),
        }
        for i, c in enumerate(top, start=1)
    ]

    saved = await _save_pool(cleaned)
    llm_provided = sum(1 for c in top if c["ticker"] in reasons)
    logger.info(
        "pool refresh: {} candidates → top {} selected, LLM reasons {}/{}",
        len(candidates),
        saved,
        llm_provided,
        len(top),
    )
    return {
        "candidates": len(candidates),
        "selected": saved,
        "llm_reasons": llm_provided,
    }


async def get_current_pool() -> list[CoinPoolEntry]:
    """가장 최근 배치의 풀 반환."""
    async with SessionLocal() as s:
        latest = await s.execute(
            select(func.max(CoinPoolEntry.batch_ts))
        )
        batch_ts = latest.scalar()
        if batch_ts is None:
            return []
        rows = await s.execute(
            select(CoinPoolEntry)
            .where(CoinPoolEntry.batch_ts == batch_ts)
            .order_by(CoinPoolEntry.rank)
        )
        return list(rows.scalars().all())
