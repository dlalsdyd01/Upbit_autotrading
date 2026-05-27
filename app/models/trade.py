from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Float, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class Trade(Base):
    __tablename__ = "trades"

    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    ticker: Mapped[str] = mapped_column(String(16), index=True)
    side: Mapped[str] = mapped_column(String(4))  # BUY | SELL
    qty: Mapped[float] = mapped_column(Float)
    price: Mapped[float] = mapped_column(Float)
    krw_amount: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(16), default="filled")  # filled|pending|failed

    # AI 컨텍스트
    ai_confidence: Mapped[Optional[float]] = mapped_column(Float, default=None)
    ai_reason: Mapped[Optional[str]] = mapped_column(String(512), default=None)

    # SELL 시 실현손익 (KRW). BUY/blocked 는 None.
    realized_pnl_krw: Mapped[Optional[float]] = mapped_column(Float, default=None)

    # 실주문 응답 보관 (json string)
    upbit_uuid: Mapped[Optional[str]] = mapped_column(String(64), default=None)


Index("ix_trade_ticker_ts", Trade.ticker, Trade.ts)
