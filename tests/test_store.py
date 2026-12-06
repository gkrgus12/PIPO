"""저장 계층 (pipo.store). 작은 합성 데이터만 씀."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pytest

from pipo import pool
from pipo.store import Repository, StoreError, open_store
from pipo.store.duckdb_store import SCHEMA_PATH, DuckDBStore, split_sql
from test_pool import _uuid, make_inputs

AXES = ("T1", "T2", "T3", "T4", "T5", "T6", "T7")


@pytest.fixture()
def pooled(tmp_path: Path):
    traits, personas = make_inputs(tmp_path, n=12)   # 나이 19, 23, ..., 63
    m = pool.export_pool(traits, personas, tmp_path / "out", "t-0001")
    repo = open_store(tmp_path / "db" / "pipo.duckdb")
    pool.install(repo, m["_paths"]["manifest"])
    yield repo, traits, personas
    repo.close()


def page_doc(page_id: str = "pg-1") -> dict:
    return {
        "schema_version": "v1", "page_id": page_id, "harness_version": "fixture-0",
        "viewport": {"w": 375, "h": 812, "device": "mobile"}, "page_height_px": 2400.5,
        "sources": [{"index": 0, "kind": "folder", "ref": "testpage", "sha256": "ab" * 32}],
        "warnings": ["외부 글꼴 실패"],
        "elements": [
            {"element_id": "e2", "order_idx": 1, "phase": "landing", "kind": "cta", "bbox": [0, 900, 375, 60],
             "interactive": True, "destination": "funnel_step_1", "label": "참여하기"},
            {"element_id": "e1", "order_idx": 0, "phase": "landing", "kind": "headline", "bbox": None,
             "text": "가을 이벤트", "text_chars": 6},
            {"element_id": "f1", "order_idx": 0, "phase": "funnel", "step_no": 1, "kind": "form",
             "bbox": [0, 0, 375, 300], "fields": [{"name": "phone", "required": None, "sensitive": True}]},
        ],
    }


def fake_run(uuids: list[str]) -> tuple[list[dict], list[dict], list[dict]]:
    bots, events, sessions = [], [], []
    for i, u in enumerate(uuids):
        bots.append({"persona_uuid": u, "in_target": i % 2 == 0, "sample_weight": 1.0 if i % 2 == 0 else 0.37,
                     "sample_u": 0.1 + i / 100, "sample_rank": i, "levels": {"T1": 3}})
        for s in range(3):
            events.append({"persona_uuid": u, "seq": s, "phase": "landing", "element_id": "e1" if s else None,
                           "step": "2_reach", "outcome": "seen", "dM": -0.1 * s, "dP": 1 / 3, "M_after": 0.5 - s,
                           "P_after": 1e-17 * s, "axis": "T2" if s else None, "u": None if s == 0 else 0.123456789,
                           "p": 0.5, "rule_id": "E2-REACH", "grade_rule_id": None, "detail": "x" if s == 2 else None,
                           "unknown": "required+sensitive" if s == 1 else None,
                           "participation": (None, True, False)[s]})
        sessions.append({"persona_uuid": u, "end_type": "exit_intent" if i % 2 else "submitted",
                         "end_element_id": "e1", "end_axis": "T2", "clicked": bool(i % 2), "click_element_id": None,
                         "submitted": False, "M_final": -0.25, "P_final": 0.75, "depth": 1.5,
                         "depth_unit": "screens", "depth_px": 1218.0 + i, "n_cta_judged": 1,
                         "cta_op_failed": [], "exit_share": {"e1": 0.6, "e2": 0.4}})
    return bots, events, sessions


# ---------------------------------------------------------------- 스키마·입구

def test_protocol_and_schema_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "s.duckdb"
    with open_store(db) as repo:
        assert isinstance(repo, Repository)
        repo.init_schema()
        repo.init_schema()
    with open_store(db) as repo:      # 다시 열어도 그대로
        assert repo.list_pools() == []
        assert repo.latest_pool_version() is None
        with pytest.raises(StoreError, match="적재된 봇 집단이 없음"):
            repo.candidates((25, 34), sigma=5, k=3)
    with pytest.raises(NotImplementedError):
        open_store("postgresql://localhost/pipo")


def test_schema_sql_is_portable() -> None:
    text = SCHEMA_PATH.read_text(encoding="utf-8")
    stmts = split_sql(text)
    names = sorted(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", text))
    assert names == sorted(["schema_meta", "pool_manifest", "persona_profile", "persona_trait_wide",
                            "persona_interest", "persona_trait_rule", "page", "page_element", "element_grade",
                            "experiment", "simulation_run", "bot", "bot_event_log"])
    low = " ".join(stmts).lower()   # 주석 제외
    for banned in ("read_parquet", "random(", "using sample", "screenshot", "hugeint", "struct", "list[",
                   "varchar[]", " json"):
        assert banned not in low
    assert re.search(r"owner\s+TEXT NULL", text)
    alters = re.findall(r"ALTER TABLE (\w+) ADD COLUMN IF NOT EXISTS (\w+)", text)
    assert len(alters) == 6
    assert len(stmts) == len(names) + 2 + len(alters)   # 인덱스 두 개 + 옛 DB 칸 맞추기
    for tbl, col in alters:
        create = re.search(rf"CREATE TABLE IF NOT EXISTS {tbl} \((.*?)\n\);", text, re.S).group(1)
        assert re.search(rf"^\s+{col}\s", create, re.M), (tbl, col)   # CREATE와 ALTER가 같은 칸


def test_schema_version_mismatch(tmp_path: Path) -> None:
    db = tmp_path / "v.duckdb"
    with open_store(db) as repo:
        repo.con.execute("UPDATE schema_meta SET meta_value = 'v0' WHERE meta_key = 'schema_version'")
    with pytest.raises(StoreError, match="스키마 버전"):
        DuckDBStore(db)
    with pytest.raises(StoreError, match="스키마 파일이 없음"):
        DuckDBStore(":memory:", schema_path=tmp_path / "none.sql")


def test_no_duckdb_import_outside_store() -> None:
    src = Path(__file__).resolve().parents[1] / "src" / "pipo"
    offenders = [p for p in src.rglob("*.py") if "store" not in p.parts and
                 re.search(r"^\s*(import|from)\s+duckdb", p.read_text(encoding="utf-8"), re.M)]
    assert offenders == []


# ---------------------------------------------------------------- 봇 후보

def test_candidates_match_personas_loader(pooled) -> None:
    """DB에서 읽은 후보 = personas.load_personas()와 같은 dict (+ province)."""
    from pipo.personas import load_personas
    repo, traits, personas = pooled
    want = load_personas(traits, personas)
    got = repo.candidates((19, 200), sigma=5, k=3)
    assert [g.pop("province") for g in got] == [w["region"] for w in want]
    assert got == want


def test_candidates_order_and_age_filter(pooled) -> None:
    repo, _, _ = pooled
    c = repo.candidates((25, 34), sigma=5, k=1)            # 나이 20 ~ 39
    ages = sorted(r["age"] for r in c)
    assert ages == [23, 27, 31, 35, 39]
    assert [r["persona_uuid"] for r in c] == sorted(r["persona_uuid"] for r in c)
    assert c == repo.candidates((25, 34), sigma=5, k=1)     # 다시 불러도 같음
    assert all(r["region"] == r["province"] for r in c)
    assert all(r["levels"]["T7"] == 3 and r["trait_status"]["T7"] == "unscored" for r in c)
    assert len(repo.candidates((25, 34), sigma=5, k=0)) == 2   # 27, 31
    assert len(repo.candidates((25, 34), sigma=2.5, k=2)) == 5  # 실수 경계 20.0 ~ 39.0
    with pytest.raises(StoreError, match="거꾸로"):
        repo.candidates((34, 25), sigma=5, k=1)
    with pytest.raises(StoreError, match="적재되지 않은"):
        repo.candidates((25, 34), sigma=5, k=1, pool_version="nope")


def test_candidates_feed_sample_bots(pooled) -> None:
    from pipo.sample import sample_bots
    repo, _, _ = pooled
    cfg = {"age_sigma": 5, "spill_cap": 0.2, "candidate_range_sigma": 3}
    c = repo.candidates((25, 34), sigma=5, k=3)
    a, ia = sample_bots(c, (25, 34), 4, 42, cfg)
    b, ib = sample_bots(list(reversed(c)), (25, 34), 4, 42, cfg)
    assert [x["persona_uuid"] for x in a] == [x["persona_uuid"] for x in b]
    assert ia == ib


def test_candidates_sex_province_interest_filters(tmp_path: Path) -> None:
    traits, personas = make_inputs(tmp_path, n=12, ints=True)   # 짝수 i만 INT_beauty = 5
    m = pool.export_pool(traits, personas, tmp_path / "out", "t-int")
    with open_store(":memory:") as repo:
        pool.install(repo, m["_paths"]["manifest"])
        allc = repo.candidates((19, 200), sigma=5, k=3, topic="beauty")
        f = repo.candidates((19, 200), sigma=5, k=3, topic="beauty", sexes=["여자"], provinces=("서울",))
        assert f == [c for c in allc if c["sex"] == "여자" and c["province"] == "서울"] and f
        g = repo.candidates((19, 200), sigma=5, k=3, topic="beauty", min_interest=5)
        assert g == [c for c in allc if c["interest_level"] is not None and c["interest_level"] >= 5] and g
        assert repo.candidates((19, 200), sigma=5, k=3, sexes=[]) == []
        assert repo.candidates((19, 200), sigma=5, k=3, provinces=["서울", "서울", "경기"]) == \
            repo.candidates((19, 200), sigma=5, k=3)
        with pytest.raises(StoreError, match="topic"):
            repo.candidates((19, 200), sigma=5, k=3, min_interest=3)


def test_install_rejects_duplicate_or_null_uuid(tmp_path: Path) -> None:
    """persona_* 표에 PK가 없으므로 적재 때 유일성을 따로 확인한다."""
    import pyarrow.parquet as pq
    p = tmp_path / "dup.parquet"
    with open_store(":memory:") as repo:
        for uu, want in (([_uuid(1), _uuid(1)], "중복 1개"), ([_uuid(1), None], "빈 값 1개")):
            pq.write_table(pa.table({"persona_uuid": pa.array(uu, pa.string()), "age": [30, 31],
                                     "sex": ["남자", "여자"], "province": ["서울", "경기"]}), p)
            with pytest.raises(StoreError, match=want):
                repo.install_pool(p, {"pool_version": "d1", "parquet_sha256": "x"})
        assert repo.list_pools() == [] and repo.con.execute("SELECT COUNT(*) FROM persona_profile").fetchone()[0] == 0
        pk = repo.con.execute("SELECT COUNT(*) FROM duckdb_constraints() WHERE constraint_type = 'PRIMARY KEY' "
                              "AND table_name LIKE 'persona%'").fetchone()[0]
        assert pk == 0


def test_two_pool_versions_same_uuids_kept_apart(tmp_path: Path) -> None:
    """같은 persona_uuid가 두 버전에 있어도 버전별 값으로 갈라 뽑힌다 (100만 행 시험의 작은 판)."""
    import pyarrow.parquet as pq
    uu = [_uuid(i) for i in range(300)]
    mk = {}
    for pv, lvl, n in (("v_a", 1, 300), ("v_b", 5, 120)):
        p = tmp_path / f"{pv}.parquet"
        cols = {"persona_uuid": uu[:n], "age": [19 + i % 60 for i in range(n)],
                "sex": ["남자" if i % 2 else "여자" for i in range(n)], "province": ["서울"] * n,
                **{ax: [lvl] * n for ax in AXES}, **{f"{ax}_status": ["scored"] * n for ax in AXES},
                "INT_status": ["unscored"] * n, "T1_rules": [f"{pv}-R"] * n}
        pq.write_table(pa.table(cols), p)
        mk[pv] = p
    with open_store(tmp_path / "two.duckdb") as repo:
        repo.install_pool(mk["v_a"], {"pool_version": "v_a", "parquet_sha256": "a", "rows": 300})
        repo.install_pool(mk["v_b"], {"pool_version": "v_b", "parquet_sha256": "b", "rows": 120})
        a = repo.candidates((19, 200), sigma=5, k=0, pool_version="v_a")
        b = repo.candidates((19, 200), sigma=5, k=0, pool_version="v_b")
        assert len(a) == 300 and len(b) == 120
        assert {c["levels"]["T1"] for c in a} == {1} and {c["levels"]["T1"] for c in b} == {5}
        assert repo.trait_rules(uu[0], "v_a") == {"T1": ["v_a-R"]}
        assert repo.trait_rules(uu[0], "v_b") == {"T1": ["v_b-R"]}
        repo.install_pool(mk["v_a"], {"pool_version": "v_a", "parquet_sha256": "a", "rows": 300})   # 다시 넣어도
        assert repo.count_profiles("v_a") == 300 and repo.count_profiles("v_b") == 120
        assert repo.con.execute("SELECT COUNT(*) FROM persona_trait_rule").fetchone()[0] == 420


def test_pool_version_selection(tmp_path: Path) -> None:
    traits, personas = make_inputs(tmp_path, n=12)
    m1 = pool.export_pool(traits, personas, tmp_path / "a", "t-0001")
    (tmp_path / "x").mkdir()
    t2, _ = make_inputs(tmp_path / "x", n=4)
    m2 = pool.export_pool(t2, personas, tmp_path / "b", "t-0002")
    with open_store(":memory:") as repo:
        pool.install(repo, m1["_paths"]["manifest"])
        pool.install(repo, m2["_paths"]["manifest"])
        assert repo.latest_pool_version() == "t-0002"
        assert len(repo.candidates((19, 200), sigma=5, k=3)) == 4
        assert len(repo.candidates((19, 200), sigma=5, k=3, pool_version="t-0001")) == 12
        assert [p["pool_version"] for p in repo.list_pools()] == ["t-0001", "t-0002"]


def test_install_rejects_bad_rows(tmp_path: Path) -> None:
    import pyarrow.parquet as pq
    base = {"persona_uuid": [_uuid(1)], "age": [30], "sex": ["남자"], "province": ["서울"]}
    with open_store(":memory:") as repo:
        p = tmp_path / "bad.parquet"
        pq.write_table(pa.table({**base, "T1": [9]}), p)
        with pytest.raises(StoreError, match="1~5"):
            repo.install_pool(p, {"pool_version": "b1", "parquet_sha256": "x"})
        pq.write_table(pa.table({**base, "age": [15]}), p)
        with pytest.raises(StoreError, match="19세"):
            repo.install_pool(p, {"pool_version": "b1", "parquet_sha256": "x"})
        pq.write_table(pa.table(base), p)
        with pytest.raises(StoreError, match="행 수"):
            repo.install_pool(p, {"pool_version": "b1", "parquet_sha256": "x", "rows": 2})
        pq.write_table(pa.table({k: v for k, v in base.items() if k != "province"}), p)
        with pytest.raises(StoreError, match="필수 열"):
            repo.install_pool(p, {"pool_version": "b1", "parquet_sha256": "x"})
        pq.write_table(pa.table({**base, "INT_a-b": [3]}), p)
        with pytest.raises(StoreError, match="INT 열"):
            repo.install_pool(p, {"pool_version": "b1", "parquet_sha256": "x"})
        with pytest.raises(StoreError, match="pool_version"):
            repo.install_pool(p, {})
        assert repo.list_pools() == []                         # 실패는 모두 되돌림
        # 최소 열만 (T* 없음) -> 3 + unscored, age_group 계산
        pq.write_table(pa.table({**base, "row_idx": [5]}), p)
        assert repo.install_pool(p, {"pool_version": "b2", "parquet_sha256": "x"}) == 1
        c = repo.candidates((30, 30), sigma=1, k=0)
        assert c[0]["levels"] == {a: 3 for a in AXES} and c[0]["row_idx"] == 5
        assert set(c[0]["trait_status"].values()) == {"unscored"}
        assert repo.con.execute("SELECT age_group FROM persona_profile").fetchone()[0] == "30대"


# ---------------------------------------------------------------- 페이지·등급

def test_page_roundtrip_and_grades(tmp_path: Path) -> None:
    with open_store(":memory:") as repo:
        doc = page_doc()
        assert repo.save_page(doc) == "pg-1"
        assert repo.get_page("pg-1") == doc
        assert repo.save_page(doc) == "pg-1"                   # 같은 내용 -> 그대로
        assert repo.get_page("none") is None
        row = repo.con.execute("SELECT destination, bbox_y, step_no FROM page_element WHERE element_id = 'e2'"
                               ).fetchone()
        assert row == ("funnel_step_1", 900.0, None)
        assert repo.con.execute("SELECT destination FROM page_element WHERE element_id = 'e1'").fetchone() == (None,)
        changed = page_doc()
        changed["page_height_px"] = 3000
        with pytest.raises(StoreError, match="replace"):
            repo.save_page(changed)
        grades = [{"element_id": "e2", "grade_id": "cta_ident", "level": 2, "rule_id": "G-CTA-02"},
                  {"element_id": "e1", "grade_id": "benefit", "level": None, "rule_id": None}]
        assert repo.save_grades("pg-1", grades, rulebook_version="v1") == 2
        assert repo.save_grades("pg-1", grades[:1], rulebook_version="v1") == 1   # 통째로 바꿈
        g = repo.get_grades("pg-1", rulebook_version="v1")
        assert [(x["element_id"], x["level"]) for x in g] == [("e2", 2)]
        repo.save_grades("pg-1", grades, rulebook_version="v2")
        assert len(repo.get_grades("pg-1")) == 3
        repo.save_page(changed, replace=True)                    # 바꾸면 등급도 지움
        assert repo.get_page("pg-1")["page_height_px"] == 3000 and repo.get_grades("pg-1") == []
        with pytest.raises(StoreError, match="저장되지 않은"):
            repo.save_grades("none", grades, rulebook_version="v1")
        with pytest.raises(StoreError, match="page_id"):
            repo.save_page({"elements": []})
        dup = page_doc("pg-dup")
        dup["elements"].append(dict(dup["elements"][0]))
        with pytest.raises(StoreError, match="중복"):
            repo.save_page(dup)
        assert repo.get_page("pg-dup") is None


# ---------------------------------------------------------------- 실행·이벤트

def _run_meta(**kw) -> dict:
    base = {"page_id": "pg-1", "topic": "TBD", "age_range": (25, 34), "seed": 42, "n_requested": 3,
            "engine_version": "v0", "pool_version": "t-0001", "has_placeholder": True,
            "placeholder_keys": ["k1"], "config": {"a": 1}, "summary": {"n": 3, "click_rate": 1 / 3}}
    base.update(kw)
    return base


@pytest.mark.parametrize("form", ["list", "pandas", "arrow"])
def test_run_events_roundtrip(form: str) -> None:
    uuids = [_uuid(3), _uuid(1), _uuid(2)]          # 일부러 uuid 순이 아닌 순서
    bots, events, sessions = fake_run(uuids)
    ev_in = {"list": events, "pandas": pd.DataFrame(events), "arrow": pa.Table.from_pylist(events)}[form]
    with open_store(":memory:") as repo:
        rid = repo.save_run(_run_meta(), bots, ev_in, sessions)
        assert re.fullmatch(r"[0-9a-f-]{36}", rid)
        assert repo.get_events(rid) == events
        assert repo.get_sessions(rid) == sessions
        b = repo.get_bots(rid)
        assert [x["persona_uuid"] for x in b] == uuids and [x["bot_id"] for x in b] == [0, 1, 2]
        assert [x["in_target"] for x in b] == [True, False, True]
        assert b[1]["sample_weight"] == 0.37 and b[1]["end_type"] == "exit_intent" and b[1]["M_final"] == -0.25
        assert [x["depth_px"] for x in b] == [1218.0, 1219.0, 1220.0]
        r = repo.get_run(rid)
        assert (r["age_lo"], r["age_hi"], r["n_bots"], r["n_in_target"]) == (25, 34, 3, 2)
        assert r["owner"] is None and r["status"] == "done" and r["has_placeholder"] is True
        assert r["summary"] == {"n": 3, "click_rate": 1 / 3} and r["placeholder_keys"] == ["k1"]
        assert r["created_at"].endswith("Z") and r["finished_at"] is None
        assert repo.get_run("none") is None


def test_events_without_unknown_key_and_missing_key() -> None:
    bots, events, sessions = fake_run([_uuid(1)])
    old = [{k: v for k, v in e.items() if k != "unknown"} for e in events]
    with open_store(":memory:") as repo:
        rid = repo.save_run(_run_meta(), bots, old)
        assert all(e["unknown"] is None for e in repo.get_events(rid))
        assert repo.get_sessions(rid) == []
        broken = [{k: v for k, v in e.items() if k != "dM"} for e in events]
        for ev in (broken, pa.Table.from_pylist(broken)):
            with pytest.raises(StoreError, match="dM"):
                repo.save_run(_run_meta(), bots, ev)
        assert len(repo.list_runs()) == 1                      # 실패한 실행은 안 남음


def test_participation_roundtrip_and_pandas_nan() -> None:
    """participation: True/False/None이 그대로. pandas에서 빠진 값(NaN)은 None (True로 바뀌지 않음)."""
    bots, events, sessions = fake_run([_uuid(1), _uuid(2)])
    with open_store(":memory:") as repo:
        rid = repo.save_run(_run_meta(), bots, events, sessions)
        assert [e["participation"] for e in repo.get_events(rid)] == [e["participation"] for e in events]
        typ = repo.con.execute("SELECT data_type FROM information_schema.columns WHERE table_name = "
                               "'bot_event_log' AND column_name = 'participation'").fetchone()[0]
        assert typ == "BOOLEAN"
        partial = [{k: v for k, v in e.items() if not (k == "participation" and v is None)} for e in events]
        df = pd.DataFrame(partial)
        assert df["participation"].isna().sum() == 2
        rid2 = repo.save_run(_run_meta(), bots, df, sessions)
        assert [e["participation"] for e in repo.get_events(rid2)] == [e["participation"] for e in events]
        no_col = [{k: v for k, v in e.items() if k != "participation"} for e in events]
        rid3 = repo.save_run(_run_meta(), bots, pa.Table.from_pylist(no_col), sessions)
        assert all(e["participation"] is None for e in repo.get_events(rid3))


# 칸을 더하기 전 스키마 (288c5e2): destination, depth_px, unknown, participation 없음
OLD_SCHEMA_TABLES = {
    "page_element": "page_id TEXT, element_id TEXT, elem_pos INTEGER, order_idx INTEGER, phase TEXT, "
                    "step_no INTEGER, kind TEXT, bbox_x DOUBLE, bbox_y DOUBLE, bbox_w DOUBLE, bbox_h DOUBLE, "
                    "facts_json TEXT, PRIMARY KEY (page_id, element_id)",
    "bot": "run_id TEXT, bot_id INTEGER, persona_uuid TEXT, in_target BOOLEAN, sample_weight DOUBLE, "
           "sample_u DOUBLE, sample_rank INTEGER, end_type TEXT, end_element_id TEXT, end_axis TEXT, "
           "clicked BOOLEAN, submitted BOOLEAN, m_final DOUBLE, p_final DOUBLE, session_json TEXT, "
           "PRIMARY KEY (run_id, bot_id)",
    "bot_event_log": "run_id TEXT, ev_idx INTEGER, persona_uuid TEXT, seq INTEGER, phase TEXT, element_id TEXT, "
                     "step TEXT, outcome TEXT, d_m DOUBLE, d_p DOUBLE, m_after DOUBLE, p_after DOUBLE, axis TEXT, "
                     "u DOUBLE, p DOUBLE, rule_id TEXT, grade_rule_id TEXT, detail TEXT, "
                     "PRIMARY KEY (run_id, persona_uuid, seq)",
}


def test_old_schema_db_gets_new_columns(tmp_path: Path) -> None:
    """옛 스키마로 만든 DB를 열면 빠진 칸이 더해지고, 옛 행은 NULL, 새 실행은 그대로 저장·조회."""
    import duckdb
    db = tmp_path / "old.duckdb"
    con = duckdb.connect(str(db))
    for tbl, cols in OLD_SCHEMA_TABLES.items():
        con.execute(f"CREATE TABLE {tbl} ({cols})")
    con.execute("CREATE TABLE schema_meta (meta_key TEXT PRIMARY KEY, meta_value TEXT NOT NULL)")
    con.execute("INSERT INTO schema_meta VALUES ('schema_version', 'v1')")
    con.execute("INSERT INTO bot_event_log VALUES ('old', 0, 'u', 0, 'landing', 'e1', '1_see', 'seen', "
                "0, 0, 0.5, 0.5, NULL, NULL, NULL, 'E1', NULL, NULL)")
    con.close()
    bots, events, sessions = fake_run([_uuid(1)])
    with open_store(db) as repo:
        cols = {t: {r[0] for r in repo.con.execute(f"DESCRIBE {t}").fetchall()} for t in OLD_SCHEMA_TABLES}
        assert "destination" in cols["page_element"] and "depth_px" in cols["bot"]
        assert {"unknown", "participation"} <= cols["bot_event_log"]
        old = repo.get_events("old")
        assert len(old) == 1 and old[0]["participation"] is None and old[0]["unknown"] is None
        repo.save_page(page_doc())
        rid = repo.save_run(_run_meta(), bots, events, sessions)
        assert repo.get_events(rid) == events
        assert repo.get_bots(rid)[0]["depth_px"] == 1218.0
        repo.init_schema()                      # 다시 불러도 같음
    with open_store(db) as repo:
        assert repo.get_events(rid) == events
        assert repo.get_page("pg-1")["elements"][0]["destination"] == "funnel_step_1"


def _pk_count(repo) -> int:
    return repo.con.execute("SELECT COUNT(*) FROM information_schema.table_constraints WHERE "
                            "constraint_type = 'PRIMARY KEY' AND table_name LIKE 'persona%'").fetchone()[0]


def test_old_db_pool_primary_keys_dropped(tmp_path: Path) -> None:
    """옛 스키마(persona_* PK 있음)로 적재한 DB를 열면 PK 없는 표로 옮겨 담고 내용·후보는 그대로."""
    old_sql = tmp_path / "old_schema.sql"
    old_sql.write_text(re.sub(r"\n    -- 유일 키 \(([^)]*)\): [^\n]*\n\);", r",\n    PRIMARY KEY (\1)\n);",
                              SCHEMA_PATH.read_text(encoding="utf-8")), encoding="utf-8")

    class OldStore(DuckDBStore):                 # 옮겨 담기 전 코드처럼 동작
        def _drop_pool_primary_keys(self, stmts):
            return []

    traits, personas = make_inputs(tmp_path, n=12, ints=True)
    m = pool.export_pool(traits, personas, tmp_path / "out", "t-0001")
    db = tmp_path / "pk.duckdb"
    with OldStore(db, schema_path=old_sql) as old:
        pool.install(old, m["_paths"]["manifest"])
        assert _pk_count(old) == 4
        before = old.candidates((19, 200), sigma=5, k=3, topic="beauty")
        rules = old.trait_rules(before[0]["persona_uuid"])
        n_rules = old.con.execute("SELECT COUNT(*) FROM persona_trait_rule").fetchone()[0]
        with pytest.raises(KeyError):                         # 옮기다 실패하면 모두 되돌림
            DuckDBStore._drop_pool_primary_keys(old, [])
        assert _pk_count(old) == 4 and old.candidates((19, 200), sigma=5, k=3, topic="beauty") == before
    with open_store(db) as mig:
        assert _pk_count(mig) == 0
        assert [r[0] for r in mig.con.execute("SELECT index_name FROM duckdb_indexes() "
                                              "WHERE table_name = 'persona_profile'").fetchall()] == ["idx_profile_age"]
        assert mig.candidates((19, 200), sigma=5, k=3, topic="beauty") == before
        assert mig.trait_rules(before[0]["persona_uuid"]) == rules
        assert mig.con.execute("SELECT COUNT(*) FROM persona_trait_rule").fetchone()[0] == n_rules
        assert mig._drop_pool_primary_keys([]) == []        # 다시는 옮길 것 없음
        pool.install(mig, m["_paths"]["manifest"])           # 같은 파일 다시 넣어도 그대로
        assert mig.candidates((19, 200), sigma=5, k=3, topic="beauty") == before


def test_run_validation_and_atomicity() -> None:
    bots, events, sessions = fake_run([_uuid(1), _uuid(2)])
    with open_store(":memory:") as repo:
        with pytest.raises(StoreError, match="없는 키"):
            repo.save_run(_run_meta(typo=1), bots, events)
        with pytest.raises(StoreError, match="필수"):
            repo.save_run(_run_meta(seed=None), bots, events)
        with pytest.raises(StoreError, match="두 번"):
            repo.save_run(_run_meta(), bots + bots[:1], events)
        with pytest.raises(StoreError, match="세션"):
            repo.save_run(_run_meta(), bots[:1], events, sessions)
        rid = repo.save_run(_run_meta(run_id="r-1", created_at="2026-11-29T09:00:00+09:00",
                                      finished_at="2026-11-29T00:00:01Z"), bots, events, sessions)
        with pytest.raises(StoreError, match="중복"):
            repo.save_run(_run_meta(run_id="r-1"), bots, events)
        # 이벤트 PK 충돌 -> 실행·봇까지 모두 되돌림
        with pytest.raises(Exception):
            repo.save_run(_run_meta(run_id="r-2"), bots, events + events[:1])
        assert repo.get_run("r-2") is None and repo.get_bots("r-2") == []
        r = repo.get_run(rid)
        assert r["created_at"] == "2026-11-29T00:00:00Z" and r["finished_at"] == "2026-11-29T00:00:01Z"
        with pytest.raises(StoreError, match="시각"):
            repo.save_run(_run_meta(created_at=123), bots, events)


def test_experiment_and_runs() -> None:
    bots, events, sessions = fake_run([_uuid(1)])
    with open_store(":memory:") as repo:
        eid = repo.save_experiment({"name": "원본 vs 변형", "kind": "variant", "config": {"seed": 42}})
        with pytest.raises(StoreError, match="중복"):
            repo.save_experiment({"experiment_id": eid})
        a = repo.save_run(_run_meta(experiment_id=eid, run_id="a", created_at="2026-11-29T00:00:00Z"),
                          bots, events, sessions)
        b = repo.save_run(_run_meta(experiment_id=eid, run_id="b", page_id="pg-2", owner="u1",
                                    created_at="2026-11-29T00:00:01Z"), bots, events, sessions)
        repo.save_run(_run_meta(run_id="c"), bots, [])
        e = repo.get_experiment(eid)
        assert e["run_ids"] == [a, b] and e["config"] == {"seed": 42} and e["owner"] is None
        assert repo.get_experiment("none") is None
        assert [r["run_id"] for r in repo.list_runs(experiment_id=eid)] == ["a", "b"]
        assert [r["run_id"] for r in repo.list_runs(owner="u1")] == ["b"]
        assert repo.get_events("c") == []


def test_same_input_same_db_content(tmp_path: Path) -> None:
    """같은 입력을 두 DB에 넣으면 (시각 열 빼고) 내용이 같다."""
    traits, personas = make_inputs(tmp_path, n=12)
    m = pool.export_pool(traits, personas, tmp_path / "out", "t-0001")
    bots, events, sessions = fake_run([_uuid(1), _uuid(2)])
    dumps = []
    for name in ("a", "b"):
        with open_store(tmp_path / f"{name}.duckdb") as repo:
            pool.install(repo, m["_paths"]["manifest"])
            pool.install(repo, m["_paths"]["manifest"])
            repo.save_page(page_doc())
            repo.save_run(_run_meta(run_id="r", created_at="2026-11-29T00:00:00Z"), bots, events, sessions)
            snap = {}
            for t in ("persona_profile", "persona_trait_wide", "persona_trait_rule", "persona_interest",
                      "page_element", "bot", "bot_event_log"):
                snap[t] = repo.con.execute(f"SELECT * FROM {t} ORDER BY ALL").fetchall()
            snap["run"] = {k: v for k, v in repo.get_run("r").items()}
            dumps.append(json.dumps(snap, default=str, sort_keys=True))
    assert dumps[0] == dumps[1]


def test_candidate_counts_match_candidates(pooled) -> None:
    """미리 세는 수 = candidates()가 돌려주는 후보의 수 (범위 안, 범위 밖)."""
    repo, _, _ = pooled
    for age in ((19, 200), (30, 39), (25, 25), (80, 90)):
        got = repo.candidates(age, sigma=5, k=3)
        inside = sum(1 for g in got if age[0] <= g["age"] <= age[1])
        assert repo.candidate_counts(age, sigma=5, k=3) == (inside, len(got) - inside)
