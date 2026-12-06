"""처음 설치: `pipo setup`(준비), `pipo doctor`(점검), 화면의 준비 안 됨 안내. 봇 파일은 테스트 안에서 만든 작은 가짜."""
from pathlib import Path

import pytest
from test_pool import make_v08

from pipo import setup_check as S
from pipo.cli import main
from pipo.store import open_store


@pytest.fixture()
def browser_ok(monkeypatch):
    """Chromium 확인은 이 기기의 설치 상태와 무관하게 '됨'으로 둔다 (내려받지 않음)."""
    monkeypatch.setattr(S, "chromium_status", lambda: (True, "설치됨"))


def test_setup_in_an_empty_folder_twice(tmp_path: Path, capsys, browser_ok):
    """빈 폴더에서 한 번에 준비되고, 다시 돌리면 이미 된 단계를 넘어간다."""
    (tmp_path / "incoming").mkdir()
    src = make_v08(tmp_path / "incoming" / "bibo_botpool_v0.9-t.parquet")
    db, pool_dir = tmp_path / "data" / "pipo.duckdb", tmp_path / "data" / "pool"
    args = ["setup", "--pool", str(src), "--db", str(db), "--pool-dir", str(pool_dir)]
    assert main(args) == 0
    first = capsys.readouterr().out
    assert "됨  DB" in first and "이미 됨  DB" not in first
    assert "됨  봇 집단: v0.9-t 8명" in first and "bot_metadata_spec_v0.9-t" in first        # 버전은 파일 이름에서
    assert "준비 끝. 다음: " + S.APP_CMD in first
    assert db.is_file() and (pool_dir / "bibo_botpool_v0.9-t.manifest.json").is_file()
    assert main(args) == 0
    second = capsys.readouterr().out
    assert "이미 됨  DB" in second and "이미 됨  봇 집단: v0.9-t (8명)" in second
    with open_store(db) as repo:
        assert [(m["pool_version"], m["row_count"]) for m in repo.list_pools()] == [("v0.9-t", 8)]
    assert main(["setup", "--db", str(db)]) == 0                                       # --pool 없이도 이미 됐으면 통과
    assert "이미 됨  봇 집단: v0.9-t (8명)" in capsys.readouterr().out


def test_setup_says_what_to_pass_when_the_file_name_has_no_version(tmp_path: Path, capsys, browser_ok):
    src = make_v08(tmp_path / "bots.parquet")
    db = tmp_path / "pipo.duckdb"
    assert main(["setup", "--pool", str(src), "--db", str(db), "--pool-dir", str(tmp_path / "pool")]) == 1
    err = capsys.readouterr().err
    assert "버전을 알 수 없음" in err and S.POOL_EXAMPLE in err
    assert main(["setup", "--pool", str(src), "--version", "v9", "--spec", "spec_v9", "--db", str(db),
                 "--pool-dir", str(tmp_path / "pool")]) == 0
    assert "봇 집단: v9 8명" in capsys.readouterr().out


def test_setup_does_not_download_the_browser(tmp_path: Path, capsys, monkeypatch):
    """Chromium이 없으면 내려받지 않고 깔아야 할 명령 한 줄을 보여 준다. 나머지 단계는 끝낸다."""
    monkeypatch.setattr(S, "chromium_status", lambda: (False, "Chromium이 설치되어 있지 않음"))
    src = make_v08(tmp_path / "bibo_botpool_v0.9-t.parquet")
    assert main(["setup", "--pool", str(src), "--db", str(tmp_path / "d.duckdb"), "--pool-dir", str(tmp_path / "pool")]) == 1
    got = capsys.readouterr()
    assert "봇 집단: v0.9-t 8명" in got.out and "준비 끝" not in got.out
    assert "안 됨  Chromium" in got.err and S.CHROMIUM_CMD in got.err


def test_doctor_catches_missing_db_and_missing_pool(tmp_path: Path, capsys, browser_ok):
    db = tmp_path / "pipo.duckdb"
    assert main(["doctor", "--db", str(db)]) == 1
    out = capsys.readouterr().out
    assert "안 됨  DB 파일" in out and S.SETUP_CMD in out and not db.exists()          # 점검은 DB를 만들지 않음
    assert main(["db", "init", "--db", str(db)]) == 0
    capsys.readouterr()
    assert main(["doctor", "--db", str(db)]) == 1
    out = capsys.readouterr().out
    assert "됨  DB 파일" in out and "안 됨  봇 집단: 들어 있는 봇 집단 없음" in out
    src = make_v08(tmp_path / "bibo_botpool_v0.9-t.parquet")
    assert main(["setup", "--pool", str(src), "--db", str(db), "--pool-dir", str(tmp_path / "pool")]) == 0
    capsys.readouterr()
    assert main(["doctor", "--db", str(db)]) == 0
    out = capsys.readouterr().out
    assert "됨  봇 집단: v0.9-t (8명, 원본 기록 없음(받은 파일), 규칙 bot_metadata_spec_v0.9-t)" in out and "안 됨" not in out


def test_input_screen_says_why_it_is_not_ready(tmp_path: Path):
    """봇 집단이 없으면 입력 화면 맨 위에 이유와 고치는 명령이 나오고, 버튼 옆에 빠진 것이 적힌다."""
    from streamlit.testing.v1 import AppTest

    def app(db):
        import streamlit as st
        from pipo.app import analysis_input as A
        A.show(db, lambda _db: {"exists": False, "pools": [], "error": None}, lambda: None, lambda: 42)

    at = AppTest.from_function(app, args=(str(tmp_path / "pipo.duckdb"),)).run(timeout=30)
    assert not at.exception
    warnings = " ".join(w.value for w in at.warning)
    assert "봇 집단" in warnings and "분석을 시작할 수 없습니다" in warnings
    assert any(S.SETUP_CMD in c.value for c in at.code)
    captions = " ".join(c.value for c in at.caption)
    assert "분석을 시작하려면 필요한 것: 봇 집단, HTML 파일, 주제" in captions
    start = next(b for b in at.button if b.label == "분석 시작")
    assert start.disabled
