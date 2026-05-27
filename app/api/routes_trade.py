from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select

from app.core.db import SessionLocal
from app.core.timeutil import kst_str
from app.models.trade import Trade
from app.web.templating import templates

router = APIRouter()


@router.get("/trades", response_class=HTMLResponse)
async def trades_page(
    request: Request,
    show_all: bool = Query(False, description="True면 blocked/failed 포함"),
) -> HTMLResponse:
    async with SessionLocal() as s:
        # 카운트 (전체/실제매매/차단)
        counts_q = await s.execute(
            select(Trade.status, func.count(Trade.id)).group_by(Trade.status)
        )
        counts = {row[0]: row[1] for row in counts_q.all()}
        filled_n = counts.get("filled", 0)
        blocked_n = counts.get("blocked", 0)
        failed_n = counts.get("failed", 0)

        q = select(Trade).order_by(Trade.ts.desc()).limit(100)
        if not show_all:
            q = select(Trade).where(Trade.status == "filled").order_by(Trade.ts.desc()).limit(100)
        rows = await s.execute(q)
        trades = rows.scalars().all()
    items = []
    for t in trades:
        # 매도 손익률 계산: realized_pnl_krw / cost_basis * 100
        pnl_pct = None
        cost = None
        if t.side == "SELL" and t.realized_pnl_krw is not None and t.krw_amount > 0:
            cost = t.krw_amount - t.realized_pnl_krw
            if cost > 0:
                pnl_pct = t.realized_pnl_krw / cost * 100
        items.append({
            "ts": kst_str(t.ts, "%m-%d %H:%M:%S"),
            "ticker": t.ticker,
            "symbol": t.ticker.replace("KRW-", ""),
            "side": t.side,
            "qty": t.qty,
            "price": t.price,
            "krw_amount": t.krw_amount,
            "status": t.status,
            "ai_confidence": t.ai_confidence,
            "ai_reason": t.ai_reason or "",
            "realized_pnl_krw": t.realized_pnl_krw,
            "pnl_pct": pnl_pct,
        })
    return templates.TemplateResponse(
        request, "trades.html",
        {
            "title": "Trades",
            "trades": items,
            "total": len(items),
            "filled_n": filled_n,
            "blocked_n": blocked_n,
            "failed_n": failed_n,
            "show_all": show_all,
        },
    )
