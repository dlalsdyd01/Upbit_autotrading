"""LLM 기반 감성 분석 — Ollama (로컬) 사용. 외부 API 호출 없음."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from typing import Iterable

import httpx
from loguru import logger

from config.settings import settings

SYSTEM_PROMPT = """You are a cryptocurrency news sentiment analyzer.

Return STRICT JSON only — no prose, no markdown fences. The schema is:
{
  "sentiment": <float in [-1.0, 1.0]>,
  "tickers": [<symbol strings like "BTC", "ETH", "SOL", ...>],
  "summary_ko": "한국어 한 줄 요약 (50자 이내)",
  "impact": "low" | "medium" | "high"
}

Rules:
- sentiment: negative = bearish, positive = bullish for the mentioned coins.
- tickers: extract BASE SYMBOLS only (BTC, not KRW-BTC). Empty array if generic crypto news.
  Include only coins specifically discussed, not casual mentions.
- impact: "high" = market-moving (regulation, major hacks, ETF approvals, exchange listings/delistings),
          "medium" = significant project news, partnership, major price moves,
          "low" = opinion pieces, minor updates, sponsored content.
- If the article is irrelevant (sports, generic finance, K-pop, etc), return sentiment=0.0, tickers=[], impact="low"."""

# Ollama는 동시 요청 처리하지만 모델 로드 비용 고려해 보수적으로
_concurrency = asyncio.Semaphore(2)
_JSON_RE = re.compile(r"\{.*\}", re.DOTALL)


@dataclass
class SentimentResult:
    sentiment: float
    tickers: list[str]
    summary_ko: str
    impact: str

    @property
    def impact_weight(self) -> float:
        return {"low": 0.5, "medium": 1.0, "high": 1.5}.get(self.impact, 1.0)


def _parse(text: str) -> SentimentResult | None:
    m = _JSON_RE.search(text)
    if not m:
        logger.warning("LLM 응답에서 JSON 찾을 수 없음: {}", text[:200])
        return None
    try:
        d = json.loads(m.group(0))
        return SentimentResult(
            sentiment=max(-1.0, min(1.0, float(d.get("sentiment", 0.0)))),
            tickers=[str(t).upper() for t in d.get("tickers", []) if t],
            summary_ko=str(d.get("summary_ko", ""))[:512],
            impact=str(d.get("impact", "low")).lower(),
        )
    except (json.JSONDecodeError, ValueError, TypeError) as e:
        logger.warning("LLM JSON 파싱 실패: {} | {}", e, text[:200])
        return None


async def call_ollama(
    system: str,
    user: str,
    *,
    json_mode: bool = True,
    temperature: float = 0.1,
    max_tokens: int = 400,
) -> str | None:
    """Ollama /api/chat 호출. 텍스트 응답 반환. 실패 시 None."""
    payload = {
        "model": settings.OLLAMA_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "stream": False,
        "options": {"temperature": temperature, "num_predict": max_tokens},
    }
    if json_mode:
        payload["format"] = "json"  # Ollama가 JSON 강제

    url = f"{settings.OLLAMA_BASE_URL}/api/chat"
    try:
        async with httpx.AsyncClient(timeout=settings.OLLAMA_TIMEOUT_SEC) as client:
            r = await client.post(url, json=payload)
            r.raise_for_status()
            data = r.json()
            return data.get("message", {}).get("content", "")
    except Exception as e:
        logger.exception("Ollama 호출 실패: {}", e)
        return None


async def analyze_article(
    title: str,
    body: str | None,
    source: str,
) -> SentimentResult | None:
    user_payload = json.dumps(
        {"title": title, "body": (body or "")[:2500], "source": source},
        ensure_ascii=False,
    )
    async with _concurrency:
        text = await call_ollama(SYSTEM_PROMPT, user_payload, json_mode=True)
    if text is None:
        return None
    return _parse(text)


def normalize_tickers(symbols: Iterable[str], krw_markets: set[str]) -> list[str]:
    """LLM base symbol → Upbit KRW 마켓 티커. 존재하지 않는 건 제거."""
    out: list[str] = []
    for s in symbols:
        s = s.strip().upper()
        if not s:
            continue
        ticker = s if s.startswith("KRW-") else f"KRW-{s}"
        if ticker in krw_markets:
            out.append(ticker)
    return out
