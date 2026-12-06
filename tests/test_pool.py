"""봇 집단 파일 export / install (schemas/bot_pool_v1.md). 작은 합성 데이터만 씀."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pipo import pool
from pipo.store import open_store

AXES6 = ("T1", "T2", "T3", "T4", "T5", "T6")


def _uuid(i: int) -> str:
    return f"{i:032x}"


def make_inputs(tmp: Path, n: int = 12, ints: bool = False) -> tuple[Path, Path]:
    """채점 jsonl(T1~T6) + 서술·이름·주소가 섞인 페르소나 parquet."""
    traits = tmp / "traits.jsonl"
    lines = []
    for i in range(n):
        for j, ax in enumerate(AXES6):
            lines.append(json.dumps({
                "persona_uuid": _uuid(i), "row_idx": 100 + i, "axis_id": ax, "rulebook_version": "v2",
                "final_level": (i + j) % 5 + 1, "matched_rules": [f"{ax}-PRI-AGE-0{i % 3}", f"{ax}-EXC-01"],
                "evidence_field": "persona", "evidence_text": f"비밀 서술 {i}",
            }, ensure_ascii=False))
        if ints and i % 2 == 0:
            lines.append(json.dumps({"persona_uuid": _uuid(i), "axis_id": "INT_beauty", "final_level": 5,
                                     "rulebook_version": "v2"}))
    traits.write_text("\n".join(lines) + "\n", encoding="utf-8")
    personas = tmp / "personas.parquet"
    # 일부러 uuid 역순 + 채점 안 된 사람 1명 추가
    ids = list(reversed(range(n))) + [n]
    pq.write_table(pa.table({
        "uuid": [_uuid(i) for i in ids],
        "first_name": [f"이름{i}" for i in ids],
        "street_name": ["어느길"] * len(ids),
        "age": [19 + i * 4 for i in ids],
        "sex": ["남자" if i % 2 else "여자" for i in ids],
        "region": ["경기" if i % 3 else "서울" for i in ids],
        "district": ["경기-부천시"] * len(ids),
        "row_idx": [100 + i for i in ids],
        "income_bracket": ["중"] * len(ids),
        "economic_activity_status": ["취업"] * len(ids),
        "family_type": ["1인 가구"] * len(ids),
        "persona": [f"비밀 서술 {i}" for i in ids],
        "professional_persona": ["서술"] * len(ids),
        "ocean_O": [50] * len(ids),
    }), personas)
    return traits, personas


@pytest.fixture()
def exported(tmp_path: Path) -> dict:
    traits, personas = make_inputs(tmp_path)
    return pool.export_pool(traits, personas, tmp_path / "out", "t-0001", created_at="2026-11-29T00:00:00Z",
                            source={"dataset": "synthetic", "revision": None, "row_range": None, "sampling": None})


def test_export_columns_and_values(exported: dict) -> None:
    t = pq.read_table(exported["_paths"]["parquet"])
    names = set(t.column_names)
    for banned in ("first_name", "street_name", "district", "persona", "professional_persona", "ocean_O",
                   "evidence_text", "uuid", "region"):
        assert banned not in names
    assert {"persona_uuid", "age", "sex", "province", "INT_status", "T7", "T7_status", "T1_rules"} <= names
    rows = t.to_pylist()
    assert len(rows) == 12 == exported["rows"]                     # 채점 안 된 1명은 빠짐
    assert [r["persona_uuid"] for r in rows] == sorted(r["persona_uuid"] for r in rows)
    assert all(r["T7"] == 3 and r["T7_status"] == "unscored" and r["T7_rules"] is None for r in rows)
    assert all(r["INT_status"] == "unscored" for r in rows)
    assert all(1 <= r[ax] <= 5 and r[f"{ax}_status"] == "scored" for r in rows for ax in AXES6)
    r0 = rows[0]
    assert r0["persona_uuid"] == _uuid(0) and r0["age"] == 19 and r0["province"] == "서울"
    assert r0["T1_rules"] == "T1-PRI-AGE-00;T1-EXC-01" and r0["age_group"] == "10대"
    assert r0["economic_status"] == "취업" and r0["row_idx"] == 100
    assert t.schema.field("T1").type == pa.int8() and t.schema.field("age").type == pa.int16()
    assert exported["axes"]["T7"] == "unscored" and exported["axes"]["T1"] == "scored"
    assert exported["rulebook"]["version"] == "v2" and exported["topics"] == []


def test_export_twice_same_bytes(tmp_path: Path) -> None:
    traits, personas = make_inputs(tmp_path)
    a = pool.export_pool(traits, personas, tmp_path / "a", "t-0001")
    b = pool.export_pool(traits, personas, tmp_path / "b", "t-0001")
    assert a["parquet_sha256"] == b["parquet_sha256"]
    mf = json.loads(Path(a["_paths"]["manifest"]).read_text(encoding="utf-8"))
    assert mf["parquet_sha256"] == pool.sha256_file(a["_paths"]["parquet"])
    assert "_paths" not in mf


def test_export_with_interest_and_rulebook(tmp_path: Path) -> None:
    traits, personas = make_inputs(tmp_path, ints=True)
    rb = tmp_path / "rulebook.csv"
    rb.write_text("rule_id\nT1-PRI-AGE-00\n", encoding="utf-8")
    m = pool.export_pool(traits, personas, tmp_path / "o", "t-int", rulebook_path=rb)
    assert m["topics"] == ["beauty"] and m["rulebook"]["sha256"] == pool.sha256_file(rb)
    rows = pq.read_table(m["_paths"]["parquet"]).to_pylist()
    assert rows[0]["INT_beauty"] == 5 and rows[0]["INT_status"] == "scored"
    assert rows[1]["INT_beauty"] is None and rows[1]["INT_status"] == "unscored"
    with open_store(":memory:") as repo:
        pool.install(repo, m["_paths"]["manifest"])
        c = {r["persona_uuid"]: r for r in repo.candidates((19, 80), sigma=5, k=3, topic="beauty")}
        assert c[_uuid(0)]["interest_level"] == 5 and c[_uuid(0)]["interest_status"] == "scored"
        assert c[_uuid(1)]["interest_level"] is None and c[_uuid(1)]["interest_status"] == "unscored"
        c2 = repo.candidates((19, 80), sigma=5, k=3)
        assert all(r["interest_level"] is None for r in c2)


def test_install_and_reinstall_same_result(exported: dict) -> None:
    with open_store(":memory:") as repo:
        info = pool.install(repo, exported["_paths"]["manifest"])
        assert info["rows"] == 12
        first = repo.candidates((19, 80), sigma=5, k=3)
        rules = repo.trait_rules(_uuid(0))
        pool.install(repo, exported["_paths"]["manifest"])
        assert repo.candidates((19, 80), sigma=5, k=3) == first
        assert repo.count_profiles() == 12
        assert rules == repo.trait_rules(_uuid(0))
        assert rules["T1"] == ["T1-PRI-AGE-00", "T1-EXC-01"] and "T7" not in rules
        pools = repo.list_pools()
        assert [p["pool_version"] for p in pools] == ["t-0001"]
        assert pools[0]["parquet_sha256"] == exported["parquet_sha256"]
        assert repo.get_pool_manifest("t-0001")["rows"] == 12


def test_sha256_mismatch_rejected(exported: dict, tmp_path: Path) -> None:
    mf = Path(exported["_paths"]["manifest"])
    m = json.loads(mf.read_text(encoding="utf-8"))
    m["parquet_sha256"] = "0" * 64
    bad = tmp_path / "out" / "bad.manifest.json"
    bad.write_text(json.dumps(m), encoding="utf-8")
    with open_store(":memory:") as repo:
        with pytest.raises(pool.PoolIntegrityError, match="sha256"):
            pool.install(repo, bad)
        assert repo.list_pools() == []


def test_tampered_parquet_rejected(exported: dict, tmp_path: Path) -> None:
    pqp = Path(exported["_paths"]["parquet"])
    data = bytearray(pqp.read_bytes())
    data[len(data) // 2] ^= 0xFF
    pqp.write_bytes(bytes(data))
    with open_store(":memory:") as repo, pytest.raises(pool.PoolIntegrityError):
        pool.install(repo, exported["_paths"]["manifest"])


def test_rows_mismatch_rejected(exported: dict) -> None:
    mf = Path(exported["_paths"]["manifest"])
    m = json.loads(mf.read_text(encoding="utf-8"))
    m["rows"] = 99
    mf.write_text(json.dumps(m), encoding="utf-8")
    with pytest.raises(pool.PoolIntegrityError, match="행 수"):
        pool.verify_pool(mf)


def test_narrative_column_rejected(tmp_path: Path) -> None:
    t = pa.table({"persona_uuid": [_uuid(1)], "age": pa.array([30], pa.int16()), "sex": ["남자"],
                  "province": ["서울"], "persona": ["서술"]})
    with pytest.raises(pool.PoolError, match="서술·식별"):
        pool.check_pool_schema(t.schema)
    t2 = pa.table({"persona_uuid": [_uuid(1)], "age": [30], "sex": ["남자"], "province": ["서울"]})
    with pytest.raises(pool.PoolError, match="필수 열"):
        pool.check_pool_schema(t2.schema)


def test_install_different_file_same_version_needs_replace(tmp_path: Path) -> None:
    traits, personas = make_inputs(tmp_path, n=12)
    a = pool.export_pool(traits, personas, tmp_path / "a", "t-0001")
    (tmp_path / "x").mkdir()
    traits2, _ = make_inputs(tmp_path / "x", n=6)
    b = pool.export_pool(traits2, personas, tmp_path / "b", "t-0001")
    assert a["parquet_sha256"] != b["parquet_sha256"]
    with open_store(":memory:") as repo:
        pool.install(repo, a["_paths"]["manifest"])
        with pytest.raises(Exception, match="replace"):
            pool.install(repo, b["_paths"]["manifest"])
        assert repo.count_profiles() == 12
        pool.install(repo, b["_paths"]["manifest"], replace=True)
        assert repo.count_profiles() == 6


def test_fetch_local_only(exported: dict, tmp_path: Path) -> None:
    with pytest.raises(NotImplementedError):
        pool.fetch("https://example.invalid/bibo_botpool_t-0001.manifest.json", tmp_path / "dl")
    out = pool.fetch(exported["_paths"]["manifest"], tmp_path / "dl")
    assert out.is_file() and (tmp_path / "dl" / exported["parquet_file"]).is_file()
    same = pool.fetch("file://" + exported["_paths"]["manifest"], Path(exported["_paths"]["manifest"]).parent)
    assert same.is_file()


def test_bad_inputs(tmp_path: Path) -> None:
    traits, personas = make_inputs(tmp_path, n=3)
    bad = tmp_path / "bad.jsonl"
    bad.write_text(json.dumps({"persona_uuid": _uuid(0), "axis_id": "T1", "final_level": 7}) + "\n",
                   encoding="utf-8")
    with pytest.raises(pool.PoolError, match="1~5"):
        pool.read_scores(bad)
    bad.write_text(json.dumps({"persona_uuid": _uuid(0), "axis_id": "X9", "final_level": 3}) + "\n",
                   encoding="utf-8")
    with pytest.raises(pool.PoolError, match="모르는 축"):
        pool.read_scores(bad)
    dup = traits.read_text(encoding="utf-8").splitlines()
    bad.write_text("\n".join(dup + dup[:1]) + "\n", encoding="utf-8")
    with pytest.raises(pool.PoolError, match="두 번"):
        pool.read_scores(bad)
    extra = tmp_path / "extra.jsonl"
    extra.write_text(json.dumps({"persona_uuid": _uuid(55), "axis_id": "T1", "final_level": 3}) + "\n",
                     encoding="utf-8")
    with pytest.raises(pool.PoolError, match="없는 uuid"):
        pool.export_pool(extra, personas, tmp_path / "o", "t-x")
    with pytest.raises(pool.PoolError, match="pool_version"):
        pool.pool_file_names("나쁜 이름")
    nf = tmp_path / "nf.json"
    nf.write_text(json.dumps({"format": "other"}), encoding="utf-8")
    with pytest.raises(pool.PoolError, match="형식"):
        pool.read_manifest(nf)


def test_cli_export_install(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    traits, personas = make_inputs(tmp_path, n=5)
    assert pool.main(["export", "--traits", str(traits), "--personas", str(personas), "--out",
                      str(tmp_path / "o"), "--version", "cli-1"]) == 0
    mf = tmp_path / "o" / "bibo_botpool_cli-1.manifest.json"
    db = tmp_path / "db" / "pipo.duckdb"
    assert pool.main(["install", "--manifest", str(mf), "--db", str(db)]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert json.loads(out[-1])["rows"] == 5
    with open_store(db) as repo:
        assert repo.count_profiles("cli-1") == 5
    shutil.rmtree(tmp_path / "db")


def test_more_rejections(tmp_path: Path, exported: dict) -> None:
    traits, personas = make_inputs(tmp_path, n=3)
    empty = tmp_path / "empty.jsonl"
    empty.write_text("\n", encoding="utf-8")
    with pytest.raises(pool.PoolError, match="비어"):
        pool.export_pool(empty, personas, tmp_path / "o", "t-e")
    bad = tmp_path / "bad.jsonl"
    bad.write_text(json.dumps({"persona_uuid": _uuid(0), "axis_id": "INT_x", "final_level": 6}) + "\n",
                   encoding="utf-8")
    with pytest.raises(pool.PoolError, match="INT"):
        pool.read_scores(bad)
    young = tmp_path / "young.parquet"
    pq.write_table(pa.table({"uuid": [_uuid(0)], "age": [15], "sex": ["남자"], "region": ["서울"]}), young)
    with pytest.raises(pool.PoolError, match="19세"):
        pool.build_pool_table({_uuid(0): {"levels": {}, "rules": {}, "ints": {}, "row_idx": None}}, young)
    pq.write_table(pa.table({"uuid": ["X"], "age": [30], "sex": ["남자"], "region": ["서울"]}), young)
    with pytest.raises(pool.PoolError, match="32자"):
        pool.build_pool_table({"X": {"levels": {}, "rules": {}, "ints": {}, "row_idx": None}}, young)
    pq.write_table(pa.table({"uuid": [_uuid(0)] * 2, "age": [30] * 2, "sex": ["남자"] * 2,
                             "region": ["서울"] * 2}), young)
    with pytest.raises(pool.PoolError, match="중복"):
        pool.build_pool_table({}, young)
    pq.write_table(pa.table({"uuid": [_uuid(0)], "age": [30], "sex": ["남자"]}), young)
    with pytest.raises(pool.PoolError, match="region"):
        pool.build_pool_table({}, young)
    mf = Path(exported["_paths"]["manifest"])
    m = json.loads(mf.read_text(encoding="utf-8"))
    for k, v in (("rows", None), ("parquet_file", "missing.parquet")):
        m2 = dict(m, **{k: v})
        p = tmp_path / f"m_{k}.json"
        p.write_text(json.dumps(m2), encoding="utf-8")
        with pytest.raises(pool.PoolError):
            pool.verify_pool(p)


# ---------------------------------------------------------------- import (세그먼트 담당 parquet, 명세서 v0.8 9절)

def make_v08(path: Path, n: int = 8, **override) -> Path:
    """명세서 v0.8 9절 형식 흉내: age int64, occupation·marital_status 있음, INT 1~5, uuid 정렬 안 됨."""
    ids = list(reversed(range(n)))
    cols = {
        "persona_uuid": [_uuid(i) for i in ids],
        "age": pa.array([19 + i * 9 for i in ids], pa.int64()),
        "age_group": ["x"] * n,
        "sex": ["남자" if i % 2 else "여자" for i in ids],
        "province": ["경상남" if i % 2 else "서울" for i in ids],
        "occupation": ["중고차 영업원"] * n,
        "occupation_group": ["서비스·판매직"] * n,
        "income_bracket": ["85만원미만"] * n,
        "family_type": ["1인 가구"] * n,
        "marital_status": ["미혼"] * n,
        "economic_status": ["취업자"] * n,
    }
    for j, ax in enumerate(pool.AXES):
        cols[ax] = pa.array([(i + j) % 5 + 1 for i in ids], pa.int8())
    for ax in pool.AXES:
        cols[f"{ax}_status"] = ["scored"] * n
    cols["INT_food"] = pa.array([i % 5 + 1 for i in ids], pa.int8())
    cols["INT_game"] = pa.array([2] * n, pa.int8())
    cols["INT_status"] = ["scored"] * n
    cols.update(override)
    pq.write_table(pa.table(cols), path)
    return path


def test_import_v08_install(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    src = make_v08(tmp_path / "bibo_botpool_v0.8.parquet")
    db = tmp_path / "db" / "pipo.duckdb"
    assert pool.main(["import", "--parquet", str(src), "--out", str(tmp_path / "o"), "--version", "v0.8-t",
                      "--spec", "spec_v0.8", "--install", "--db", str(db)]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    head = json.loads(out[0])
    assert head["topics"] == ["food", "game"] and head["axes"]["T7"] == "scored" and head["rows"] == 8
    assert json.loads(out[-1])["rows"] == 8
    t = pq.read_table(tmp_path / "o" / "bibo_botpool_v0.8-t.parquet")
    assert t["age"].type == pa.int16()
    assert t["persona_uuid"].to_pylist() == sorted(t["persona_uuid"].to_pylist())
    m = json.loads((tmp_path / "o" / "bibo_botpool_v0.8-t.manifest.json").read_text(encoding="utf-8"))
    assert m["rulebook"]["version"] == "spec_v0.8" and m["imported_from"]["file"] == src.name
    with open_store(db) as repo:
        assert repo.count_profiles("v0.8-t") == 8
        occ = repo.con.execute("SELECT DISTINCT occupation, marital_status FROM persona_profile").fetchall()
        assert occ == [("중고차 영업원", "미혼")]
        lv = dict(repo.con.execute(
            "SELECT persona_uuid, level FROM persona_interest WHERE topic_id = 'food'").fetchall())
        assert lv[_uuid(3)] == 4 and set(lv.values()) == {1, 2, 3, 4, 5}


def test_import_same_bytes(tmp_path: Path) -> None:
    src = make_v08(tmp_path / "in.parquet")
    a = pool.import_pool(src, tmp_path / "a", "v-x", created_at="2026-11-30T00:00:00Z")
    b = pool.import_pool(src, tmp_path / "b", "v-x", created_at="2026-11-30T00:00:00Z")
    assert a["parquet_sha256"] == b["parquet_sha256"]


@pytest.mark.parametrize("override, msg", [
    ({"T3": pa.array([0] + [3] * 7, pa.int8())}, "T3 값이 1~5 밖"),
    ({"T7": pa.array([None] + [3] * 7, pa.int8())}, "T7 빈 값"),
    ({"INT_food": pa.array([6] * 8, pa.int8())}, "INT_food 값이 1~5 밖"),
    ({"T2_status": ["scored"] * 7 + ["done"]}, "T2_status"),
    ({"persona_uuid": [_uuid(1)] * 8}, "중복"),
    ({"persona_uuid": ["A" * 32] + [_uuid(i) for i in range(1, 8)]}, "32자"),
    ({"age": pa.array([18] + [30] * 7, pa.int64())}, "19세"),
    ({"persona": ["서술"] * 8}, "허용하지 않는 열"),
])
def test_import_rejects(tmp_path: Path, override: dict, msg: str) -> None:
    src = make_v08(tmp_path / "in.parquet", **override)
    with pytest.raises(pool.PoolError, match=msg):
        pool.import_pool(src, tmp_path / "o", "v-bad")
