"""APScheduler 비동기 스케줄러 — 주기 작업 등록/시작/정지."""

from __future__ import annotations

from datetime import datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from loguru import logger

from app.ai.coin_selector import refresh_pool
from app.ai.trade_decider import decide_and_execute
from app.sentiment.scorer import run_pipeline
from app.trader.auto_exit import check_and_force_exits
from app.trader.portfolio_service import record_snapshot
from config.settings import settings

_scheduler: AsyncIOScheduler | None = None


async def _news_job() -> None:
    try:
        stats = await run_pipeline()
        logger.info("news pipeline: {}", stats)
    except Exception as e:
        logger.exception("news pipeline failed: {}", e)


async def _pool_job() -> None:
    try:
        stats = await refresh_pool()
        logger.info("pool refresh: {}", stats)
    except Exception as e:
        logger.exception("pool refresh failed: {}", e)


async def _decide_job() -> None:
    try:
        stats = await decide_and_execute()
        logger.info("decide cycle: {}", stats)
    except Exception as e:
        logger.exception("decide cycle failed: {}", e)


async def _snapshot_job() -> None:
    try:
        await record_snapshot()
    except Exception as e:
        logger.exception("snapshot failed: {}", e)


async def _auto_exit_job() -> None:
    try:
        stats = await check_and_force_exits()
        if stats.get("exited", 0) > 0:
            logger.warning("auto-exit forced {} positions", stats["exited"])
    except Exception as e:
        logger.exception("auto-exit failed: {}", e)


def start() -> AsyncIOScheduler:
    global _scheduler
    if _scheduler is not None:
        return _scheduler

    sched = AsyncIOScheduler(timezone="Asia/Seoul")
    sched.add_job(
        _news_job,
        trigger=IntervalTrigger(minutes=settings.NEWS_CRAWL_INTERVAL_MIN),
        id="news_crawl",
        name=f"News crawl & sentiment (every {settings.NEWS_CRAWL_INTERVAL_MIN}m)",
        coalesce=True,
        max_instances=1,
    )
    sched.add_job(
        _pool_job,
        trigger=IntervalTrigger(minutes=settings.POOL_REFRESH_INTERVAL_MIN),
        id="pool_refresh",
        name=f"Coin pool refresh (every {settings.POOL_REFRESH_INTERVAL_MIN}m)",
        coalesce=True,
        max_instances=1,
    )
    sched.add_job(
        _decide_job,
        trigger=IntervalTrigger(minutes=settings.DECIDE_INTERVAL_MIN),
        id="trade_decide",
        name=f"Trade decide & execute (every {settings.DECIDE_INTERVAL_MIN}m)",
        coalesce=True,
        max_instances=1,
    )
    sched.add_job(
        _snapshot_job,
        trigger=IntervalTrigger(minutes=5),
        id="portfolio_snapshot",
        name="Portfolio snapshot (every 5m)",
        coalesce=True,
        max_instances=1,
    )
    sched.add_job(
        _auto_exit_job,
        trigger=IntervalTrigger(minutes=2),
        id="auto_exit",
        name=f"Auto stop-loss/take-profit (every 2m, {settings.STOP_LOSS_PCT}%/+{settings.TAKE_PROFIT_PCT}%)",
        coalesce=True,
        max_instances=1,
    )
    sched.start()
    _scheduler = sched
    logger.info(
        "scheduler started: news {}m, pool {}m, decide {}m, snapshot 5m, auto_exit 2m",
        settings.NEWS_CRAWL_INTERVAL_MIN,
        settings.POOL_REFRESH_INTERVAL_MIN,
        settings.DECIDE_INTERVAL_MIN,
    )
    return sched


async def shutdown() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
        logger.info("scheduler stopped")


def list_jobs() -> list[dict]:
    if _scheduler is None:
        return []
    return [
        {
            "id": j.id,
            "name": j.name,
            "next_run": j.next_run_time.isoformat() if j.next_run_time else None,
        }
        for j in _scheduler.get_jobs()
    ]


def trigger_now(job_id: str) -> bool:
    """잡의 다음 실행 시각을 '지금'으로 당김. 잡이 끝나면 원래 인터벌로 복귀."""
    if _scheduler is None:
        return False
    job = _scheduler.get_job(job_id)
    if job is None:
        return False
    _scheduler.modify_job(job_id, next_run_time=datetime.now(job.next_run_time.tzinfo) if job.next_run_time else datetime.now())
    logger.info("scheduler: {} triggered manually", job_id)
    return True
