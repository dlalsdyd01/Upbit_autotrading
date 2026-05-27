"""매수 후보 점수화 + 예산 비례 배분."""

from __future__ import annotations


def buy_score(ctx: dict, llm_confidence: float) -> float:
    """0~1 종합 점수. LLM 신뢰도 60% + 5개 지표 정규화 평균 40%."""
    parts: list[float] = []

    s = ctx.get("sentiment_24h_avg")
    if s is not None:
        parts.append(max(0.0, min(1.0, (s + 1) / 2)))  # -1~+1 → 0~1

    rsi = ctx.get("rsi_14")
    if rsi is not None:
        # 30~50 sweet spot. 0=1, 30=1, 50=0.7, 70=0, 100=0
        if rsi <= 30:
            parts.append(1.0)
        elif rsi <= 50:
            parts.append(1.0 - (rsi - 30) * 0.015)  # 30→1.0, 50→0.7
        elif rsi < 70:
            parts.append(max(0.0, (70 - rsi) / 20 * 0.7))
        else:
            parts.append(0.0)

    macd_h = ctx.get("macd_hist")
    if macd_h is not None:
        parts.append(1.0 if macd_h > 0 else (0.5 if macd_h > -1e-6 else 0.2))

    ob = ctx.get("orderbook_imbalance")
    if ob is not None:
        parts.append(max(0.0, min(1.0, (ob + 1) / 2)))  # -1~+1 → 0~1

    kp = ctx.get("kimchi_premium_pct")
    if kp is not None:
        if kp < 0:
            parts.append(1.0)         # 한국 저평가 = 매수 기회
        elif kp < 2:
            parts.append(0.8)
        elif kp < 4:
            parts.append(0.4)
        else:
            parts.append(0.0)         # 과열

    indicator_score = sum(parts) / len(parts) if parts else 0.5
    base_score = 0.6 * llm_confidence + 0.4 * indicator_score

    # CoinGecko trending 가산점 (최대 +0.1)
    if ctx.get("is_trending"):
        base_score = min(1.0, base_score + 0.1)

    return base_score


def allocate_proportional(
    scores: dict[str, float],
    *,
    budget: float,
    min_order: float,
    max_order: float,
    max_count: int,
) -> dict[str, float]:
    """점수 비례 배분. min_order 미만은 제외. max_order 초과는 클램프.

    예산 부족하면 점수 낮은 코인부터 잘라냄.
    """
    if not scores or budget < min_order:
        return {}

    # 점수 내림차순으로 상위 max_count 선택
    sorted_items = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:max_count]
    if not sorted_items:
        return {}

    while sorted_items:
        total = sum(s for _, s in sorted_items)
        if total <= 0:
            return {}

        raw = {t: budget * s / total for t, s in sorted_items}
        clamped = {t: max(min_order, min(max_order, amt)) for t, amt in raw.items()}

        # 모두 min_order 이상이면 OK
        if all(amt >= min_order for amt in clamped.values()):
            # 합계가 예산 초과(클램프로 인해)면 max_order로 자른 결과를 그대로 사용
            return clamped

        # 가장 낮은 점수 1개 제거하고 재시도
        sorted_items.pop()

    return {}
