"""리포트 표 함수 (pipo.report.tables) 테스트.

- 손으로 만든 세션·요소 사실로 세기·묶기만 하는지 확인 (확률·등급 계산 없음)
- 파이프라인으로 돌린 실행(메모리 DB)을 읽어 표가 저장된 summary와 맞는지 확인
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pipo import pool
from pipo.contracts import PageSource, RunRequest
from pipo.engine.ledger import END_ORDER
from pipo.pipeline import run_simulation
from pipo.report import tables as T
from pipo.store import open_store

from test_pipeline import FACE_SIGNUP, _make_pool_files, _variant_facts

FACTS = {
    "page_id": "p", "viewport": {"w": 375, "h": 800},
    "elements": [
        {"element_id": "hero", "order_idx": 0, "phase": "landing", "kind": "hero", "bbox": [0, 0, 375, 300]},
        {"element_id": "cta", "order_idx": 1, "phase": "landing", "kind": "cta", "bbox": [0, 1200, 375, 50],
         "destination": "funnel_step_1"},
        {"element_id": "float", "order_idx": 2, "phase": "landing", "kind": "cta", "bbox": [0, 700, 375, 50],
         "sticky": True},
        {"element_id": "f2", "order_idx": 4, "phase": "funnel", "kind": "form", "bbox": None, "step_no": 2},
        {"element_id": "f1", "order_idx": 3, "phase": "funnel", "kind": "auth", "bbox": None, "step_no": 1},
    ],
}


def _s(uid, end, el=None, axis=None, clicked=False, submitted=False, click_el=None, share=None):
    return {"persona_uuid": uid, "end_type": end, "end_element_id": el, "end_axis": axis, "clicked": clicked,
            "submitted": submitted, "click_element_id": click_el, "exit_share": share or {}}


SESS = [
    _s("a", "exit_intent", "hero", "T6", share={"hero": 1.0}),
    _s("b", "exit_patience", "f1", "T4", clicked=True, click_el="cta", share={"f1": 0.7, "hero": 0.3}),
    _s("c", "exit_patience", "f2", "T4", clicked=True, click_el="float", share={"f2": 1.0}),
    _s("d", "convert_submit", "f2", clicked=True, submitted=True, click_el="cta"),
    _s("e", "deferred", "cta", "T5"),
]
ATTRS = {
    "a": {"in_target": True, "sex": "여자", "age": 30, "levels": {"T1": 1, "T4": 5, "T7": 3}, "trait_status": {}},
    "b": {"in_target": True, "sex": "남자", "age": 28, "levels": {"T1": 2, "T4": 5, "T7": 3}, "trait_status": {}},
    "c": {"in_target": False, "sex": "여자", "age": 40, "levels": {"T1": 3, "T4": 1, "T7": 3}, "trait_status": {}},
    "d": {"in_target": True, "sex": "남자", "age": 33, "levels": {"T1": 4, "T4": 2, "T7": 3}, "trait_status": {}},
    "e": {"in_target": False, "sex": "여자", "age": 20, "levels": {"T1": 5, "T4": 3, "T7": 3}, "trait_status": {}},
}


def test_element_rows_order_position_and_counts():
    block = T.group_block(SESS)
    rows = T.element_rows(FACTS, block, SESS)
    assert [r["element_id"] for r in rows] == ["hero", "cta", "float", "f1", "f2"]   # landing 위→아래, funnel 단계 순
    by = {r["element_id"]: r for r in rows}
    assert by["cta"]["y_px"] == 1200 and by["cta"]["screen"] == pytest.approx(2.5)
    assert by["float"]["screen"] is None and T.position_label(by["float"]) == "고정 (모든 화면)"
    assert T.position_label(by["f1"]) == "참여 1단계"
    assert by["hero"]["exit_intent"] == 1 and by["hero"]["exit_axes_text"] == "T6 1"
    assert by["cta"]["deferred"] == 1 and by["cta"]["clicks"] == 2 and by["float"]["clicks"] == 1
    assert sum(r["ended_here"] for r in rows) == 4          # 제출 1명은 '끝난 봇'에 안 셈


def test_funnel_rows_monotone():
    rows = T.funnel_rows(FACTS, SESS)
    assert [(r["element_id"], r["entered"], r["passed"]) for r in rows] == [("f1", 3, 2), ("f2", 2, 1)]
    assert rows[-1]["passed"] == sum(s["submitted"] for s in SESS)
    assert T.funnel_rows({"elements": []}, SESS) == []


def test_metric_and_end_rows():
    block = T.group_block(SESS)
    m = T.metric_tiles(block)
    assert m["n"] == 5 and m["submit_count"] == 1 and m["click_count"] == 3
    ends = T.end_rows(block)
    assert [r["end_type"] for r in ends] == list(END_ORDER)
    assert sum(r["count"] for r in ends) == 5


def test_filters_and_unscored_axis_ignored():
    f = lambda **kw: {s["persona_uuid"] for s in T.filter_sessions(SESS, ATTRS, **kw)}  # noqa: E731
    assert f() == set("abcde")
    assert f(target="in") == {"a", "b", "d"} and f(target="out") == {"c", "e"}
    assert f(sexes=["남자"]) == {"b", "d"}
    assert f(levels={"T4": [5]}) == {"a", "b"}
    assert f(levels={"T4": [5], "T1": [2]}) == {"b"}
    # 미채점 축 조건은 무시 (화면에서도 비활성)
    assert f(levels={"T7": [1]}, unscored_axes=["T7"]) == set("abcde")
    assert f(levels={"T7": [1]}) == set()


def test_small_group_paths():
    assert T.is_small(29) and not T.is_small(30)
    rows = T.exit_paths(SESS, ATTRS)
    assert len(rows) == 5
    b = next(r for r in rows if r["persona_uuid"] == "b")
    assert b["share_text"] == "f1 70% · hero 30%" and b["click_element_id"] == "cta" and b["sex"] == "남자"
    assert rows[0]["end_type"] == "convert_submit"          # END_ORDER 순


def test_compare_runs_pairs_by_persona():
    var_facts = json.loads(json.dumps(FACTS))
    var_facts["elements"][1]["bbox"] = [0, 400, 375, 50]                 # cta 위로
    var_facts["elements"].append({"element_id": "new", "order_idx": 5, "phase": "landing", "kind": "decor",
                                  "bbox": [0, 1500, 375, 10]})
    var = [dict(s) for s in SESS]
    var[1] = _s("b", "convert_submit", "f2", clicked=True, submitted=True, click_el="cta")   # 제출로 바뀜
    var[4] = _s("e", "exit_intent", "new", "T3")
    cmp = T.compare_runs(SESS, var, FACTS, var_facts, ATTRS)
    assert cmp["n_pairs"] == 5 and cmp["submit_gained"] == 1 and cmp["submit_lost"] == 0
    assert cmp["all"]["delta"] == pytest.approx(0.2)
    assert cmp["in_target"]["n"] == 3 and cmp["in_target"]["delta"] == pytest.approx(1 / 3)
    assert cmp["end_changed"] == 2 and cmp["outcome_changed"] == 2
    by = {r["element_id"]: r for r in cmp["elements"]}
    assert by["f1"]["delta"] == -1 and by["cta"]["delta"] == -1 and by["cta"]["moved"]
    assert by["new"]["only_in"] == "변형" and by["new"]["delta"] == 1
    assert [r["element_id"] for r in cmp["elements"]][-1] == "new"


def test_bot_trace_by_element():
    evs = [
        {"persona_uuid": "x", "seq": 1, "phase": "landing", "element_id": "hero", "step": "3_intent",
         "outcome": "benefit", "dM": 0.1, "dP": 0.0, "M_after": 0.6, "P_after": 1.0},
        {"persona_uuid": "y", "seq": 0, "phase": "landing", "element_id": "hero", "step": "1_see",
         "outcome": "seen", "dM": 0.0, "dP": 0.0, "M_after": 0.5, "P_after": 1.0},
        {"persona_uuid": "x", "seq": 0, "phase": "landing", "element_id": "hero", "step": "1_see",
         "outcome": "seen", "dM": 0.0, "dP": 0.0, "M_after": 0.5, "P_after": 1.0},
        {"persona_uuid": "x", "seq": 2, "phase": "landing", "element_id": "cta", "step": "5_decide",
         "outcome": "click", "dM": 0.0, "dP": -0.2, "M_after": 0.6, "P_after": 0.8},
    ]
    tr = T.bot_trace(evs, "x")
    assert [e["seq"] for e in tr] == [0, 1, 2]
    by = T.bot_trace_by_element(tr)
    assert [(r["element_id"], r["M_after"], r["P_after"], r["decision"]) for r in by] == [
        ("hero", 0.6, 1.0, None), ("cta", 0.6, 0.8, "click")]
    assert by[0]["dM"] == pytest.approx(0.1) and by[0]["outcomes"] == "seen → benefit"


def test_run_banner_splits_warnings():
    run = {"has_placeholder": True, "placeholder_keys": ["a", "b"],
           "config": {"unscored_axes": ["T7", "INT"],
                      "warnings": ["원본 하네스: x", "봇 부족(short): 요청 9명", "주제 관심도(INT) 미채점"]}}
    b = T.run_banner(run)
    assert b["placeholder_count"] == 2 and b["unscored_axes"] == ["T7", "INT"]
    assert b["harness"] == ["원본 하네스: x"] and len(b["short"]) == 1 and len(b["other"]) == 1


# ---------------------------------------------------------------- 파이프라인 실행을 DB에서 읽어서

@pytest.fixture()
def stored(tmp_path: Path):
    repo = open_store(":memory:")
    pool.install(repo, _make_pool_files(tmp_path))
    req = RunRequest(pages=(PageSource("folder", str(FACE_SIGNUP), str(FACE_SIGNUP)),),
                     variant_pages=(PageSource("folder", "v", str(_variant_facts(tmp_path))),),
                     age_range=(25, 34), topic="finance", n=40, seed=42, placeholders=True)
    res = run_simulation(req, repo)
    yield repo, res
    repo.close()


def test_tables_match_stored_summary(stored):
    repo, res = stored
    run = repo.get_run(res.run_id)
    facts = repo.get_page(run["page_id"])
    sessions = repo.get_sessions(res.run_id)
    block = T.group_block(sessions)
    assert block == run["summary"]["all"]                       # 다시 세도 저장된 요약과 같음
    rows = T.element_rows(facts, block, sessions)
    assert len(rows) == len(facts["elements"])
    assert sum(r["ended_here"] for r in rows) == sum(
        block["end_counts"][k] for k in ("exit_intent", "exit_patience", "deferred")
    ) - sum(1 for s in sessions if s["end_type"] == "deferred" and s["end_element_id"] is None)
    fr = T.funnel_rows(facts, sessions)
    assert fr[0]["entered"] == sum(s["clicked"] for s in sessions)
    assert fr[-1]["passed"] == sum(s["submitted"] for s in sessions)

    sv = run["config"]["sampling"]
    cands = repo.candidates((run["age_lo"], run["age_hi"]), sigma=sv["age_sigma"], k=sv["candidate_range_sigma"],
                            pool_version=run["pool_version"])
    attrs = T.bot_attrs(repo.get_bots(res.run_id), cands)
    assert len(attrs) == res.n_bots and all(a["sex"] for a in attrs.values())
    ins = T.filter_sessions(sessions, attrs, target="in")
    assert T.group_block(ins) == run["summary"]["in_target"]

    v = repo.get_run(res.variant_run_id)
    cmp = T.compare_runs(sessions, repo.get_sessions(res.variant_run_id), facts, repo.get_page(v["page_id"]), attrs)
    assert cmp["n_pairs"] == res.n_bots and cmp["n_base_only"] == 0
    assert cmp["all"]["submit_base"] == run["summary"]["all"]["submit_rate"]
    assert cmp["all"]["submit_variant"] == v["summary"]["all"]["submit_rate"]

    choices = T.run_choices(repo.list_runs())
    assert len(choices) == 1 and choices[0]["variant_run_id"] == res.variant_run_id

    uid = sessions[0]["persona_uuid"]
    tr = T.bot_trace(repo.get_events(res.run_id), uid)
    assert tr and tr[-1]["step"] == "5_end"
