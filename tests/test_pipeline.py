"""파이프라인 통합 테스트: run_simulation(RunRequest) 한 줄 (하네스 어댑터 -> 등급 -> DB 봇 -> 엔진 -> 저장).

- DB: 메모리(":memory:") + 작은 합성 봇 집단 (pipo.pool export/install 경로 그대로)
- 페이지: fixtures/face_signup_elements.json (스키마 v1 정답지)를 fixture 어댑터(facts_override)로
- 엔진 숫자는 placeholder로 돌림 (TBD 거부는 따로 확인)
"""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pipo import harness_adapter, pool
from pipo.cli import main
from pipo.contracts import PageSource, RunRequest, RunResult
from pipo.engine import simulate
from pipo.harness_adapter import FactsValidationError, HarnessUnavailableError
from pipo.page import build_page, load_rulebook
from pipo.params import ParamsTBDError, load_engine_params, load_sampling
from pipo.personas import to_bot
from pipo.pipeline import (INT_UNSCORED_WARNING, PageBlockedError, PipelineError, grade_rows, run_simulation,
                           stored_page_id)
from pipo.rng import RngDice
from pipo.sample import sample_bots
from pipo.store import open_store

ROOT = Path(__file__).resolve().parents[1]
FACE_SIGNUP = ROOT / "fixtures" / "face_signup_elements.json"
FACE_SIGNUP_PID = stored_page_id(json.loads(FACE_SIGNUP.read_text(encoding="utf-8")))  # face_signup_v0@<내용 해시 12자리>
AXES6 = ("T1", "T2", "T3", "T4", "T5", "T6")
POOL_VERSION = "t-pipe-1"
N_PERSONAS = 80


# ---------------------------------------------------------------- 준비

def _make_pool_files(tmp: Path, n: int = N_PERSONAS) -> Path:
    """합성 채점 jsonl + 페르소나 parquet -> pipo.pool.export_pool -> manifest 경로."""
    lines = []
    for i in range(n):
        for j, ax in enumerate(AXES6):
            lines.append(json.dumps({"persona_uuid": f"{i:032x}", "axis_id": ax, "final_level": (i * (j + 2)) % 5 + 1,
                                     "rulebook_version": "v2", "matched_rules": [f"{ax}-PRI-0{i % 3}"]}))
    traits = tmp / "traits.jsonl"
    traits.write_text("\n".join(lines) + "\n", encoding="utf-8")
    personas = tmp / "personas.parquet"
    pq.write_table(pa.table({
        "uuid": [f"{i:032x}" for i in range(n)],
        "age": [20 + i % 30 for i in range(n)],          # 20~49세 -> 25-34 안팎이 섞임
        "sex": ["남자" if i % 2 else "여자" for i in range(n)],
        "region": ["서울" if i % 3 else "경기" for i in range(n)],
        "row_idx": list(range(n)),
    }), personas)
    m = pool.export_pool(traits, personas, tmp / "pool", POOL_VERSION, created_at="2026-11-29T00:00:00Z")
    return Path(m["_paths"]["manifest"])


@pytest.fixture()
def manifest(tmp_path: Path) -> Path:
    return _make_pool_files(tmp_path)


@pytest.fixture()
def repo(manifest: Path):
    r = open_store(":memory:")
    pool.install(r, manifest)
    yield r
    r.close()


def _req(**kw) -> RunRequest:
    base = dict(pages=(PageSource("folder", "testpage_face_signup", str(FACE_SIGNUP)),), age_range=(25, 34),
                topic="finance", n=30, seed=42, placeholders=True)
    base.update(kw)
    return RunRequest(**base)


def _variant_facts(tmp: Path) -> Path:
    """원본과 다른 page_id + 혜택 금액을 바꾼 변형."""
    doc = json.loads(FACE_SIGNUP.read_text(encoding="utf-8"))
    doc["page_id"] = "face_signup_variant_a"
    for el in doc["elements"]:
        if el.get("phase") == "funnel" and el.get("fields"):
            el["fields"] = el["fields"][:1]          # 입력 항목을 줄인 변형
    p = tmp / "variant.json"
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return p


def _engine_direct(repo, req: RunRequest):
    """파이프라인을 거치지 않고 같은 재료로 엔진을 직접 돌린 결과 (기대값)."""
    params = load_engine_params(ROOT / "config" / "engine_params_v1.yaml", placeholders=True).values
    sv = load_sampling(ROOT / "config" / "sampling_v1.yaml").values
    page = build_page(json.loads(FACE_SIGNUP.read_text(encoding="utf-8")),
                      load_rulebook(ROOT / "config" / "slot_rulebook_v1.csv"))
    cands = repo.candidates(req.age_range, sigma=sv["age_sigma"], k=sv["candidate_range_sigma"], topic=req.topic)
    chosen, _ = sample_bots(cands, req.age_range, req.n, req.seed, sv)
    return chosen, simulate(page, [to_bot(b) for b in chosen], params, RngDice(req.seed))


def _no_writes(repo) -> None:
    assert repo.list_runs() == []
    assert repo.get_page(FACE_SIGNUP_PID) is None


# ---------------------------------------------------------------- 정상 경로

def test_run_saves_page_grades_run_and_events(repo):
    res = run_simulation(_req(), repo)
    assert isinstance(res, RunResult)
    assert res.pool_version == POOL_VERSION and res.page_id == FACE_SIGNUP_PID
    assert res.page_id.startswith("face_signup_v0@") and len(res.page_id) == len("face_signup_v0@") + 12
    assert res.n_bots == 30 and 0 < res.n_in_target <= 30
    assert res.has_placeholder and res.placeholder_keys
    run = repo.get_run(res.run_id)
    assert run["summary"] == res.summary and run["n_bots"] == 30 and run["topic"] == "finance"
    assert run["has_placeholder"] is True and run["config"]["role"] == "single"
    assert run["page_id"] == FACE_SIGNUP_PID and run["config"]["facts_page_id"] == "face_signup_v0"
    assert repo.get_page(FACE_SIGNUP_PID) == {**json.loads(FACE_SIGNUP.read_text(encoding="utf-8")), "page_id": FACE_SIGNUP_PID}
    grades = repo.get_grades(FACE_SIGNUP_PID, rulebook_version=run["rulebook_version"])
    assert grades and all(g["rule_id"] for g in grades)        # 등급마다 rule_id가 남음
    assert len(repo.get_bots(res.run_id)) == 30
    assert len(repo.get_sessions(res.run_id)) == 30


def test_db_events_equal_engine_events(repo):
    req = _req()
    res = run_simulation(req, repo)
    chosen, direct = _engine_direct(repo, req)
    saved = repo.get_events(res.run_id)
    assert len(saved) == len(direct.events) > 0
    keys = ("persona_uuid", "seq", "element_id", "outcome", "rule_id", "unknown", "participation")
    assert [tuple(e[k] for k in keys) for e in saved] == [tuple(e[k] for k in keys) for e in direct.events]
    # participation: landing CTA 판정 이벤트(5_decide, CTA 요소)만 True/False, 그 밖은 None
    part = [e for e in saved if e["participation"] is not None]
    assert part and all(e["step"] == "5_decide" and isinstance(e["participation"], bool) for e in part)
    assert all(e["participation"] is None for e in saved if e["step"] != "5_decide")
    assert [b["persona_uuid"] for b in repo.get_bots(res.run_id)] == [b["persona_uuid"] for b in chosen]


def test_same_request_twice_same_summary_and_events(repo):
    a = run_simulation(_req(), repo)
    b = run_simulation(_req(), repo)
    assert a.run_id != b.run_id
    assert json.dumps(a.summary, sort_keys=True) == json.dumps(b.summary, sort_keys=True)
    assert repo.get_events(a.run_id) == repo.get_events(b.run_id)
    assert repo.get_sessions(a.run_id) == repo.get_sessions(b.run_id)


def test_grades_come_from_page_rulebook(repo):
    rules = load_rulebook(ROOT / "config" / "slot_rulebook_v1.csv")
    page = build_page(json.loads(FACE_SIGNUP.read_text(encoding="utf-8")), rules)
    res = run_simulation(_req(), repo)
    rb = repo.get_run(res.run_id)["rulebook_version"]
    got = {(g["element_id"], g["grade_id"], g["level"], g["rule_id"]) for g in repo.get_grades(res.page_id,
                                                                                            rulebook_version=rb)}
    assert got == {(g["element_id"], g["grade_id"], g["level"], g["rule_id"]) for g in grade_rows(page)}


def test_run_records_slot_rulebook_depth_unit_and_unconfirmed_slots(repo):
    """실행 결과에 쓴 규칙표 이름, 깊이 단위, 미확인 슬롯이 남는다 (엔진_패치노트.md S-8)."""
    res = run_simulation(_req(), repo)
    run = repo.get_run(res.run_id)
    info = run["config"]["engine_info"]
    assert run["engine_version"] == "v1.3" and run["rulebook_version"].startswith("slot_rulebook_v1@")
    assert info["rulebook"] == run["rulebook_version"] and info["depth_unit"] == "screens"
    assert info["page_status"] == "ok" and info["unconfirmed_slots"]
    assert any(w.startswith("원본 미확인 슬롯") and "S09" in w for w in res.warnings)
    sessions = repo.get_sessions(res.run_id)
    assert all(s["unconfirmed_slots"] == info["unconfirmed_slots"] and s["depth_unit"] == "screens" for s in sessions)
    grade_ids = {g["grade_id"] for g in repo.get_grades(res.page_id, rulebook_version=run["rulebook_version"])}
    assert grade_ids and not grade_ids & {"cta_ident", "benefit", "unfamiliar", "urgency", "readability", "defects"}
    assert {g["element_id"] for g in repo.get_grades(res.page_id) if g["grade_id"] == "funnel_steps"} == {"@page"}


SYN = ROOT / "fixtures" / "synthetic"


def test_blocked_page_is_not_run_and_writes_nothing(repo):
    """진행 불가 페이지(행사 종료): 돌리지 않고 상태만. 이탈로 세지 않고 DB에 아무것도 남기지 않음 (D10)."""
    req = _req(pages=(PageSource("folder", "blocked", str(SYN / "s3_blocked.json")),), topic="shopping")
    with pytest.raises(PageBlockedError) as ei:
        run_simulation(req, repo)
    assert ei.value.status == "blocked" and ei.value.page_id == "syn_s3_blocked" and "행사 종료" in ei.value.reason
    assert repo.list_runs() == []
    # 변형만 blocked여도 원본까지 돌리지 않음
    with pytest.raises(PageBlockedError, match="변형"):
        run_simulation(_req(variant_pages=req.pages), repo)
    _no_writes(repo)


def test_capture_failed_page_is_refused(repo, tmp_path):
    doc = json.loads((SYN / "s1_slots_base.json").read_text(encoding="utf-8"))
    doc["capture_status"] = "failed"
    p = tmp_path / "failed.json"
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(PipelineError, match="capture_failed") as ei:
        run_simulation(_req(pages=(PageSource("folder", "x", str(p)),)), repo)
    assert not isinstance(ei.value, PageBlockedError)
    assert repo.list_runs() == []


def test_partial_path_page_runs_with_seventh_ending(repo):
    """경로가 중간까지만 수집된 페이지: 수집 구간 통과(pass_partial)로 세고 전환율에 넣지 않음 (D11)."""
    res = run_simulation(_req(pages=(PageSource("folder", "partial", str(SYN / "s2_partial_path.json")),)), repo)
    a = res.summary["all"]
    assert a["end_counts"]["pass_partial"] > 0 and a["end_counts"]["convert_submit"] == 0
    assert a["submit_rate"] == 0.0 and sum(a["end_counts"].values()) == a["n"] == res.n_bots
    assert any("중간까지만 수집" in w for w in res.warnings)
    bots = repo.get_bots(res.run_id)
    assert {b["end_type"] for b in bots} <= {"pass_partial", "exit_intent", "exit_patience", "unseen", "deferred"}


def test_variant_same_bots_same_seed_one_experiment(repo, tmp_path):
    vf = _variant_facts(tmp_path)
    res = run_simulation(_req(variant_pages=(PageSource("folder", "variant", str(vf)),)), repo)
    assert res.experiment_id and res.variant_run_id and res.variant_page_id.startswith("face_signup_variant_a@")
    assert res.variant_summary is not None
    a, b = repo.get_run(res.run_id), repo.get_run(res.variant_run_id)
    assert a["experiment_id"] == b["experiment_id"] == res.experiment_id
    assert a["seed"] == b["seed"] == 42
    assert (a["page_id"], b["page_id"]) == (FACE_SIGNUP_PID, res.variant_page_id)
    assert (a["config"]["facts_page_id"], b["config"]["facts_page_id"]) == ("face_signup_v0", "face_signup_variant_a")
    assert (a["config"]["role"], b["config"]["role"]) == ("original", "variant")
    ua = [x["persona_uuid"] for x in repo.get_bots(res.run_id)]
    ub = [x["persona_uuid"] for x in repo.get_bots(res.variant_run_id)]
    assert ua == ub and len(ua) == 30
    assert sorted(repo.get_experiment(res.experiment_id)["run_ids"]) == sorted([res.run_id, res.variant_run_id])
    # 원본 쪽 결과는 변형이 없을 때와 같다 (변형이 원본 계산을 건드리지 않음)
    single = run_simulation(_req(), repo)
    assert single.summary == res.summary


def test_variant_identical_page_warns(repo):
    src = (PageSource("folder", "same", str(FACE_SIGNUP)),)
    res = run_simulation(_req(variant_pages=src), repo)
    assert res.variant_summary == res.summary
    assert any("같은 페이지" in w for w in res.warnings)


def test_variant_same_page_id_different_content_gets_own_id(repo, tmp_path):
    """원래 page_id가 같아도 내용이 다르면 DB page_id(내용 해시)가 달라 둘 다 저장된다."""
    doc = json.loads(FACE_SIGNUP.read_text(encoding="utf-8"))
    doc["page_height_px"] = doc["page_height_px"] + 100
    p = tmp_path / "v.json"
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    res = run_simulation(_req(variant_pages=(PageSource("folder", "v", str(p)),)), repo)
    assert res.page_id == FACE_SIGNUP_PID and res.variant_page_id == stored_page_id(doc) != FACE_SIGNUP_PID
    assert res.variant_page_id.startswith("face_signup_v0@")
    assert repo.get_page(res.variant_page_id)["page_height_px"] == doc["page_height_px"]
    assert repo.get_page(FACE_SIGNUP_PID)["page_height_px"] == doc["page_height_px"] - 100
    assert not any("같은 페이지" in w for w in res.warnings)


def test_warnings_and_unscored(repo):
    res = run_simulation(_req(), repo)
    assert INT_UNSCORED_WARNING in res.warnings
    assert "T7" in res.unscored_axes and "INT" in res.unscored_axes
    assert any(w.startswith("원본 하네스:") for w in res.warnings)    # 요소 사실의 warnings를 넘김


def test_short_pool_warns(repo):
    res = run_simulation(_req(n=500), repo)
    assert res.n_bots < 500
    assert any("봇 부족(short)" in w for w in res.warnings)


# ---------------------------------------------------------------- 거부 (DB에 아무것도 남지 않음)

def test_schema_violation_rejected_before_run(repo, tmp_path):
    doc = json.loads(FACE_SIGNUP.read_text(encoding="utf-8"))
    doc["elements"][2]["score"] = 4                  # 하네스는 점수를 내지 않음
    doc["elements"][5]["kind"] = "banner"           # 목록에 없는 kind
    p = tmp_path / "bad.json"
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(FactsValidationError) as ei:
        run_simulation(_req(pages=(PageSource("folder", "x", str(p)),)), repo)
    paths = [e[0] for e in ei.value.errors]
    assert "$.elements[2]" in paths and "$.elements[5].kind" in paths
    assert "$.elements[5].kind" in str(ei.value)
    _no_writes(repo)


def test_variant_schema_violation_rejected_before_any_write(repo, tmp_path):
    doc = json.loads(FACE_SIGNUP.read_text(encoding="utf-8"))
    doc["page_id"] = "v2"
    del doc["page_height_px"]
    p = tmp_path / "bad_v.json"
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(FactsValidationError, match="page_height_px"):
        run_simulation(_req(variant_pages=(PageSource("folder", "v", str(p)),)), repo)
    _no_writes(repo)


def test_broken_json_rejected(repo, tmp_path):
    p = tmp_path / "broken.json"
    p.write_text("{not json", encoding="utf-8")
    with pytest.raises(FactsValidationError, match="JSON"):
        run_simulation(_req(pages=(PageSource("folder", "x", str(p)),)), repo)


def test_harness_missing_message(repo, monkeypatch):
    monkeypatch.setitem(sys.modules, "pipo.harness", None)       # 모듈 없음과 같게
    with pytest.raises(HarnessUnavailableError, match="facts_override"):
        run_simulation(_req(pages=(PageSource("folder", "testpage_face_signup"),)), repo)
    _no_writes(repo)


def test_tbd_params_refused_without_placeholders(repo):
    with pytest.raises(ParamsTBDError):
        run_simulation(_req(placeholders=False), repo)
    _no_writes(repo)


def test_topic_blank_refused():
    for t in ("", "   "):
        with pytest.raises(ValueError, match="주제"):
            _req(topic=t)


def test_no_pool_installed():
    with open_store(":memory:") as empty:
        with pytest.raises(PipelineError, match="pool install"):
            run_simulation(_req(), empty)
        assert empty.list_runs() == []


def test_no_candidates(repo):
    with pytest.raises(PipelineError, match="0명"):
        run_simulation(_req(age_range=(80, 90)), repo)


def test_unknown_config_key(repo):
    with pytest.raises(ValueError, match="config"):
        run_simulation(_req(config={"rulbook": "x.csv"}), repo)


def test_multiple_overrides_rejected():
    srcs = (PageSource("folder", "a", "a.json"), PageSource("folder", "b", "b.json"))
    with pytest.raises(ValueError, match="하나만"):
        harness_adapter.extract(srcs, (375, 812))


# ---------------------------------------------------------------- 어댑터 교체: 파이프라인 코드는 그대로

def test_fake_harness_module_gives_same_result(repo, monkeypatch):
    seen = {}

    def extract_page(sources, viewport):
        seen["sources"], seen["viewport"] = sources, viewport
        return json.loads(FACE_SIGNUP.read_text(encoding="utf-8"))

    monkeypatch.setitem(sys.modules, "pipo.harness", types.SimpleNamespace(extract_page=extract_page))
    srcs = (PageSource("folder", "testpage_face_signup"), PageSource("url", "http://127.0.0.1:8000/step1"))
    via_harness = run_simulation(_req(pages=srcs), repo)
    via_fixture = run_simulation(_req(), repo)
    assert seen["sources"] == srcs and seen["viewport"] == (1440, 900)
    assert via_harness.summary == via_fixture.summary
    assert repo.get_events(via_harness.run_id) == repo.get_events(via_fixture.run_id)


def test_fake_harness_invalid_output_rejected(repo, monkeypatch):
    monkeypatch.setitem(sys.modules, "pipo.harness",
                        types.SimpleNamespace(extract_page=lambda s, v: {"schema_version": "v1", "page_id": "p"}))
    with pytest.raises(FactsValidationError, match="pipo.harness.extract_page"):
        run_simulation(_req(pages=(PageSource("folder", "testpage_face_signup"),)), repo)
    _no_writes(repo)


# ---------------------------------------------------------------- CLI

def test_cli_db_init_pool_install_simulate(tmp_path, manifest, capsys):
    db = (tmp_path / "db" / "pipo.duckdb").as_posix()
    assert main(["db", "init", "--db", db]) == 0
    assert "봇 집단 없음" in capsys.readouterr().out
    assert main(["pool", "install", "--manifest", str(manifest), "--db", db]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["rows"] == N_PERSONAS
    argv = ["simulate", "--facts", str(FACE_SIGNUP), "--age", "25-34", "--topic", "finance", "--n", "30",
            "--seed", "42", "--placeholders", "--db", db, "--json"]
    assert main(argv) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["n_bots"] == 30 and out["pool_version"] == POOL_VERSION and out["n_events"] > 0
    with open_store(db) as r:
        assert len(r.get_events(out["run_id"])) == out["n_events"]
    assert main(argv[:-1]) == 0
    text = capsys.readouterr().out
    assert "run_id" in text and "이벤트" in text and "끝 종류" in text
    lines = text.splitlines()   # 결정 D4: 첫 줄 = 제출 전환, 둘째 줄 = 참여 CTA 클릭(보조)
    assert "제출 전환(기본 지표)" in lines[0] and lines[1].startswith("보조: 참여 CTA 클릭")


def test_cli_simulate_variant(tmp_path, manifest, capsys):
    db = (tmp_path / "pipo.duckdb").as_posix()
    assert main(["pool", "install", "--manifest", str(manifest), "--db", db]) == 0
    capsys.readouterr()
    vf = _variant_facts(tmp_path)
    assert main(["simulate", "--facts", str(FACE_SIGNUP), "--variant-facts", str(vf), "--age", "25-34",
                 "--topic", "finance", "--n", "20", "--placeholders", "--db", db, "--json"]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["variant_run_id"] and out["experiment_id"] and out["variant_page_id"].startswith("face_signup_variant_a@")


def test_cli_simulate_refusals(tmp_path, manifest, capsys):
    db = (tmp_path / "pipo.duckdb").as_posix()
    base = ["simulate", "--facts", str(FACE_SIGNUP), "--age", "25-34", "--n", "10", "--db", db]
    assert main(base + ["--topic", "  ", "--placeholders"]) == 2          # 주제 공백
    assert "주제" in capsys.readouterr().err
    assert main(base + ["--topic", "finance"]) == 1                       # TBD, --placeholders 없음
    assert "TBD" in capsys.readouterr().err
    assert main(base + ["--topic", "finance", "--placeholders"]) == 1     # 봇 집단 없음
    assert "pool install" in capsys.readouterr().err
    assert main(["simulate", "--age", "25-34", "--topic", "finance", "--db", db]) == 2   # 페이지 없음
