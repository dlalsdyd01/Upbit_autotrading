"""Upbit API 래퍼. pyupbit 동기 API를 비동기 컨텍스트에서 안전하게 호출.

핵심 원칙:
- 실주문 전용 (paper 모드 없음)
- rate limit 보호용 asyncio.Semaphore (Upbit: 초당 주문 8회 / 조회 30회)
- 모든 호출은 to_thread 로 감싸 이벤트 루프 차단 방지
"""

from __future__ import annotations

import asyncio
from typing import Any

import pyupbit
from loguru import logger

from config.settings import settings

# Upbit rate limit (보수적으로):
#   - 주문 8회/초 → semaphore 4
#   - 조회 30회/초 → semaphore 10
_order_sem = asyncio.Semaphore(4)
_query_sem = asyncio.Semaphore(10)


def _client() -> pyupbit.Upbit:
    if not (settings.UPBIT_ACCESS_KEY and settings.UPBIT_SECRET_KEY):
        raise RuntimeError("UPBIT_ACCESS_KEY / UPBIT_SECRET_KEY 가 .env에 설정되지 않았습니다.")
    return pyupbit.Upbit(settings.UPBIT_ACCESS_KEY, settings.UPBIT_SECRET_KEY)


# ───────── 시세 / 마켓 (auth 불필요) ─────────

async def get_krw_markets() -> list[str]:
    """KRW 마켓 티커 전체 (예: ['KRW-BTC', 'KRW-ETH', ...])."""
    async with _query_sem:
        tickers = await asyncio.to_thread(pyupbit.get_tickers, fiat="KRW")
    return tickers or []


async def get_current_price(ticker: str | list[str]) -> float | dict[str, float] | None:
    async with _query_sem:
        return await asyncio.to_thread(pyupbit.get_current_price, ticker)


async def get_ohlcv(ticker: str, interval: str = "day", count: int = 7) -> Any:
    """캔들 데이터 (pandas DataFrame)."""
    async with _query_sem:
        return await asyncio.to_thread(pyupbit.get_ohlcv, ticker, interval, count)


async def get_orderbook(ticker: str) -> Any:
    """호가창. 단일 ticker 일 때 dict, 리스트면 list."""
    async with _query_sem:
        return await asyncio.to_thread(pyupbit.get_orderbook, ticker)


# ───────── 계좌 (auth 필요) ─────────

async def get_balances() -> list[dict]:
    """전체 잔고. KRW 포함."""
    async with _query_sem:
        return await asyncio.to_thread(lambda: _client().get_balances())


async def get_balance(ticker_or_currency: str = "KRW") -> float:
    async with _query_sem:
        return await asyncio.to_thread(lambda: _client().get_balance(ticker_or_currency))


# ───────── 주문 (auth 필요, 실주문) ─────────

async def buy_market_order(ticker: str, krw_amount: float) -> dict:
    """시장가 매수. krw_amount KRW 어치 매수."""
    if krw_amount < settings.MIN_ORDER_KRW:
        raise ValueError(f"주문금액 {krw_amount} < 최소 {settings.MIN_ORDER_KRW} KRW")
    async with _order_sem:
        logger.warning("LIVE BUY {} for {} KRW", ticker, krw_amount)
        return await asyncio.to_thread(lambda: _client().buy_market_order(ticker, krw_amount))


async def sell_market_order(ticker: str, qty: float) -> dict:
    """시장가 매도. qty 코인 매도."""
    async with _order_sem:
        logger.warning("LIVE SELL {} qty={}", ticker, qty)
        return await asyncio.to_thread(lambda: _client().sell_market_order(ticker, qty))


async def cancel_order(uuid: str) -> dict:
    async with _order_sem:
        return await asyncio.to_thread(lambda: _client().cancel_order(uuid))
