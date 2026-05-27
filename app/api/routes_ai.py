from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.ai.coin_selector import get_current_pool
from app.core.runtime_state import is_kill_switch_on, set_kill_switch
from app.core.timeutil import kst_str
from app.web.templating import templates

router = APIRouter()


@router.get("/pool", response_class=HTMLResponse)
async def pool_page(request: Request) -> HTMLResponse:
    entries = await get_current_pool()
    pool = [
        {
            "ticker": e.ticker,
            "rank": e.rank,
            "reason": e.reason,
            "symbol": e.ticker.replace("KRW-", ""),
        }
        for e in entries
    ]
    batch_ts = entries[0].batch_ts if entries else None
    return templates.TemplateResponse(
        request, "pool.html",
        {
            "title": "Coin Pool",
            "pool": pool,
            "batch_ts": kst_str(batch_ts, "%Y-%m-%d %H:%M") if batch_ts else None,
        },
    )


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request) -> HTMLResponse:
    from app.core import scheduler
    from config.settings import settings as cfg

    return templates.TemplateResponse(
        request, "settings.html",
        {
            "title": "Settings",
            "cfg": cfg,
            "jobs": scheduler.list_jobs(),
            "kill_switch": is_kill_switch_on(),
        },
    )


@router.post("/settings/kill-switch")
async def toggle_kill_switch(on: str = Form(...)) -> RedirectResponse:
    set_kill_switch(on.lower() in ("1", "true", "on", "yes"))
    return RedirectResponse(url="/settings", status_code=303)


@router.post("/scheduler/run/{job_id}")
async def run_job_now(job_id: str) -> RedirectResponse:
    from app.core import scheduler
    scheduler.trigger_now(job_id)
    return RedirectResponse(url="/settings", status_code=303)
