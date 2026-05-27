from pathlib import Path

from loguru import logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from config.settings import PROJECT_ROOT, settings


class Base(DeclarativeBase):
    pass


_data_dir = PROJECT_ROOT / "data"
_data_dir.mkdir(parents=True, exist_ok=True)

engine = create_async_engine(settings.DATABASE_URL, echo=False, future=True)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def _migrate(conn) -> None:
    """SQLite 가벼운 ALTER 마이그레이션. 누락된 컬럼 추가."""
    migrations = [
        ("trades", "realized_pnl_krw", "FLOAT"),
    ]
    for table, col, col_type in migrations:
        info = await conn.execute(text(f"PRAGMA table_info({table})"))
        cols = {row[1] for row in info.fetchall()}
        if col not in cols:
            await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}"))
            logger.info("migrate: {} add column {}", table, col)


async def init_db() -> None:
    from app.models import news, portfolio, score, trade  # noqa: F401  (register tables)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await _migrate(conn)


def db_path() -> Path:
    return _data_dir / "upbit2.db"
