"""PIPO 저장 계층 입구. 다른 모듈은 `open_store()`와 `Repository`만 쓴다 (`import duckdb` 금지).

    from pipo.store import open_store
    with open_store("data/pipo.duckdb") as repo:
        cands = repo.candidates((25, 34), sigma=5, k=3)

서버 이전: `postgres_store.py`에 `PostgresStore`를 만들고 아래 `open_store`의 postgresql 분기만 연결.
"""

from __future__ import annotations

from pathlib import Path

from pipo.store.repository import AXES, Repository, StoreError

DEFAULT_DB_PATH = Path("data") / "pipo.duckdb"

__all__ = ["AXES", "DEFAULT_DB_PATH", "Repository", "StoreError", "open_store"]


def open_store(target: str | Path | None = None) -> Repository:
    """저장소 열기. target: DuckDB 파일 경로, ":memory:", 또는 (나중) "postgresql://..." URL."""
    if target is None:
        from pipo.paths import OLD_DB_NAME, legacy_db
        target = legacy_db(DEFAULT_DB_PATH, DEFAULT_DB_PATH.with_name(OLD_DB_NAME))   # 옛 이름의 파일만 있으면 그대로 엶
    t = str(target)
    if t.startswith(("postgresql://", "postgres://")):
        raise NotImplementedError("PostgreSQL 저장소는 아직 없음 (pipo.store.postgres_store 추가 예정)")
    from pipo.store.duckdb_store import DuckDBStore
    return DuckDBStore(t)
