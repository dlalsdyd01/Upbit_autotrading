"""시간 헬퍼. DB는 UTC, 화면은 KST(Asia/Seoul)로 통일."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))


def to_kst(dt: datetime | None) -> datetime | None:
    """naive datetime은 UTC로 간주하고 KST로 변환."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(KST)


def kst_str(dt: datetime | None, fmt: str = "%Y-%m-%d %H:%M") -> str:
    k = to_kst(dt)
    return k.strftime(fmt) if k else ""
