"""Upbit client smoke test — auth 없이 동작하는 조회 함수 검증.

실주문 함수(buy/sell)는 실제 돈이 나가므로 자동 테스트하지 않음.
"""

import asyncio

import pytest

from app.core import upbit_client


@pytest.mark.asyncio
async def test_get_krw_markets():
    tickers = await upbit_client.get_krw_markets()
    assert isinstance(tickers, list)
    assert len(tickers) > 50  # Upbit KRW 마켓 100개 이상 있어야 정상
    assert "KRW-BTC" in tickers


@pytest.mark.asyncio
async def test_get_current_price_btc():
    price = await upbit_client.get_current_price("KRW-BTC")
    assert isinstance(price, (int, float))
    assert price > 1_000_000  # BTC는 100만원 넘음 항상


if __name__ == "__main__":
    async def main():
        tickers = await upbit_client.get_krw_markets()
        print(f"KRW markets: {len(tickers)} (sample: {tickers[:5]})")
        price = await upbit_client.get_current_price("KRW-BTC")
        print(f"BTC price: {price:,.0f} KRW")

    asyncio.run(main())
