"""포트폴리오 평가 및 스냅샷 적재."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import httpx
from loguru import logger
from sqlalchemy import select

from app.core import upbit_client
from app.core.db import SessionLocal
from app.core.timeutil import kst_str
from app.models.portfolio import PortfolioSnapshot
from app.trader.executor import sync_all_positions

UPBIT_TICKER_URL = "https://api.upbit.com/v1/ticker"


async def evaluate_portfolio() -> dict:
    """Upbit 잔고 동기화 후, 현재 평가금/현금/포지션가치 계산."""
    await sync_all_positions()
    balances = await upbit_client.get_balances()

    cash = 0.0
    holdings: list[dict] = []
    coin_currencies = []
    for b in balances:
        cur = b.get("currency", "")
        bal = float(b.get("balance", 0)) + float(b.get("locked", 0))
        if cur == "KRW":
            cash = bal
        elif bal > 0:
            coin_currencies.append(cur)
            holdings.append({
                "ticker": f"KRW-{cur}",
                "qty": bal,
                "avg_price": float(b.get("avg_buy_price", 0)),
            })

    pos_value = 0.0
    if holdings:
        tickers = [h["ticker"] for h in holdings]
        prices = await upbit_client.get_current_price(tickers)
        if isinstance(prices, (int, float)):  # 단일 요청이면 float
            prices = {tickers[0]: float(prices)}
        elif prices is None:
            prices = {}
        for h in holdings:
            cur_price = float((prices or {}).get(h["ticker"], 0))
            h["current_price"] = cur_price
            h["value_krw"] = cur_price * h["qty"]
            h["cost_krw"] = h["avg_price"] * h["qty"]
            h["gain_krw"] = h["value_krw"] - h["cost_krw"]
            h["pnl_pct"] = ((cur_price - h["avg_price"]) / h["avg_price"] * 100) if h["avg_price"] > 0 else 0
            pos_value += h["value_krw"]

    total = cash + pos_value
    return {
        "cash_krw": cash,
        "position_value_krw": pos_value,
        "total_value_krw": total,
        "holdings": holdings,
    }


async def record_snapshot() -> PortfolioSnapshot:
    snap = await evaluate_portfolio()
    async with SessionLocal() as s:
        row = PortfolioSnapshot(
            cash_krw=snap["cash_krw"],
            position_value_krw=snap["position_value_krw"],
            total_value_krw=snap["total_value_krw"],
        )
        s.add(row)
        await s.commit()
        await s.refresh(row)
    logger.info(
        "snapshot: cash={:.0f} pos={:.0f} total={:.0f}",
        snap["cash_krw"], snap["position_value_krw"], snap["total_value_krw"],
    )
    return row


async def _fetch_ticker_change(tickers: list[str]) -> dict[str, float]:
    """24h 변동률 (%) 배치 조회."""
    if not tickers:
        return {}
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(UPBIT_TICKER_URL, params={"markets": ",".join(tickers)})
            r.raise_for_status()
            return {
                row["market"]: float(row.get("signed_change_rate", 0)) * 100
                for row in r.json()
            }
    except Exception as e:
        logger.warning("ticker change 조회 실패: {}", e)
        return {}


async def _fetch_sparkline(ticker: str, interval: str = "minute5", count: int = 60) -> list[float]:
    """미니차트용 종가 시계열."""
    try:
        df = await upbit_client.get_ohlcv(ticker, interval, count)
        if df is None or len(df) == 0:
            return []
        return [round(float(v), 6) for v in df["close"].tolist()]
    except Exception as e:
        logger.warning("ohlcv 조회 실패 {}: {}", ticker, e)
        return []


async def _enrich_holdings(holdings: list[dict]) -> list[dict]:
    """각 보유 코인에 24h 변동률 + 5시간 sparkline 추가."""
    if not holdings:
        return holdings
    tickers = [h["ticker"] for h in holdings]
    changes_task = _fetch_ticker_change(tickers)
    spark_tasks = [_fetch_sparkline(t) for t in tickers]
    changes, *sparks = await asyncio.gather(changes_task, *spark_tasks)
    for h, spark in zip(holdings, sparks):
        h["change_24h_pct"] = round(changes.get(h["ticker"], 0), 2)
        h["sparkline"] = spark
        h["symbol"] = h["ticker"].replace("KRW-", "")
    return holdings


async def get_dashboard_stats() -> dict:
    """대시보드 카드용 통계."""
    snap = await evaluate_portfolio()
    snap["holdings"] = await _enrich_holdings(snap["holdings"])
    current_total = snap["total_value_krw"]

    # 입금/출금 감지: 마지막 스냅샷과 현재가 너무 다르면 즉시 새 스냅샷 적재
    async with SessionLocal() as s:
        latest_row = await s.execute(
            select(PortfolioSnapshot).order_by(PortfolioSnapshot.ts.desc()).limit(1)
        )
        last_snap = latest_row.scalar_one_or_none()

    diverged = (
        last_snap is None
        or abs(current_total - last_snap.total_value_krw) > max(5_000, current_total * 0.5)
    )
    if diverged:
        await record_snapshot()
        logger.info("cash flow 감지 → 새 스냅샷 적재 (last={}, now={:.0f})",
                    last_snap.total_value_krw if last_snap else None, current_total)

    # 오늘 첫 스냅샷 → 현재 비교 = 오늘 수익률
    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    async with SessionLocal() as s:
        row = await s.execute(
            select(PortfolioSnapshot)
            .where(PortfolioSnapshot.ts >= today_start)
            .order_by(PortfolioSnapshot.ts)
            .limit(1)
        )
        first_today = row.scalar_one_or_none()

    today_pnl_pct = 0.0
    baseline_unstable = False  # 입금/출금으로 베이스라인 의미 없음
    if first_today is None or first_today.total_value_krw < 1000:
        baseline_unstable = True
    else:
        diff_ratio = abs(current_total - first_today.total_value_krw) / first_today.total_value_krw
        if diff_ratio > 2.0:  # 200% 이상 차이 → 입금/출금으로 판정
            baseline_unstable = True
        else:
            today_pnl_pct = (
                (current_total - first_today.total_value_krw)
                / first_today.total_value_krw * 100
            )

    return {
        "total_value_krw": current_total,
        "cash_krw": snap["cash_krw"],
        "position_value_krw": snap["position_value_krw"],
        "today_pnl_pct": today_pnl_pct,
        "baseline_unstable": baseline_unstable,
        "open_positions": len(snap["holdings"]),
        "holdings": snap["holdings"],
    }


async def get_pnl_series(hours: int = 12) -> dict:
    """최근 N시간 스냅샷 → Chart.js 형식. 입금/출금으로 인한 갑작스런 변화 이전 데이터는 필터링."""
    cutoff = datetime.utcnow() - timedelta(hours=hours)
    async with SessionLocal() as s:
        rows = await s.execute(
            select(PortfolioSnapshot)
            .where(PortfolioSnapshot.ts >= cutoff)
            .order_by(PortfolioSnapshot.ts)
        )
        snaps = list(rows.scalars().all())
    if not snaps:
        return {"labels": [], "values": []}

    # 가장 최근값 기준 1% 미만은 잡음(입금 전 잔돈)으로 간주, 차트에서 제거
    latest = snaps[-1].total_value_krw
    threshold = max(100.0, latest * 0.01)
    snaps = [s for s in snaps if s.total_value_krw >= threshold]

    return {
        "labels": [kst_str(s.ts, "%H:%M") for s in snaps],
        "values": [s.total_value_krw for s in snaps],
    }
