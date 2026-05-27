"""주문 전 리스크 게이트. 모든 BUY는 여기 통과해야 실제 주문 전송."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from loguru import logger
from sqlalchemy import func, select

from app.core.db import SessionLocal
from app.core.runtime_state import is_kill_switch_on
from app.models.portfolio import Position
from app.models.trade import Trade
from config.settings import settings


@dataclass
class RiskCheck:
    ok: bool
    reason: str = ""


async def get_open_positions() -> list[Position]:
    async with SessionLocal() as s:
        rows = await s.execute(select(Position).where(Position.qty > 0))
        return list(rows.scalars().all())


async def _buys_total_today_krw() -> float:
    cutoff = datetime.utcnow() - timedelta(hours=24)
    async with SessionLocal() as s:
        result = await s.execute(
            select(func.coalesce(func.sum(Trade.krw_amount), 0.0))
            .where(Trade.side == "BUY", Trade.ts >= cutoff, Trade.status == "filled")
        )
        return float(result.scalar() or 0.0)


async def _realized_pnl_today_krw() -> float:
    """오늘 실현손익. 매도 시 cost basis 기준으로 정확히 계산.

    Trade.realized_pnl_krw 는 SELL 시점에 (매도금액 - 평단×수량) 으로 기록됨.
    음수면 손실, 양수면 이익.

    구버전(컬럼 NULL)인 trades 는 0으로 간주 (과거 모호한 데이터 무시).
    """
    cutoff = datetime.utcnow() - timedelta(hours=24)
    async with SessionLocal() as s:
        result = await s.execute(
            select(func.coalesce(func.sum(Trade.realized_pnl_krw), 0.0))
            .where(
                Trade.side == "SELL",
                Trade.ts >= cutoff,
                Trade.status == "filled",
                Trade.realized_pnl_krw.is_not(None),
            )
        )
        return float(result.scalar() or 0.0)


async def can_buy(ticker: str, krw_amount: float) -> RiskCheck:
    if is_kill_switch_on():
        return RiskCheck(False, "KILL_SWITCH on")

    if krw_amount < settings.MIN_ORDER_KRW:
        return RiskCheck(False, f"주문금 {krw_amount:.0f} < 최소 {settings.MIN_ORDER_KRW:.0f}")

    if krw_amount > settings.MAX_POSITION_KRW:
        return RiskCheck(False, f"주문금 {krw_amount:.0f} > 코인당 한도 {settings.MAX_POSITION_KRW:.0f}")

    positions = await get_open_positions()
    held_tickers = {p.ticker for p in positions}

    if ticker not in held_tickers and len(positions) >= settings.MAX_POSITIONS:
        return RiskCheck(False, f"이미 {len(positions)}/{settings.MAX_POSITIONS} 코인 보유 중")

    spent = await _buys_total_today_krw()
    if spent + krw_amount > settings.MAX_TOTAL_KRW:
        return RiskCheck(
            False, f"24h 매수합 {spent:.0f} + {krw_amount:.0f} > {settings.MAX_TOTAL_KRW:.0f}"
        )

    pnl = await _realized_pnl_today_krw()
    if pnl < -settings.DAILY_LOSS_LIMIT_KRW:
        return RiskCheck(False, f"일일 손실 {-pnl:.0f} > 한도 {settings.DAILY_LOSS_LIMIT_KRW:.0f}")

    return RiskCheck(True)


async def can_sell(ticker: str, qty: float) -> RiskCheck:
    if qty <= 0:
        return RiskCheck(False, "매도 수량 0")
    async with SessionLocal() as s:
        row = await s.execute(select(Position).where(Position.ticker == ticker))
        pos = row.scalar_one_or_none()
    if pos is None or pos.qty < qty:
        return RiskCheck(False, f"보유 수량 부족 ({pos.qty if pos else 0} < {qty})")
    return RiskCheck(True)
