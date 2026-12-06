"""봇 집단 파일을 원본에서 만든다: `pipo pool build`, `pipo setup --source`, `pipo doctor`의 출처 표시.

원본은 테스트 안에서 만든 작은 가짜다 (채점에 쓰는 열만 있는 몇 십 행). 실제 원본은 쓰지 않고, 아무것도 내려받지 않는다.
만들기는 저장소의 채점 도구(tools/segment_analysis)를 그대로 실행하므로 그 도구가 쓰는 scipy가 없으면 건너뛴다.
"""
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pipo import pool, pool_build, setup_check as S
from pipo.cli import main
from pipo.store import open_store

OCEAN = '{"t_score": %d, "label": "보통", "description": "설명"}'


def make_source(path: Path, n: int = 40, drop=()) -> Path:
    """Extended판과 같은 열 이름을 가진 가짜 원본. drop에 든 열은 뺀다."""
    cols = {
        "uuid": [f"{i + 1:032x}" for i in range(n)],
        "age": [19 + (i * 7) % 60 for i in range(n)],
        "sex": ["여자" if i % 2 else "남자" for i in range(n)],
        "occupation": ["경리 사무원"] * n,
        "region": ["서울" if i % 3 else "부산" for i in range(n)],
        "income_bracket": ["250~350만원"] * n,
        "family_type": ["혼자 거주"] * n,
        "marital_status": ["미혼"] * n,
        "economic_activity_status": ["취업자"] * n,
        "education_level": ["고등학교"] * n,
        "bachelors_field": ["해당없음"] * n,
        "housing_tenure": ["자가"] * n,
        "skills_and_expertise_list": ["['고객 응대', '재고 관리']"] * n,
        "hobbies_and_interests_list": ["['동네 친구들과의 수다', '영화 감상']"] * n,
        "openness": [OCEAN % (30 + i) for i in range(n)],
        "conscientiousness": [OCEAN % (70 - i) for i in range(n)],
        "extraversion": [OCEAN % (40 + (i * 3) % 25) for i in range(n)],
        "agreeableness": [OCEAN % 50] * n,
        "neuroticism": [OCEAN % (35 + (i * 5) % 30) for i in range(n)],
        "persona": ["서술 원문 (봇 파일에 들어가면 안 됨)"] * n,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table({k: v for k, v in cols.items() if k not in drop}), path)
    return path


@pytest.fixture()
def scoring():
    pytest.importorskip("scipy", reason='봇 파일 만들기는 채점 도구의 scipy가 필요: pip install -e ".[pool]"')
    pytest.importorskip("pandas")


@pytest.fixture()
def browser_ok(monkeypatch):
    monkeypatch.setattr(S, "chromium_status", lambda: (True, "설치됨"))


def test_build_makes_the_pool_file_and_a_manifest_that_says_where_it_came_from(tmp_path: Path, scoring):
    src = make_source(tmp_path / "raw" / "ko_KR.parquet")
    m = pool_build.build(src, tmp_path / "out", quiet=True)
    version = pool_build.rule_version(pool_build.tool_dir())
    pq_path, mf_path = tmp_path / "out" / f"bibo_botpool_{version}.parquet", tmp_path / "out" / f"bibo_botpool_{version}.manifest.json"
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == [mf_path.name, pq_path.name]      # 중간 파일은 남기지 않음
    doc = json.loads(mf_path.read_text(encoding="utf-8"))
    assert doc["pool_version"] == version == m["pool_version"] and doc["rows"] == 40
    assert doc["parquet_sha256"] == pool.sha256_file(pq_path)
    assert doc["rulebook"]["version"] == f"bot_metadata_spec_{version}" and doc["rulebook"]["sha256"]
    source = doc["source"]
    assert (source["dataset"], source["edition"]) == ("NVIDIA Nemotron-Personas-Korea", "Extended")
    assert source["files"] == [{"name": "ko_KR.parquet", "sha256": pool.sha256_file(src)}] and source["row_range"] == [0, 39]
    assert set(source["scoring"]["mappings_sha256"]) == set(pool_build.MAPPING_FILES) and "scipy" in source["scoring"]["packages"]
    assert doc["license"]["status"] == "NVIDIA Dataset License Agreement"
    assert "Extended의 파생물" in doc["license"]["notice"] and "재배포 가능 여부는 각자 확인" in doc["license"]["notice"]
    table = pq.read_table(pq_path)
    assert table.num_rows == 40 and len(table.schema.names) == 40 and "persona" not in table.schema.names
    assert all(1 <= v <= 5 for axis in ("T1", "T2", "T3", "T4", "T5", "T6", "T7") for v in table[axis].to_pylist())
    pool.verify_pool(mf_path)                                                         # 받은 파일과 같은 검사를 통과

    again = pool_build.build(src, tmp_path / "out2", quiet=True)                      # 같은 원본이면 같은 파일
    assert again["parquet_sha256"] == doc["parquet_sha256"]
    with pytest.raises(pool.PoolError, match="이미 있음"):
        pool_build.build(src, tmp_path / "out", quiet=True)
    assert pool_build.build(src, tmp_path / "out", quiet=True, replace=True)["parquet_sha256"] == doc["parquet_sha256"]


def test_build_refuses_a_source_without_the_needed_columns(tmp_path: Path):
    """Extended판이 아닌 원본(성격 점수 열 없음): 무엇이 없는지와 어디서 받는지 알려 주고 멈춘다. 채점을 시작하지 않는다."""
    base = make_source(tmp_path / "base.parquet", drop=("openness", "conscientiousness", "extraversion", "agreeableness", "neuroticism"))
    files = pool_build.source_files(base)
    need = list(pool_build._tool_config(pool_build.tool_dir()).SOURCE_COLUMNS)
    with pytest.raises(pool.PoolError) as err:
        pool_build.check_source(files, need)
    text = str(err.value)
    assert "openness" in text and "neuroticism" in text and "Extended판이 아닌" in text and "NGC" in text and "docs/INSTALL.md" in text
    short = make_source(tmp_path / "short.parquet", drop=("education_level",))
    with pytest.raises(pool.PoolError, match="education_level") as err:
        pool_build.check_source(pool_build.source_files(short), need)
    assert "Extended판이 아닌" not in str(err.value)
    with pytest.raises(pool.PoolError, match="원본이 없음"):
        pool_build.source_files(tmp_path / "nope.parquet")
    (tmp_path / "empty").mkdir()
    with pytest.raises(pool.PoolError, match="parquet 파일이 없음"):
        pool_build.source_files(tmp_path / "empty")
    assert pool_build.check_source(pool_build.source_files(make_source(tmp_path / "ok" / "a.parquet")), need) == 40
    assert pool_build.source_files(tmp_path / "ok") == [tmp_path / "ok" / "a.parquet"]           # 폴더를 줘도 됨


def test_cli_build_and_setup_refuse_the_basic_edition(tmp_path: Path, capsys, browser_ok, scoring):
    base = make_source(tmp_path / "base.parquet", drop=("openness", "neuroticism"))
    assert main(["pool", "build", "--source", str(base), "--out", str(tmp_path / "out")]) == 1
    assert "실행 거부" in capsys.readouterr().err and not (tmp_path / "out").exists()
    assert main(["setup", "--source", str(base), "--db", str(tmp_path / "d.duckdb"), "--pool-dir", str(tmp_path / "pool")]) == 1
    err = capsys.readouterr().err
    assert "안 됨  봇 집단" in err and "openness" in err and "NGC" in err


def test_setup_from_source_builds_then_installs_and_doctor_shows_the_origin(tmp_path: Path, capsys, browser_ok, scoring):
    src = make_source(tmp_path / "raw" / "ko_KR.parquet")
    version = pool_build.rule_version(pool_build.tool_dir())
    db, pool_dir = tmp_path / "data" / "pipo.duckdb", tmp_path / "data" / "pool"
    args = ["setup", "--source", str(src), "--db", str(db), "--pool-dir", str(pool_dir)]
    assert main(args) == 0
    first = capsys.readouterr().out
    assert f"됨  봇 집단: {version} 40명 원본에서 만들어 넣음" in first and "준비 끝" in first
    assert main(args) == 0                                                            # 다시 돌리면 만들지 않고 넘어감
    assert f"이미 됨  봇 집단: {version} (40명)" in capsys.readouterr().out
    with open_store(db) as repo:
        assert [(m["pool_version"], m["row_count"]) for m in repo.list_pools()] == [(version, 40)]
    main(["doctor", "--db", str(db)])                                                # 종료 코드는 이 기기의 다른 준비 상태에 따라 다름
    assert f"봇 집단: {version} (40명, 원본 NVIDIA Nemotron-Personas-Korea Extended, 규칙 bot_metadata_spec_{version})" in capsys.readouterr().out
    other = tmp_path / "other.duckdb"                                                 # 만들어 둔 파일이 있으면 넣기만
    assert main(["setup", "--source", str(src), "--db", str(other), "--pool-dir", str(pool_dir)]) == 0
    assert "전에 만들어 둔 파일로 넣음" in capsys.readouterr().out
    assert main(["setup", "--source", str(src), "--pool", str(src), "--db", str(other), "--pool-dir", str(pool_dir)]) == 1
    assert "가운데 하나만" in capsys.readouterr().err


def test_doctor_and_setup_show_both_ways_when_there_is_no_pool(tmp_path: Path, capsys, browser_ok):
    db = tmp_path / "pipo.duckdb"
    assert main(["setup", "--db", str(db)]) == 1
    err = capsys.readouterr().err
    assert "--pool도 --source도 없음" in err and S.SETUP_CMD in err and S.SETUP_SOURCE_CMD in err
    assert main(["doctor", "--db", str(db)]) == 1
    out = capsys.readouterr().out
    assert "안 됨  봇 집단: 들어 있는 봇 집단 없음" in out and S.SETUP_CMD in out and S.SETUP_SOURCE_CMD in out
    assert S.pool_origin({"source": {"dataset": None}, "rulebook": {"version": "bot_metadata_spec_v0.9"}}) == "원본 기록 없음(받은 파일), 규칙 bot_metadata_spec_v0.9"
    assert S.pool_origin(None) == "원본 기록 없음(받은 파일), 규칙 기록 없음"
