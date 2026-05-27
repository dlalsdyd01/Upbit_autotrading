"""런타임에 토글 가능한 상태. 재시작하면 .env 기본값으로 복귀."""

from __future__ import annotations

from config.settings import settings

# 시작 시 .env 값으로 초기화
_kill_switch: bool = settings.KILL_SWITCH


def is_kill_switch_on() -> bool:
    return _kill_switch


def set_kill_switch(on: bool) -> bool:
    global _kill_switch
    _kill_switch = bool(on)
    return _kill_switch
