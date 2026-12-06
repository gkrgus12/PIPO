"""환경 변수 읽기. 이름이 BIBO에서 PIPO로 바뀌어(2026-12-03) 옛 이름(`BIBO_*`)도 한동안 읽는다.

새 이름(`PIPO_*`)이 있으면 그것을 쓰고, 없고 옛 이름만 있으면 그 값을 쓰면서 한 줄 안내를 낸다 (이름마다 한 번).
"""

from __future__ import annotations

import os
import sys

NEW, OLD = "PIPO_", "BIBO_"
_told: set[str] = set()


def getenv(name: str, default: str | None = None) -> str | None:
    """`PIPO_<...>` 값. name은 새 이름 전체(예: "PIPO_DB")."""
    if not name.startswith(NEW):
        raise ValueError(f"PIPO_ 로 시작하는 이름만: {name}")
    value = os.environ.get(name)
    if value is not None:
        return value
    old = OLD + name[len(NEW):]
    value = os.environ.get(old)
    if value is None:
        return default
    if old not in _told:
        _told.add(old)
        print(f"안내: 환경 변수 {old}는 옛 이름입니다. {name}으로 바꾸면 이 안내가 사라집니다.", file=sys.stderr)
    return value
