"""실주문 실행 + 포지션 동기화 + Trade 로그."""

from __future__ import annotations

import asyncio

from loguru import logger
from sqlalchemy import select

from app.core import upbit_client
from app.core.db import SessionLocal
from app.models.portfolio import Position
from app.models.trade import Trade
from app.trader.risk import can_buy, can_sell


async def _sync_position_from_upbit(ticker: str) -> Position | None:
    """Upbit 잔고에서 해당 코인 가져와서 positions 테이블 upsert.

    Upbit get_balances 응답의 currency는 'BTC' 형식. ticker는 'KRW-BTC'.
    """
    base = ticker.replace("KRW-", "")
    balances = await upbit_client.get_balances()
    target = next((b for b in balances if b.get("currency") == base), None)

    async with SessionLocal() as s:
        row = await s.execute(select(Position).where(Position.ticker == ticker))
        pos = row.scalar_one_or_none()

        if target is None or float(target.get("balance", 0)) <= 0:
            # 보유 0 → 행 있으면 qty/avg 0으로 비움 (delete 안 함, 이력 유지)
            if pos:
                pos.qty = 0.0
                pos.avg_price = 0.0
            await s.commit()
            return pos

        qty = float(target["balance"]) + float(target.get("locked", 0))
        avg = float(target.get("avg_buy_price", 0))
        if pos is None:
            pos = Position(ticker=ticker, qty=qty, avg_price=avg)
            s.add(pos)
        else:
            pos.qty = qty
            pos.avg_price = avg
        await s.commit()
        return pos


async def execute_buy(
    ticker: str,
    krw_amount: float,
    *,
    ai_confidence: float | None = None,
    ai_reason: str | None = None,
) -> Trade:
    """매수 실행. 리스크 통과 시 실제 Upbit 시장가 매수."""
    chk = await can_buy(ticker, krw_amount)
    if not chk.ok:
        logger.warning("BUY 차단 {} {} → {}", ticker, krw_amount, chk.reason)
        return await _log_trade(
            ticker, "BUY", 0, 0, krw_amount, "blocked",
            ai_confidence, f"blocked: {chk.reason}",
        )

    try:
        resp = await upbit_client.buy_market_order(ticker, krw_amount)
    except Exception as e:
        logger.exception("BUY 호출 실패: {}", e)
        return await _log_trade(
            ticker, "BUY", 0, 0, krw_amount, "failed",
            ai_confidence, f"api_error: {e}",
        )

    uuid = (resp or {}).get("uuid") if isinstance(resp, dict) else None
    err = (resp or {}).get("error") if isinstance(resp, dict) else None
    if err or not uuid:
        logger.warning("BUY 응답 이상 {}: {}", ticker, resp)
        return await _log_trade(
            ticker, "BUY", 0, 0, krw_amount, "failed",
            ai_confidence, str(resp)[:400],
        )

    await asyncio.sleep(1.5)  # 체결 대기 후 잔고 동기화
    pos = await _sync_position_from_upbit(ticker)
    qty = pos.qty if pos else 0
    price = (krw_amount / qty) if qty > 0 else 0

    return await _log_trade(
        ticker, "BUY", qty, price, krw_amount, "filled",
        ai_confidence, ai_reason, uuid,
    )


async def execute_sell(
    ticker: str,
    qty: float,
    *,
    ai_confidence: float | None = None,
    ai_reason: str | None = None,
) -> Trade:
    """매도 실행. qty 단위는 코인 수량."""
    chk = await can_sell(ticker, qty)
    if not chk.ok:
        logger.warning("SELL 차단 {} {} → {}", ticker, qty, chk.reason)
        return await _log_trade(
            ticker, "SELL", qty, 0, 0, "blocked",
            ai_confidence, f"blocked: {chk.reason}",
        )

    # 매도 직전 cost basis 기록 (평단 × 수량)
    async with SessionLocal() as s:
        row = await s.execute(select(Position).where(Position.ticker == ticker))
        pos = row.scalar_one_or_none()
    cost_basis = (pos.avg_price * qty) if pos and pos.avg_price > 0 else 0.0

    try:
        resp = await upbit_client.sell_market_order(ticker, qty)
    except Exception as e:
        logger.exception("SELL 호출 실패: {}", e)
        return await _log_trade(
            ticker, "SELL", qty, 0, 0, "failed",
            ai_confidence, f"api_error: {e}",
        )

    uuid = (resp or {}).get("uuid") if isinstance(resp, dict) else None
    if not uuid:
        return await _log_trade(
            ticker, "SELL", qty, 0, 0, "failed",
            ai_confidence, str(resp)[:400],
        )

    await asyncio.sleep(1.5)
    price = await upbit_client.get_current_price(ticker)
    price = float(price) if isinstance(price, (int, float)) else 0
    await _sync_position_from_upbit(ticker)
    krw_amount = qty * price
    realized = krw_amount - cost_basis  # 매도금 - 매입금 = 실현손익 (음수면 손실)

    return await _log_trade(
        ticker, "SELL", qty, price, krw_amount, "filled",
        ai_confidence, ai_reason, uuid,
        realized_pnl_krw=realized,
    )


async def _log_trade(
    ticker: str, side: str, qty: float, price: float, krw_amount: float,
    status: str, ai_conf: float | None, ai_reason: str | None,
    upbit_uuid: str | None = None,
    realized_pnl_krw: float | None = None,
) -> Trade:
    async with SessionLocal() as s:
        t = Trade(
            ticker=ticker, side=side, qty=qty, price=price, krw_amount=krw_amount,
            status=status, ai_confidence=ai_conf, ai_reason=ai_reason,
            upbit_uuid=upbit_uuid, realized_pnl_krw=realized_pnl_krw,
        )
        s.add(t)
        await s.commit()
        await s.refresh(t)
    logger.info("TRADE logged: {} {} {} qty={} price={} status={}", t.id, side, ticker, qty, price, status)
    return t


async def sync_all_positions() -> int:
    """Upbit 전체 잔고와 positions 테이블 동기화. 시작 시 1회 권장."""
    balances = await upbit_client.get_balances()
    synced = 0
    for b in balances:
        cur = b.get("currency")
        if not cur or cur == "KRW":
            continue
        bal = float(b.get("balance", 0)) + float(b.get("locked", 0))
        if bal <= 0:
            continue
        ticker = f"KRW-{cur}"
        async with SessionLocal() as s:
            row = await s.execute(select(Position).where(Position.ticker == ticker))
            pos = row.scalar_one_or_none()
            if pos is None:
                s.add(Position(ticker=ticker, qty=bal, avg_price=float(b.get("avg_buy_price", 0))))
            else:
                pos.qty = bal
                pos.avg_price = float(b.get("avg_buy_price", 0))
            await s.commit()
        synced += 1
    return synced
