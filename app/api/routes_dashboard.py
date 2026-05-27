from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse

from app.core.runtime_state import is_kill_switch_on
from app.indicators import get_trending_tickers
from app.trader.portfolio_service import get_dashboard_stats, get_pnl_series
from app.web.templating import templates
from config.settings import settings

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
async def dashboard(request: Request) -> HTMLResponse:
    stats = await get_dashboard_stats()
    pnl = await get_pnl_series(hours=12)
    trending = await get_trending_tickers()
    trending_set = {t.replace("KRW-", "") for t in trending}
    for h in stats["holdings"]:
        h["is_trending"] = h["symbol"] in trending_set
    ctx = {
        "title": "Dashboard",
        "kill_switch": is_kill_switch_on(),
        "pool_size": settings.COIN_POOL_SIZE,
        "max_positions": settings.MAX_POSITIONS,
        "max_position_krw": settings.MAX_POSITION_KRW,
        "stats": stats,
        "pnl_labels": pnl["labels"],
        "pnl_values": pnl["values"],
        "trending": [t.replace("KRW-", "") for t in trending],
    }
    return templates.TemplateResponse(request, "dashboard.html", ctx)


@router.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok", "kill_switch": is_kill_switch_on()}


@router.get("/api/stats")
async def stats_json() -> JSONResponse:
    """대시보드가 주기적으로 폴링할 수 있는 JSON 엔드포인트."""
    return JSONResponse(await get_dashboard_stats())
