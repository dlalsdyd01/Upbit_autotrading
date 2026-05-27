from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from loguru import logger

from app.api import routes_ai, routes_coin, routes_dashboard, routes_news, routes_trade
from app.core import scheduler
from app.core.db import init_db
from config.settings import PROJECT_ROOT, settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.add(
        PROJECT_ROOT / "logs" / "app.log",
        rotation="10 MB",
        retention="14 days",
        enqueue=True,
    )
    logger.info("upbit2 starting (LIVE trading, max_position={} KRW)", settings.MAX_POSITION_KRW)
    await init_db()
    logger.info("DB ready at {}", settings.DATABASE_URL)
    scheduler.start()
    yield
    await scheduler.shutdown()
    logger.info("upbit2 shutting down")


def create_app() -> FastAPI:
    app = FastAPI(title="upbit2 — News-Sentiment Auto Trader", lifespan=lifespan)

    static_dir = Path(PROJECT_ROOT) / "app" / "web" / "static"
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    app.include_router(routes_dashboard.router)
    app.include_router(routes_trade.router)
    app.include_router(routes_news.router)
    app.include_router(routes_ai.router)
    app.include_router(routes_coin.router)

    return app


app = create_app()
