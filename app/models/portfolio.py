from datetime import datetime

from sqlalchemy import DateTime, Float, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class Position(Base):
    """현재 보유 포지션 (코인당 1행, paper 모드도 동일하게 추적)."""

    __tablename__ = "positions"
    __table_args__ = (UniqueConstraint("ticker", name="uq_position_ticker"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    ticker: Mapped[str] = mapped_column(String(16), index=True)
    qty: Mapped[float] = mapped_column(Float, default=0.0)
    avg_price: Mapped[float] = mapped_column(Float, default=0.0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class PortfolioSnapshot(Base):
    """주기적 평가금 스냅샷 — PnL 차트/오늘 수익률 계산용."""

    __tablename__ = "portfolio_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    cash_krw: Mapped[float] = mapped_column(Float)
    position_value_krw: Mapped[float] = mapped_column(Float)
    total_value_krw: Mapped[float] = mapped_column(Float)
