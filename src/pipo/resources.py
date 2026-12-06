"""패키지 데이터 경로 찾기. 저장소에서 돌 때와 `pip install`한 설치본에서 돌 때 같은 이름으로 파일을 찾는다.

    from pipo.resources import resource_path
    resource_path("config/engine_params_v1.yaml")   # 저장소 config/에 있으면 그것, 없으면 패키지 사본

- 저장소 원본 -> 패키지 사본 (같은 이름, `src/pipo/<상대경로>`):
    config/engine_params_v1.yaml, config/sampling_v1.yaml, config/element_rulebook_v1.csv,
    config/slot_rulebook_v1.csv, schemas/page_facts_v1.json
  저장소 파일이 원본이고 패키지 안 파일은 배포용 사본. 원본을 고친 뒤 `python -I -X utf8 -m pipo.resources --sync`
- `sql/schema.sql`은 패키지 안 `src/pipo/sql/schema.sql`만 있음 (사본 없음, `package_path`로 읽음)

확인: `python -I -X utf8 -m pipo.resources --check` (사본이 원본과 다르면 종료 코드 1)
"""

from __future__ import annotations

import argparse
import filecmp
import os
import shutil
import sys
from importlib import resources as _ir
from pathlib import Path
from typing import Sequence

PACKAGE = "pipo"
# 저장소 원본을 패키지 안으로 복사해 배포하는 파일 (상대경로, / 구분)
MIRRORED = (
    "config/engine_params_v1.yaml",
    "config/sampling_v1.yaml",
    "config/element_rulebook_v1.csv",
    "config/slot_rulebook_v1.csv",
    "schemas/page_facts_v1.json",
)
# 패키지 안에만 있는 파일
PACKAGE_ONLY = ("sql/schema.sql",)


def repo_root() -> Path | None:
    """소스 저장소(PIPO 폴더)에서 돌고 있으면 그 경로, 설치본이면 None."""
    root = Path(__file__).resolve().parents[2]
    if (root / "pyproject.toml").is_file() and (root / "src" / PACKAGE / "__init__.py").is_file():
        return root
    return None


def _parts(rel: str | os.PathLike[str]) -> list[str]:
    p = Path(rel)
    if p.is_absolute() or ".." in p.parts:
        raise ValueError(f"패키지 데이터 경로는 상대경로만: {rel!s}")
    return list(p.parts)


def package_path(rel: str | os.PathLike[str]) -> Path:
    """패키지 안 파일 경로 (importlib.resources). 없으면 FileNotFoundError."""
    node = _ir.files(PACKAGE).joinpath(*_parts(rel))
    if not node.is_file():
        raise FileNotFoundError(f"패키지 데이터가 없음: {PACKAGE}/{Path(rel).as_posix()}")
    return Path(os.fspath(node))  # 일반 설치(폴더·wheel 풀림)에서는 실제 파일 경로


def resource_path(rel: str | os.PathLike[str]) -> Path:
    """저장소 파일이 있으면 그것, 없으면 패키지 사본. 둘 다 없으면 FileNotFoundError."""
    parts = _parts(rel)
    root = repo_root()
    if root is not None:
        cand = root.joinpath(*parts)
        if cand.is_file():
            return cand
    return package_path(rel)


# ---------------------------------------------------------------- 사본 확인·동기화 (저장소에서만)

def mirror_status() -> list[tuple[str, str]]:
    """[(상대경로, 상태)] 상태: same | differs | missing_copy | missing_source."""
    root = repo_root()
    if root is None:
        raise RuntimeError("저장소 밖(설치본)에서는 확인할 원본이 없음")
    out = []
    for rel in MIRRORED:
        src = root / rel
        dst = root / "src" / PACKAGE / rel
        if not src.is_file():
            out.append((rel, "missing_source"))
        elif not dst.is_file():
            out.append((rel, "missing_copy"))
        elif not filecmp.cmp(src, dst, shallow=False):
            out.append((rel, "differs"))
        else:
            out.append((rel, "same"))
    return out


def sync() -> list[str]:
    """원본 -> 패키지 사본 복사. 바꾼 파일 목록."""
    root = repo_root()
    if root is None:
        raise RuntimeError("저장소 밖(설치본)에서는 동기화할 원본이 없음")
    changed = []
    for rel, st in mirror_status():
        if st in ("differs", "missing_copy"):
            dst = root / "src" / PACKAGE / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / rel, dst)
            changed.append(rel)
    return changed


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m pipo.resources", description="패키지 데이터 사본 확인·동기화")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--check", action="store_true", help="저장소 원본과 패키지 사본이 같은지")
    g.add_argument("--sync", action="store_true", help="원본을 패키지 사본으로 복사")
    a = ap.parse_args(argv)
    if a.sync:
        changed = sync()
        print("복사함: " + ", ".join(changed) if changed else "바꿀 것 없음")
        return 0
    bad = 0
    for rel, st in mirror_status():
        print(f"{st:15s} {rel}")
        bad += st != "same"
    for rel in PACKAGE_ONLY:
        try:
            package_path(rel)
            print(f"{'package_only':15s} {rel}")
        except FileNotFoundError:
            print(f"{'missing':15s} {rel}")
            bad += 1
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
