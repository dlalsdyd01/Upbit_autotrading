"""코인 심볼 ↔ 별칭(영어 풀네임, 한국어) 매핑.

뉴스 매칭 보강용. LLM이 tickers 추출 못 한 글도 제목/본문 키워드로 매칭.
"""

from __future__ import annotations

# 주요 코인만. 자주 언급되는 것들 위주.
ALIASES: dict[str, list[str]] = {
    "BTC": ["bitcoin", "비트코인", "비트"],
    "ETH": ["ethereum", "이더리움", "이더"],
    "XRP": ["ripple", "리플"],
    "DOGE": ["dogecoin", "도지코인", "도지"],
    "SOL": ["solana", "솔라나"],
    "ADA": ["cardano", "카르다노", "에이다"],
    "NEAR": ["near protocol", "니어"],
    "AVAX": ["avalanche", "아발란체"],
    "DOT": ["polkadot", "폴카닷"],
    "MATIC": ["polygon"],
    "POL": ["polygon"],
    "LINK": ["chainlink", "체인링크"],
    "ATOM": ["cosmos", "코스모스"],
    "TRX": ["tron", "트론"],
    "BNB": ["binance coin", "바이낸스"],
    "LTC": ["litecoin", "라이트코인"],
    "BCH": ["bitcoin cash", "비트코인캐시"],
    "ETC": ["ethereum classic"],
    "XLM": ["stellar", "스텔라"],
    "ALGO": ["algorand"],
    "HBAR": ["hedera"],
    "ICP": ["internet computer"],
    "APT": ["aptos"],
    "ARB": ["arbitrum", "아비트럼"],
    "OP": ["optimism"],
    "INJ": ["injective"],
    "SUI": ["sui"],
    "SHIB": ["shiba inu", "시바이누", "시바"],
    "PEPE": ["pepe", "페페"],
    "BONK": ["bonk"],
    "WIF": ["dogwifhat"],
    "FLOKI": ["floki"],
    "ONDO": ["ondo"],
    "RENDER": ["render"],
    "RNDR": ["render"],
    "TAO": ["bittensor"],
    "FET": ["fetch.ai"],
    "WLD": ["worldcoin", "월드코인"],
    "USDT": ["tether", "테더"],
    "USDC": ["usd coin"],
}


def keywords_for(symbol: str) -> list[str]:
    """주어진 심볼에 대해 매칭에 쓸 키워드 리스트 (심볼 자체 + 별칭).

    소문자로 비교할 거니 모두 소문자.
    """
    symbol = symbol.upper()
    out = [symbol.lower()]  # 심볼 자체
    out.extend(ALIASES.get(symbol, []))
    return out
