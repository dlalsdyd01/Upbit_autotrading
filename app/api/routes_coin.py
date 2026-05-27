from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import desc, or_, select

from app.core import upbit_client
from app.core.coin_aliases import keywords_for
from app.core.db import SessionLocal
from app.core.timeutil import kst_str
from app.indicators import collect_all
from app.models.news import NewsArticle
from app.models.portfolio import Position
from app.models.trade import Trade
from app.web.templating import templates

router = APIRouter()


async def _build_context(ticker: str) -> dict:
    ticker = ticker.upper()
    if not ticker.startswith("KRW-"):
        raise HTTPException(404, "잘못된 ticker")
    base = ticker.replace("KRW-", "")

    price = await upbit_client.get_current_price(ticker)
    price = float(price) if isinstance(price, (int, float)) else 0.0

    ohlcv = await upbit_client.get_ohlcv(ticker, "minute15", 96)
    chart_labels: list[str] = []
    chart_prices: list[float] = []
    chart_volumes: list[float] = []
    if ohlcv is not None and len(ohlcv) > 0:
        for ts, row in ohlcv.iterrows():
            chart_labels.append(kst_str(ts.to_pydatetime(), "%m-%d %H:%M"))
            chart_prices.append(float(row["close"]))
            chart_volumes.append(float(row["volume"]))

    indicators = await collect_all(ticker)

    async with SessionLocal() as s:
        pos_row = await s.execute(select(Position).where(Position.ticker == ticker))
        pos = pos_row.scalar_one_or_none()
        held = pos is not None and pos.qty > 0
        pnl_pct = ((price - pos.avg_price) / pos.avg_price * 100) if held and pos.avg_price > 0 else None
        value_krw = pos.qty * price if held else 0

        trade_rows = await s.execute(
            select(Trade).where(Trade.ticker == ticker).order_by(desc(Trade.ts)).limit(30)
        )
        trades = [
            {"ts": kst_str(t.ts, "%m-%d %H:%M:%S"), "side": t.side, "qty": t.qty,
             "price": t.price, "krw_amount": t.krw_amount, "status": t.status,
             "ai_reason": t.ai_reason or ""}
            for t in trade_rows.scalars().all()
        ]

        # 매칭 보강: LLM tickers 외에도 제목/요약에 코인 별칭(영문/한국어) 들어가면 매칭
        kws = keywords_for(base)  # ['doge', 'dogecoin', '도지코인', '도지'] 등
        conds = [
            NewsArticle.tickers.contains(f'"{ticker}"'),
            NewsArticle.tickers.contains(f'"{base}"'),
        ]
        # 너무 짧은 키워드(예: "OP")는 false positive 많으므로 3글자 이상만
        from sqlalchemy import func as _f
        for kw in kws:
            if len(kw) >= 3:
                conds.append(_f.lower(NewsArticle.title).contains(kw))
                conds.append(_f.lower(NewsArticle.summary_ko).contains(kw))
                conds.append(_f.lower(NewsArticle.body).contains(kw))

        news_rows = await s.execute(
            select(NewsArticle)
            .where(or_(*conds))
            .order_by(desc(NewsArticle.published_at))
            .limit(30)  # 매칭 늘렸으니 표시도 30개로
        )
        news = [
            {"title": n.title, "url": n.url, "source": n.source,
             "published_at": kst_str(n.published_at, "%m-%d %H:%M"),
             "sentiment": n.sentiment if n.sentiment is not None else 0.0,
             "summary_ko": n.summary_ko or ""}
            for n in news_rows.scalars().all()
        ]

    return {
        "ticker": ticker,
        "symbol": base,
        "price": price,
        "indicators": indicators,
        "position": {
            "held": held,
            "qty": pos.qty if pos else 0,
            "avg_price": pos.avg_price if pos else 0,
            "value_krw": value_krw,
            "pnl_pct": pnl_pct,
        },
        "chart_labels": chart_labels,
        "chart_prices": chart_prices,
        "chart_volumes": chart_volumes,
        "trades": trades,
        "news": news,
    }


@router.get("/coin/{ticker}", response_class=HTMLResponse)
async def coin_detail(request: Request, ticker: str) -> HTMLResponse:
    """전체 페이지 (직접 URL 접근용)."""
    ctx = await _build_context(ticker)
    ctx["title"] = f"{ctx['symbol']} 상세"
    return templates.TemplateResponse(request, "coin_detail.html", ctx)


@router.get("/coin/{ticker}/fragment", response_class=HTMLResponse)
async def coin_detail_fragment(request: Request, ticker: str) -> HTMLResponse:
    """모달에 주입할 컨텐츠 (base 레이아웃 없음)."""
    ctx = await _build_context(ticker)
    return templates.TemplateResponse(request, "_coin_detail_body.html", ctx)
