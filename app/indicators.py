"""기술 지표 4종: RSI, MACD, 호가창 비율, 김치 프리미엄. + CoinGecko trending."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import httpx
import pandas as pd
from loguru import logger

from app.core import upbit_client

BINANCE_TICKER_URL = "https://api.binance.com/api/v3/ticker/price"
COINGECKO_TRENDING_URL = "https://api.coingecko.com/api/v3/search/trending"


# ──────────────── RSI ────────────────

def rsi(closes: pd.Series, period: int = 14) -> float | None:
    """Wilder RSI. 70+ 과매수, 30- 과매도."""
    if len(closes) < period + 1:
        return None
    delta = closes.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = -delta.where(delta < 0, 0.0)
    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, 1e-9)
    return float((100 - (100 / (1 + rs))).iloc[-1])


# ──────────────── MACD ────────────────

def macd(closes: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[float, float, float] | None:
    """Return (macd_line, signal_line, histogram). histogram 양수면 상승 모멘텀."""
    if len(closes) < slow + signal:
        return None
    ema_fast = closes.ewm(span=fast, adjust=False).mean()
    ema_slow = closes.ewm(span=slow, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    hist = macd_line - signal_line
    return float(macd_line.iloc[-1]), float(signal_line.iloc[-1]), float(hist.iloc[-1])


# ──────────────── Orderbook imbalance ────────────────

async def orderbook_imbalance(ticker: str, depth: int = 10) -> float | None:
    """반환: -1 ~ +1. + 매수세 우세, - 매도세 우세."""
    try:
        ob = await upbit_client.get_orderbook(ticker)
        if isinstance(ob, list) and ob:
            ob = ob[0]
        units = (ob or {}).get("orderbook_units", [])[:depth]
        if not units:
            return None
        bid_krw = sum(float(u["bid_size"]) * float(u["bid_price"]) for u in units)
        ask_krw = sum(float(u["ask_size"]) * float(u["ask_price"]) for u in units)
        if bid_krw + ask_krw == 0:
            return None
        return round((bid_krw - ask_krw) / (bid_krw + ask_krw), 3)
    except Exception as e:
        logger.warning("orderbook {} 실패: {}", ticker, e)
        return None


# ──────────────── Kimchi premium ────────────────

class _BinanceCache:
    """전체 USDT 가격 한 번에 받아 30초 캐싱."""
    data: dict[str, float] = {}
    last: datetime | None = None
    ttl = timedelta(seconds=30)
    _lock = asyncio.Lock()

    @classmethod
    async def get_all(cls) -> dict[str, float]:
        async with cls._lock:
            if cls.last and datetime.utcnow() - cls.last < cls.ttl and cls.data:
                return cls.data
            try:
                async with httpx.AsyncClient(timeout=8) as client:
                    r = await client.get(BINANCE_TICKER_URL)
                    r.raise_for_status()
                    rows = r.json()
                cls.data = {row["symbol"]: float(row["price"]) for row in rows}
                cls.last = datetime.utcnow()
            except Exception as e:
                logger.warning("Binance ticker fetch 실패: {}", e)
        return cls.data


async def kimchi_premium_pct(ticker: str, usdt_krw: float | None = None) -> float | None:
    """김치 프리미엄(%) = (Upbit KRW가 / (Binance USDT가 × USDT-KRW)) - 1.

    + → 한국이 비쌈 (과열 신호), - → 한국이 저렴.
    Binance에 없는 코인은 None (김치코인 / 신규상장).
    """
    base = ticker.replace("KRW-", "")
    if base in ("USDT", "USDC"):
        return None

    binance = await _BinanceCache.get_all()
    binance_usdt = binance.get(f"{base}USDT")
    if not binance_usdt:
        return None

    upbit_krw = await upbit_client.get_current_price(ticker)
    if not upbit_krw:
        return None
    upbit_krw = float(upbit_krw)

    if usdt_krw is None:
        usdt_krw = await upbit_client.get_current_price("KRW-USDT")
        if not usdt_krw:
            return None
    usdt_krw = float(usdt_krw)

    fair = binance_usdt * usdt_krw
    if fair <= 0:
        return None
    return round((upbit_krw / fair - 1) * 100, 2)


# ──────────────── CoinGecko trending ────────────────

class _TrendingCache:
    """전 세계 검색 트렌드 상위 7개 코인. 5분 캐싱."""
    data: set[str] = set()
    last: datetime | None = None
    ttl = timedelta(minutes=5)
    _lock = asyncio.Lock()

    @classmethod
    async def get(cls) -> set[str]:
        async with cls._lock:
            if cls.last and datetime.utcnow() - cls.last < cls.ttl:
                return cls.data
            try:
                async with httpx.AsyncClient(timeout=8) as client:
                    r = await client.get(COINGECKO_TRENDING_URL)
                    r.raise_for_status()
                    coins = r.json().get("coins", [])
                symbols = {
                    c["item"]["symbol"].upper()
                    for c in coins
                    if c.get("item", {}).get("symbol")
                }
                cls.data = symbols
                cls.last = datetime.utcnow()
                logger.info("CoinGecko trending: {}", sorted(symbols))
            except Exception as e:
                logger.warning("CoinGecko trending fetch 실패: {}", e)
        return cls.data


async def is_trending(ticker: str) -> bool:
    """KRW-BTC → BTC 가 트렌딩 리스트에 있는지."""
    base = ticker.replace("KRW-", "").upper()
    trending = await _TrendingCache.get()
    return base in trending


async def get_trending_tickers() -> list[str]:
    """KRW-BTC 형식 리스트. (Upbit에 없는 코인도 포함될 수 있음 — 호출자가 검증)"""
    return [f"KRW-{s}" for s in sorted(await _TrendingCache.get())]


# ──────────────── 종합 (코인 1개 → 모든 지표) ────────────────

async def collect_all(ticker: str, usdt_krw: float | None = None) -> dict:
    """1개 코인에 대해 모든 지표 병렬 수집."""
    ohlcv = await upbit_client.get_ohlcv(ticker, "minute60", 60)
    rsi_val: float | None = None
    macd_hist: float | None = None
    if ohlcv is not None and len(ohlcv) > 0:
        rsi_val = rsi(ohlcv["close"])
        m = macd(ohlcv["close"])
        if m:
            macd_hist = m[2]

    ob_task = orderbook_imbalance(ticker)
    kp_task = kimchi_premium_pct(ticker, usdt_krw=usdt_krw)
    trending_task = is_trending(ticker)
    ob, kp, trending = await asyncio.gather(ob_task, kp_task, trending_task)

    return {
        "rsi_14": round(rsi_val, 1) if rsi_val is not None else None,
        "macd_hist": round(macd_hist, 4) if macd_hist is not None else None,
        "orderbook_imbalance": ob,
        "kimchi_premium_pct": kp,
        "is_trending": trending,
    }
