"""기본 경로 도우미: DB 파일·봇 집단 폴더·설정 파일. CLI·화면·pool이 같은 규칙을 쓴다.

DB 기본값 (`default_db_path()`), 위에서부터 먼저 맞는 것:
  1. 환경변수 `PIPO_DB`가 있으면 그 경로
  2. 저장소(PIPO 폴더)에서 돌면 `<PIPO>/data/pipo.duckdb`
  3. 설치본(저장소 밖)이면 사용자 데이터 폴더의 `pipo.duckdb`
     Windows `%LOCALAPPDATA%/pipo/`, 그 밖 `$XDG_DATA_HOME/pipo/` (없으면 `~/.local/share/pipo/`)
  옛 이름(2026-12-03 전): 2·3에서 새 파일이 없고 옛 파일(`bibo.duckdb`, 설치본은 `bibo/` 폴더)만 있으면
  옛 파일을 지우거나 옮기지 않고 그대로 열어 쓰면서 한 줄 안내를 낸다 (`legacy_db`)
봇 집단 폴더 기본값 (`default_pool_dir()`): 저장소면 `<PIPO>/data/pool`, 설치본이면 사용자 데이터 폴더의 `pool/`
설정 파일 (`config_path()`): 절대경로·현재 폴더 기준으로 있으면 그것, 없으면 `resource_path` (저장소 원본 -> 패키지 사본)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from pipo.env import getenv
from pipo.resources import repo_root, resource_path

ENV_DB = "PIPO_DB"
DB_NAME, OLD_DB_NAME, OLD_DIR = "pipo.duckdb", "bibo.duckdb", "bibo"
_told: set[str] = set()


def legacy_db(new: Path, old: Path) -> Path:
    """새 DB 파일이 없고 옛 이름의 파일만 있으면 옛 파일 경로 (안내 한 줄, 경로마다 한 번). 아니면 새 경로."""
    if new.exists() or not old.is_file():
        return new
    key = str(old)
    if key not in _told:
        _told.add(key)
        print(f"안내: 옛 이름의 DB 파일 {display(old)}을 그대로 엽니다. 파일 이름을 {new.name}"
              + ("" if new.parent == old.parent else f"(폴더는 {display(new.parent)})")
              + "로 바꾸면 이 안내가 사라집니다.", file=sys.stderr)
    return old


def filesystem_path(value: str | os.PathLike[str]) -> Path:
    """신뢰된 로컬 경로의 Windows 길이 제한 해제. 파일명·상대 참조는 보존."""
    path=Path(value)
    if os.name!='nt':return path
    text=str(path.absolute())
    if text.startswith('\\\\?\\'):return path
    if text.startswith('\\\\'):return Path('\\\\?\\UNC\\'+text[2:])
    return Path('\\\\?\\'+text)


def user_data_dir() -> Path:
    """설치본이 쓰는 사용자 데이터 폴더 (만들지는 않음)."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "pipo"


def default_db_path() -> Path:
    env = (getenv(ENV_DB) or "").strip()
    if env:
        return Path(env)
    root = repo_root()
    if root is not None:
        return legacy_db(root / "data" / DB_NAME, root / "data" / OLD_DB_NAME)
    new = user_data_dir()
    return legacy_db(new / DB_NAME, new.parent / OLD_DIR / OLD_DB_NAME)


def default_pool_dir() -> Path:
    root = repo_root()
    if root is not None:
        return root / "data" / "pool"
    new = user_data_dir() / "pool"
    old = user_data_dir().parent / OLD_DIR / "pool"
    return old if (not new.exists() and old.is_dir()) else new    # 옛 설치본의 봇 집단 폴더도 그대로 씀


def display(p: str | os.PathLike[str]) -> str:
    """도움말·출력용: 현재 폴더 아래면 상대경로, 아니면 그대로 (/ 구분)."""
    path = Path(p)
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except (ValueError, OSError):
        return path.as_posix()


def config_path(p: str | os.PathLike[str]) -> Path:
    """설정 파일 경로 풀기. 어디에도 없으면 받은 경로 그대로 (뒤에서 '파일이 없음'으로 멈추게)."""
    path = Path(p)
    if path.is_absolute() or path.exists():
        return path
    try:
        return resource_path(path)
    except (FileNotFoundError, ValueError):
        return path
