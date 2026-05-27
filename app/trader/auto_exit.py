"""자동 손절/익절 — 보유 포지션을 짧은 주기로 스캔, 한계 도달 시 LLM 거치지 않고 즉시 매도."""

from __future__ import annotations

from loguru import logger

from app.core import upbit_client
from app.trader.executor import execute_sell
from app.trader.risk import get_open_positions
from config.settings import settings


async def check_and_force_exits() -> dict:
    """전체 보유 포지션 검사 → STOP_LOSS_PCT/TAKE_PROFIT_PCT 도달 시 즉시 SELL.

    매매 결정 LLM 과 독립적으로 작동 (LLM이 머뭇거리는 사이 코인이 갈리는 걸 방지).
    """
    positions = await get_open_positions()
    if not positions:
        return {"checked": 0, "exited": 0}

    tickers = [p.ticker for p in positions]
    prices = await upbit_client.get_current_price(tickers)
    if isinstance(prices, (int, float)) and len(tickers) == 1:
        prices = {tickers[0]: float(prices)}
    prices = prices or {}

    exited = 0
    for pos in positions:
        if pos.avg_price <= 0 or pos.qty <= 0:
            continue
        cur = float(prices.get(pos.ticker, 0))
        if cur <= 0:
            continue
        pnl_pct = (cur - pos.avg_price) / pos.avg_price * 100

        reason = None
        if pnl_pct <= settings.STOP_LOSS_PCT:
            reason = f"stop_loss {pnl_pct:+.2f}% <= {settings.STOP_LOSS_PCT}%"
        elif pnl_pct >= settings.TAKE_PROFIT_PCT:
            reason = f"take_profit {pnl_pct:+.2f}% >= +{settings.TAKE_PROFIT_PCT}%"

        if reason:
            logger.warning("AUTO-EXIT {} qty={} pnl={:+.2f}% → SELL ({})",
                           pos.ticker, pos.qty, pnl_pct, reason)
            await execute_sell(
                pos.ticker,
                pos.qty,
                ai_confidence=1.0,  # 강제 룰 → 신뢰도 1.0
                ai_reason=reason,
            )
            exited += 1

    return {"checked": len(positions), "exited": exited}
