from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select

from app.core.db import SessionLocal
from app.core.timeutil import kst_str
from app.models.news import NewsArticle
from app.web.templating import templates

router = APIRouter()

PAGE_SIZE = 10


@router.get("/news", response_class=HTMLResponse)
async def news_page(
    request: Request,
    page: int = Query(1, ge=1),
    only_crypto: bool = Query(False),
) -> HTMLResponse:
    async with SessionLocal() as s:
        total_db = (await s.execute(select(func.count(NewsArticle.id)))).scalar() or 0
        crypto_n = (
            await s.execute(
                select(func.count(NewsArticle.id))
                .where(NewsArticle.tickers.is_not(None), NewsArticle.tickers != "[]")
            )
        ).scalar() or 0

        base_q = select(NewsArticle).order_by(
            NewsArticle.published_at.desc().nullslast(), NewsArticle.id.desc()
        )
        if only_crypto:
            base_q = (
                select(NewsArticle)
                .where(NewsArticle.tickers.is_not(None), NewsArticle.tickers != "[]")
                .order_by(NewsArticle.published_at.desc().nullslast(), NewsArticle.id.desc())
            )

        total_in_view = crypto_n if only_crypto else total_db
        total_pages = max(1, (total_in_view + PAGE_SIZE - 1) // PAGE_SIZE)
        page = min(page, total_pages)
        offset = (page - 1) * PAGE_SIZE

        rows = await s.execute(base_q.offset(offset).limit(PAGE_SIZE))
        articles = rows.scalars().all()

    news = [
        {
            "title": a.title,
            "url": a.url,
            "source": a.source,
            "published_at": kst_str(a.published_at, "%Y-%m-%d %H:%M"),
            "sentiment": a.sentiment if a.sentiment is not None else 0.0,
            "impact": a.impact or "-",
            "tickers": a.tickers or [],
            "summary_ko": a.summary_ko or "",
            "analyzed": a.sentiment is not None,
        }
        for a in articles
    ]

    # 페이지 번호 윈도우 (현재 페이지 기준 ±2)
    win = 2
    window = [p for p in range(max(1, page - win), min(total_pages, page + win) + 1)]

    return templates.TemplateResponse(
        request,
        "news.html",
        {
            "title": "News",
            "news": news,
            "page": page,
            "total_pages": total_pages,
            "total_db": total_db,
            "crypto_n": crypto_n,
            "total_in_view": total_in_view,
            "only_crypto": only_crypto,
            "window": window,
            "first_far": window[0] > 1,
            "last_far": window[-1] < total_pages,
        },
    )
