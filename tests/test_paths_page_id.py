"""설치본 기본 경로(pipo.paths)와 DB page_id 규칙(<facts.page_id>@<내용 sha256 12자리>) 시험.

- page_id: 측정 기록 필드(sources·captured_at·warnings·_notes 등)는 해시에서 빠지고, viewport·page_height_px·elements가
  바뀌면 새 id. 옛 내용으로 같은 원래 page_id가 저장된 DB에서도 실행이 막히지 않음 (단계 3 page_id 충돌 회귀)
- 경로: PIPO_DB > 저장소 data/ > 사용자 데이터 폴더. 저장소 밖처럼 꾸며도(repo_root=None) 설정·스키마는 패키지 사본으로
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import pytest

from pipo import paths, resources
from pipo.cli import main
from pipo.contracts import PageSource
from pipo.pipeline import page_content_sha256, run_simulation, stored_page_id
from pipo.store import open_store

from test_pipeline import FACE_SIGNUP, FACE_SIGNUP_PID, POOL_VERSION, _req, manifest, repo  # noqa: F401 (fixture)

ROOT = Path(__file__).resolve().parents[1]
# 저장소 경로를 기대하는 시험은 편집 모드 설치(pip install -e)에서만 뜻이 있음. 일반 설치본으로 돌리면 건너뜀
import pipo as _pipo  # noqa: E402
EDITABLE = Path(_pipo.__file__).resolve().is_relative_to(ROOT / "src")
needs_editable = pytest.mark.skipif(not EDITABLE, reason="편집 모드 설치(pip install -e .)에서만")


def _facts() -> dict:
    return json.loads(FACE_SIGNUP.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- page_id 규칙

def test_stored_page_id_format_and_measurement_fields_ignored():
    doc = _facts()
    pid = stored_page_id(doc)
    assert pid == f"face_signup_v0@{page_content_sha256(doc)[:12]}"
    other = copy.deepcopy(doc)
    other.update(sources=[], captured_at="2030-01-01T00:00:00Z", warnings=["다시 잼"], _notes=["메모"],
                 harness_version="x")
    assert stored_page_id(other) == pid
    reordered = {k: doc[k] for k in reversed(list(doc))}          # 최상위 키 순서와 무관
    reordered["elements"] = [dict(reversed(list(e.items()))) for e in doc["elements"]]  # 요소 안 키 순서와도 무관
    assert stored_page_id(reordered) == pid


@pytest.mark.parametrize("change", ["viewport", "height", "element_text", "element_order"])
def test_stored_page_id_changes_with_content(change):
    doc = _facts()
    new = copy.deepcopy(doc)
    if change == "viewport":
        new["viewport"]["w"] += 1
    elif change == "height":
        new["page_height_px"] += 1
    elif change == "element_text":
        new["elements"][0]["text_chars"] = (new["elements"][0].get("text_chars") or 0) + 1
    else:
        new["elements"][0], new["elements"][1] = new["elements"][1], new["elements"][0]
    assert stored_page_id(new) != stored_page_id(doc)
    assert stored_page_id(new).startswith("face_signup_v0@")


def test_old_record_under_original_page_id_does_not_block(repo):
    """예전 실행이 같은 원래 page_id(face_signup_v0)를 옛 내용으로 저장해 둔 DB에서도 돈다. 옛 기록은 그대로."""
    old = _facts()
    old["page_height_px"] = 1234
    old["elements"] = old["elements"][:3]
    repo.save_page(old)                                        # page_id = "face_signup_v0" (옛 방식)
    res = run_simulation(_req(), repo)
    assert res.page_id == FACE_SIGNUP_PID != "face_signup_v0"
    assert repo.get_page("face_signup_v0") == old
    assert repo.get_page(FACE_SIGNUP_PID)["page_height_px"] == _facts()["page_height_px"]


def test_same_content_remeasured_reuses_page(repo, tmp_path):
    """측정 기록만 다른 재측정은 같은 id: 다시 저장하지 않고 막히지도 않음 (처음 저장한 기록 유지)."""
    a = run_simulation(_req(), repo)
    doc = _facts()
    doc["captured_at"] = "2030-01-01T00:00:00Z"
    doc["warnings"] = ["재측정"]
    p = tmp_path / "again.json"
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    b = run_simulation(_req(pages=(PageSource("folder", "again", str(p)),)), repo)
    assert a.page_id == b.page_id == FACE_SIGNUP_PID
    assert repo.get_page(FACE_SIGNUP_PID)["captured_at"] == _facts()["captured_at"]
    assert a.summary == b.summary


# ---------------------------------------------------------------- 기본 경로

def test_default_db_env_wins(monkeypatch, tmp_path):
    monkeypatch.setenv("PIPO_DB", str(tmp_path / "x.duckdb"))
    assert paths.default_db_path() == tmp_path / "x.duckdb"


@needs_editable
def test_default_db_in_repo(monkeypatch):
    monkeypatch.delenv("PIPO_DB", raising=False)
    monkeypatch.delenv("BIBO_DB", raising=False)
    # 이 기기에 옛 이름의 파일만 있으면 그 파일을 그대로 엶 (아래 test_old_db_file_is_opened_as_is)
    new, old = ROOT / "data" / "pipo.duckdb", ROOT / "data" / "bibo.duckdb"
    assert paths.default_db_path() == (old if old.is_file() and not new.exists() else new)
    assert paths.default_pool_dir() == ROOT / "data" / "pool"


def test_old_db_file_is_opened_as_is(monkeypatch, tmp_path, capsys):
    """새 파일이 없고 옛 이름의 파일만 있으면 지우거나 옮기지 않고 그대로 열며 한 줄 안내. 새 파일이 생기면 새 파일."""
    monkeypatch.delenv("PIPO_DB", raising=False)
    monkeypatch.delenv("BIBO_DB", raising=False)
    monkeypatch.setattr(paths, "repo_root", lambda: tmp_path)
    monkeypatch.setattr(paths, "_told", set())
    (tmp_path / "data").mkdir()
    assert paths.default_db_path() == tmp_path / "data" / "pipo.duckdb"          # 둘 다 없으면 새 이름
    old = tmp_path / "data" / "bibo.duckdb"
    old.write_bytes(b"x")
    assert paths.default_db_path() == old and paths.default_db_path() == old
    err = capsys.readouterr().err
    assert err.count("pipo.duckdb로 바꾸면 이 안내가 사라집니다") == 1               # 안내는 한 번
    assert old.read_bytes() == b"x" and not (tmp_path / "data" / "pipo.duckdb").exists()   # 옮기거나 만들지 않음
    (tmp_path / "data" / "pipo.duckdb").write_bytes(b"y")
    assert paths.default_db_path() == tmp_path / "data" / "pipo.duckdb"


def test_old_env_names_are_still_read_with_a_notice(monkeypatch, tmp_path, capsys):
    from pipo import env
    monkeypatch.setattr(env, "_told", set())
    monkeypatch.delenv("PIPO_DB", raising=False)
    monkeypatch.setenv("BIBO_DB", str(tmp_path / "old.duckdb"))
    assert paths.default_db_path() == tmp_path / "old.duckdb" and paths.default_db_path() == tmp_path / "old.duckdb"
    assert capsys.readouterr().err.count("BIBO_DB는 옛 이름입니다. PIPO_DB으로 바꾸면") == 1
    monkeypatch.setenv("PIPO_DB", str(tmp_path / "new.duckdb"))                    # 새 이름이 있으면 새 이름
    assert paths.default_db_path() == tmp_path / "new.duckdb" and not capsys.readouterr().err
    assert env.getenv("PIPO_NOT_SET", "기본") == "기본"


def test_default_db_outside_repo_uses_user_data_dir(monkeypatch, tmp_path):
    monkeypatch.delenv("PIPO_DB", raising=False)
    monkeypatch.delenv("BIBO_DB", raising=False)
    monkeypatch.setattr(paths, "repo_root", lambda: None)
    monkeypatch.setenv("LOCALAPPDATA" if os.name == "nt" else "XDG_DATA_HOME", str(tmp_path))
    assert paths.default_db_path() == tmp_path / "pipo" / "pipo.duckdb"
    assert paths.default_pool_dir() == tmp_path / "pipo" / "pool"


@needs_editable
@pytest.mark.parametrize("rel", ["config/engine_params_v1.yaml", "config/sampling_v1.yaml",
                                 "config/element_rulebook_v1.csv", "schemas/page_facts_v1.json"])
def test_config_path_outside_repo_falls_back_to_package_copy(monkeypatch, tmp_path, rel):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(resources, "repo_root", lambda: None)
    got = paths.config_path(rel)
    assert got.is_file() and got == ROOT / "src" / "pipo" / rel
    assert paths.config_path("config/없는파일.yaml") == Path("config/없는파일.yaml")  # 없으면 받은 그대로


def test_cli_simulate_from_other_folder_with_env_db(monkeypatch, tmp_path, manifest, capsys):
    """현재 폴더가 저장소가 아니어도 기본 설정으로 돌고, --db를 빼면 PIPO_DB를 씀."""
    db = tmp_path / "home" / "pipo.duckdb"
    monkeypatch.setenv("PIPO_DB", str(db))
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    assert main(["db", "init"]) == 0 and db.is_file()
    assert main(["pool", "install", "--manifest", str(manifest)]) == 0
    capsys.readouterr()
    assert main(["simulate", "--facts", str(FACE_SIGNUP), "--age", "25-34", "--topic", "finance", "--n", "20",
                 "--seed", "42", "--placeholders", "--json"]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["page_id"] == FACE_SIGNUP_PID and out["pool_version"] == POOL_VERSION and out["n_events"] > 0
    with open_store(db) as r:
        assert r.get_run(out["run_id"])["config"]["facts_page_id"] == "face_signup_v0"
    assert not (work / "data").exists()
