"""원본 데이터에서 봇 집단 파일을 만든다 (`pipo pool build`, `pipo setup --source`).

봇 집단 파일은 NVIDIA Nemotron-Personas-Korea Extended판의 파생물이라 저장소와 Release에 넣지 않는다.
쓰는 사람이 원본을 직접 받아(라이선스 동의도 본인이) 이 명령으로 만든다.

- 채점은 여기서 하지 않는다. 저장소의 채점 도구(`tools/segment_analysis/`)의 스크립트 두 개를 팀이 v0.9를 만들 때와
  같은 순서·같은 인자로 그대로 실행한다: `build_bots.py`(원본 -> 내부용 표) -> `export_botpool.py`(엔진 형식).
  규칙 숫자와 5분위 경계는 그 도구의 `mappings/`에 든 것을 그대로 쓴다 (경계를 다시 계산하지 않음).
- 그 뒤는 받은 봇 파일을 넣을 때와 같은 `pool.import_pool`(검사, 형 맞춤, manifest 쓰기).
- 원본을 내려받지 않는다. 네트워크를 쓰지 않는다.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from pipo import pool
from pipo.pool import PoolError

TOOL_DIR = "tools/segment_analysis"
SPEC_FILE = "docs/bot_metadata_spec.md"
MAPPING_FILES = ("rules.json", "age_shift.json", "occupation_group.csv", "it_keywords.txt", "interest_keywords.json",
                 "botpool_columns.json", "thresholds.json")
SCORING_PACKAGES = ("pandas", "pyarrow", "numpy", "scipy")     # 채점 도구가 쓰는 패키지 (tools/segment_analysis/requirements.txt)
POOL_EXTRA_CMD = 'pip install -e ".[pool]"'
DATASET = "NVIDIA Nemotron-Personas-Korea"
EDITION = "Extended"
WHERE = ("NVIDIA NGC의 Nemotron-Personas-Korea Extended (받는 방법: docs/INSTALL.md). "
         "Hugging Face의 기본판에는 성격 점수 열이 없어 쓸 수 없습니다.")
LICENSE = {"status": "NVIDIA Dataset License Agreement",
           "notice": "이 파일은 NVIDIA Nemotron-Personas-Korea Extended의 파생물이며 NVIDIA Dataset License Agreement를 따른다. "
                     "재배포 가능 여부는 각자 확인한다."}
OCEAN = ("openness", "conscientiousness", "extraversion", "agreeableness", "neuroticism")
# 스크립트를 그 폴더에서 돌린 것과 같게 실행 (python -I는 스크립트 폴더를 import 경로에 넣지 않으므로 직접 넣음)
_RUNNER = ("import os, runpy, sys\nscript = sys.argv[1]\nsys.argv = sys.argv[1:]\n"
           "sys.path.insert(0, os.path.dirname(script))\nrunpy.run_path(script, run_name='__main__')\n")


def tool_dir() -> Path:
    """저장소의 채점 도구 폴더. 설치본(저장소 밖)에는 없다."""
    from pipo.resources import repo_root
    root = repo_root()
    path = root / TOOL_DIR if root is not None else None
    if path is None or not (path / "src" / "build_bots.py").is_file():
        raise PoolError(f"채점 도구({TOOL_DIR})를 찾지 못함. 봇 파일을 만들려면 저장소를 받아 그 폴더에서 설치해야 합니다 "
                        "(docs/INSTALL.md). 이미 만든 봇 파일이 있으면 setup --pool <파일>을 쓰세요.")
    return path


def rule_version(tool: Path) -> str:
    """채점 규칙 버전: 명세서 첫 줄의 제목에서 읽음 (예: v0.9)."""
    spec = tool / SPEC_FILE
    first = spec.read_text(encoding="utf-8").lstrip("﻿").splitlines()[0] if spec.is_file() else ""
    m = re.search(r"\bv\d+(?:\.\d+)+\b", first)
    if not m:
        raise PoolError(f"채점 명세서({TOOL_DIR}/{SPEC_FILE}) 첫 줄에서 규칙 버전을 읽지 못함 -> --version으로 직접 주세요")
    return m.group(0)


def _tool_config(tool: Path):
    """채점 도구의 config.py (원본에서 읽는 열 목록, mappings 해시). 다시 적지 않고 그 파일에서 읽는다."""
    spec = importlib.util.spec_from_file_location("_pipo_segment_config", tool / "src" / "config.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod            # dataclass가 모듈을 찾을 수 있게
    spec.loader.exec_module(mod)
    return mod


def source_files(source: str | Path) -> list[Path]:
    """원본 parquet 파일 하나 또는 폴더(안의 parquet를 이름순으로. 채점 도구와 같은 규칙)."""
    p = Path(source)
    if p.is_dir():
        files = sorted(p.rglob("*.parquet"))
        if not files:
            raise PoolError(f"원본 폴더에 parquet 파일이 없음: {p.as_posix()} -> 받을 곳: {WHERE}")
        return files
    if not p.is_file():
        raise PoolError(f"원본이 없음: {p.as_posix()} -> 받을 곳: {WHERE}")
    return [p]


def check_source(files: list[Path], need: list[str]) -> int:
    """원본에 채점에 쓰는 열이 다 있는가. 있으면 행 수. 없으면 무엇이 없는지와 받을 곳을 알려 주고 멈춤."""
    import pyarrow.parquet as pq
    rows = 0
    for f in files:
        try:
            pf = pq.ParquetFile(f)
        except Exception as e:  # noqa: BLE001 - parquet가 아닌 파일
            raise PoolError(f"원본을 parquet로 읽지 못함: {f.name} ({type(e).__name__})") from e
        missing = [c for c in need if c not in pf.schema_arrow.names]
        if missing:
            ocean = [c for c in missing if c in OCEAN]
            why = (f"성격 점수 열({', '.join(ocean)})이 없습니다. Extended판이 아닌 것으로 보입니다. " if ocean else "")
            raise PoolError(f"원본({f.name})에 채점에 필요한 열이 없음: {', '.join(missing)}. {why}받을 곳: {WHERE}")
        rows += pf.metadata.num_rows
    if rows < 1:
        raise PoolError("원본에 행이 없음")
    return rows


def missing_packages() -> list[str]:
    return [p for p in SCORING_PACKAGES if importlib.util.find_spec(p) is None]


def _run(tool: Path, script: str, args: list[str], quiet: bool) -> None:
    cmd = [sys.executable, "-I", "-X", "utf8", "-c", _RUNNER, str(tool / "src" / script), *args]
    done = subprocess.run(cmd, cwd=tool, capture_output=quiet, text=True, encoding="utf-8", errors="replace")
    if done.returncode != 0:
        tail = "\n".join(((done.stderr or "") + (done.stdout or "")).strip().splitlines()[-6:]) if quiet else ""
        raise PoolError(f"채점 도구 {script}가 실패함 (종료 코드 {done.returncode})" + (f":\n{tail}" if tail else ""))


def build(source: str | Path, out_dir: str | Path, version: str | None = None, *, replace: bool = False,
          quiet: bool = False) -> dict[str, Any]:
    """원본 -> `<out_dir>/bibo_botpool_<버전>.parquet` + manifest. manifest dict를 돌려준다 (`_paths`, `_summary` 포함).

    같은 원본·같은 규칙이면 parquet의 값이 같다 (채점에 쓰는 개인 난수는 uuid와 열 이름의 해시라 씨앗이 따로 없음)."""
    tool = tool_dir()
    missing = missing_packages()
    if missing:
        raise PoolError(f"봇 파일을 만드는 데 필요한 패키지가 없음: {', '.join(missing)} -> {POOL_EXTRA_CMD}")
    files = source_files(source)
    cfg = _tool_config(tool)
    rows = check_source(files, list(cfg.SOURCE_COLUMNS))
    version = version or rule_version(tool)
    pq_name, mf_name = pool.pool_file_names(version)
    out = Path(out_dir)
    for name in (pq_name, mf_name):
        if (out / name).exists() and not replace:
            raise PoolError(f"만들 파일이 이미 있음: {(out / name).as_posix()} -> 다른 --out 폴더를 주거나 --replace")
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".pool_build_", dir=out))
    try:
        inner, exported = work / "bots_all.parquet", work / pq_name
        # 팀이 v0.9를 만들 때와 같은 두 단계 (tools/segment_analysis/README.md의 2번, 3번)
        _run(tool, "build_bots.py", ["--input", str(Path(source).resolve()), "--start", "0", "--end", str(rows - 1),
                                     "--output", str(inner)], quiet)
        _run(tool, "export_botpool.py", ["--input", str(inner), "--output", str(exported)], quiet)
        info = {"dataset": DATASET, "edition": EDITION, "revision": None,
                "files": [{"name": f.name, "sha256": pool.sha256_file(f)} for f in files],
                "rows": rows, "row_range": [0, rows - 1], "sampling": None,
                "scoring": {"tool": TOOL_DIR,
                            "mappings_sha256": {n: cfg.file_sha256(tool / "mappings" / n) for n in MAPPING_FILES},
                            "packages": {p: importlib.metadata.version(p) for p in SCORING_PACKAGES}}}
        manifest = pool.import_pool(exported, out, version, spec=f"bot_metadata_spec_{version}", spec_path=tool / SPEC_FILE,
                                    source=info, license_info=LICENSE)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return manifest
