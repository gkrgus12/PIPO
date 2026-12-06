"""처음 설치 준비(`pipo setup`)와 점검(`pipo doctor`). 화면도 같은 점검을 쓴다.

- setup은 기존 명령을 부르기만 한다: DB 만들기(`db init`과 같은 `open_store`), 봇 집단 넣기(`pool import --install`과 같은
  `pool.import_pool` + `pool.install`). 여러 번 돌려도 이미 된 단계는 넘어간다.
- Chromium(Playwright 브라우저)은 확인만 한다. 자동으로 내려받지 않고, 깔아야 할 명령 한 줄을 보여 준다.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

PY = "python" if sys.platform.startswith("win") else "python3"
CHROMIUM_CMD = f"{PY} -m playwright install chromium"
INSTALL_CMD = f'{PY} -m pip install -e ".[app,test]"'
SETUP_CMD = f"{PY} -m pipo setup --pool <봇 parquet 경로>"                 # 이미 만든(받은) 봇 파일이 있을 때
SETUP_SOURCE_CMD = f"{PY} -m pipo setup --source <Extended판 원본 경로>"     # 원본만 있을 때: 봇 파일을 만들고 이어서 넣음
POOL_WAYS = f"봇 파일이 있으면: {SETUP_CMD}\n      -> 원본만 있으면: {SETUP_SOURCE_CMD}"
APP_CMD = f"{PY} -m pipo app"
POOL_EXAMPLE = "--version v0.9 --spec bot_metadata_spec_v0.9"
MIN_PYTHON = (3, 11)
PACKAGES = (("duckdb", "duckdb"), ("pyarrow", "pyarrow"), ("yaml", "pyyaml"), ("jsonschema", "jsonschema"),
            ("streamlit", "streamlit"), ("playwright", "playwright"), ("PIL", "pillow"))


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str
    fix: str | None = None      # 안 됐을 때 고치는 명령

    def line(self) -> str:
        text = f"{'됨' if self.ok else '안 됨'}  {self.name}: {self.detail}"
        return text if self.ok or not self.fix else f"{text}\n      -> {self.fix}"


def pool_version_from_name(path: str | Path) -> str | None:
    """봇 파일 이름에서 버전: bibo_botpool_v0.9.parquet -> v0.9. 이름 규칙이 아니면 None."""
    m = re.fullmatch(r"(?:bibo|pipo)_botpool_(.+)\.parquet", Path(path).name)
    return m.group(1) if m else None


def chromium_status() -> tuple[bool, str]:
    """Playwright Chromium이 깔려 있는가. 내려받지 않는다. (됨, 설명). 다른 프로세스에서 확인(화면의 이벤트 루프와 무관)."""
    if importlib.util.find_spec("playwright") is None:
        return False, "playwright 패키지가 없음"
    code = ("from pathlib import Path\nfrom playwright.sync_api import sync_playwright\n"
            "with sync_playwright() as p:\n    x = p.chromium.executable_path\n"
            "print('OK' if Path(x).exists() else 'NO', x)")
    try:
        out = subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", code], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, f"확인하지 못함 ({type(e).__name__})"
    last = (out.stdout or "").strip().splitlines()[-1:] or [""]
    if out.returncode == 0 and last[0].startswith("OK"):
        return True, "설치됨"
    return False, "Chromium이 설치되어 있지 않음"


def check_python() -> Check:
    v = sys.version_info
    ok = (v.major, v.minor) >= MIN_PYTHON
    return Check("Python", ok, f"{v.major}.{v.minor}.{v.micro}" + ("" if ok else f" ({MIN_PYTHON[0]}.{MIN_PYTHON[1]} 이상 필요)"),
                 None if ok else "python.org에서 3.11 이상을 설치")


def check_packages() -> Check:
    missing = [pip for mod, pip in PACKAGES if importlib.util.find_spec(mod) is None]
    return Check("패키지", not missing, "필요한 패키지 설치됨" if not missing else "없음: " + ", ".join(missing),
                 None if not missing else INSTALL_CMD)


def check_db(db: str | Path) -> tuple[Check, Check]:
    """(DB 파일, 봇 집단). DB 파일이 없으면 만들지 않는다."""
    from pipo.paths import display
    p = Path(db)
    if not p.is_file():
        return (Check("DB 파일", False, f"{display(p)} 없음", SETUP_CMD),
                Check("봇 집단", False, "DB가 없어 확인하지 못함", POOL_WAYS))
    from pipo.store import StoreError, open_store
    try:
        with open_store(p) as repo:
            pools = repo.list_pools()
            origins = {m["pool_version"]: pool_origin(repo.get_pool_manifest(m["pool_version"])) for m in pools}
    except (StoreError, Exception) as e:  # noqa: BLE001 — 점검은 멈추지 않고 그대로 보여 줌
        return (Check("DB 파일", False, f"{display(p)} 열지 못함: {e}", None),
                Check("봇 집단", False, "DB를 열지 못해 확인하지 못함", None))
    if not pools:
        return Check("DB 파일", True, display(p)), Check("봇 집단", False, "들어 있는 봇 집단 없음", POOL_WAYS)
    text = ", ".join(f"{m['pool_version']} ({int(m['row_count']):,}명, {origins[m['pool_version']]})" for m in pools)
    return Check("DB 파일", True, display(p)), Check("봇 집단", True, text)


def check_chromium() -> Check:
    ok, detail = chromium_status()
    return Check("Chromium", ok, detail, None if ok else (INSTALL_CMD if "패키지" in detail else CHROMIUM_CMD))


def doctor(db: str | Path) -> list[Check]:
    return [check_python(), check_packages(), *check_db(db), check_chromium()]


def pool_origin(manifest) -> str:
    """들어 있는 봇 집단의 출처 한 줄: manifest의 원본 이름과 규칙 버전. 받은 파일을 넣은 경우에는 원본 기록이 없다."""
    m = manifest or {}
    src = m.get("source") or {}
    name = " ".join(str(x) for x in (src.get("dataset"), src.get("edition")) if x)
    rule = (m.get("rulebook") or {}).get("version")
    return f"원본 {name or '기록 없음(받은 파일)'}, 규칙 {rule or '기록 없음'}"


class SetupError(ValueError):
    """준비를 이어 갈 수 없음 (메시지를 그대로 보여 줌)."""


def setup_pool(db: str | Path, parquet: str | Path, pool_dir: str | Path, version: str | None = None,
               spec: str | None = None) -> str:
    """봇 파일을 DB에 넣는다. 이미 들어 있으면 넘어간다. 한 일을 한 줄로 돌려 준다."""
    from pipo import pool
    from pipo.store import open_store
    src = Path(parquet)
    if not src.is_file():
        raise SetupError(f"봇 파일이 없음: {src.as_posix()}")
    version = version or pool_version_from_name(src)
    if not version:
        raise SetupError("봇 파일 이름에서 버전을 알 수 없음 (이름 규칙: bibo_botpool_<버전>.parquet). "
                         f"버전과 명세 이름을 직접 넣으세요. 예: {POOL_EXAMPLE}")
    with open_store(db) as repo:
        have = {str(m["pool_version"]): m for m in repo.list_pools()}
        if version in have:
            return f"이미 됨  봇 집단: {version} ({int(have[version]['row_count']):,}명)"
        manifest = src.with_name(src.name[:-len(".parquet")] + ".manifest.json")
        if manifest.is_file():
            how = "옆의 manifest로 넣음"                      # 이미 `pool import`를 거친 파일
        else:
            spec = spec or f"bot_metadata_spec_{version}"      # 팀의 이름 규칙. 다르면 --spec
            pq_name, _ = pool.pool_file_names(version)
            if (Path(pool_dir) / pq_name).resolve() == src.resolve():
                raise SetupError(f"받은 파일이 봇 집단 폴더({Path(pool_dir).as_posix()}) 안에 같은 이름으로 있음. "
                                 "받은 파일은 다른 폴더(예: data/incoming/)에 두고 그 경로를 --pool로 주세요.")
            m = pool.import_pool(src, pool_dir, version, spec=spec)
            manifest = Path(m["_paths"]["manifest"])
            how = f"검사한 뒤 넣음 (명세 이름 {spec})"
        info = pool.install(repo, manifest)
    return f"됨  봇 집단: {info['pool_version']} {int(info['rows']):,}명 {how}"


def setup_source(db: str | Path, source: str | Path, pool_dir: str | Path, version: str | None = None) -> str:
    """원본에서 봇 파일을 만들어 DB에 넣는다 (`pool build` + `pool install`). 이미 된 단계는 넘어간다. 한 일을 한 줄로."""
    from pipo import pool, pool_build
    from pipo.store import open_store
    version = version or pool_build.rule_version(pool_build.tool_dir())
    with open_store(db) as repo:
        have = {str(m["pool_version"]): m for m in repo.list_pools()}
        if version in have:
            return f"이미 됨  봇 집단: {version} ({int(have[version]['row_count']):,}명)"
        pq_name, mf_name = pool.pool_file_names(version)
        manifest = Path(pool_dir) / mf_name
        if manifest.is_file() and (Path(pool_dir) / pq_name).is_file():
            how = f"전에 만들어 둔 파일로 넣음 ({Path(pool_dir).as_posix()})"      # 만들기는 됐고 넣기만 남은 경우
        else:
            manifest = Path(pool_build.build(source, pool_dir, version)["_paths"]["manifest"])
            how = "원본에서 만들어 넣음"
        info = pool.install(repo, manifest)
    return f"됨  봇 집단: {info['pool_version']} {int(info['rows']):,}명 {how}"
