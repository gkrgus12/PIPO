"""여러 seed 모으기 (pipo.report.multiseed) 테스트.

- seed 고르기: 자동은 서로 다른 k개, 직접 입력은 연속 k개, 범위 밖은 거부
- 모으기: 엔진이 seed마다 낸 숫자를 평균·범위로만 묶음 (확률 계산 없음)
- 파이프라인으로 seed 3개를 돌려 저장된 요약과 모은 값이 맞는지, 원본 vs 같은 페이지 비교면 Δ=0인지
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pipo import pool
from pipo.contracts import PageSource, RunRequest
from pipo.pipeline import run_simulation
from pipo.report import multiseed as M
from pipo.store import open_store

from test_pipeline import FACE_SIGNUP, _make_pool_files, _variant_facts
from test_report import FACTS


def _blk(n, submit, click, elements=None):
    return {"n": n, "submit_rate": submit, "participation_click_rate": click, "click_rate": click,
            "end_counts": {}, "elements": elements or {}}


# ---------------------------------------------------------------- seed 고르기

def test_draw_seeds_distinct_and_in_range():
    seq = iter([5, 5, 7, 9])
    assert M.draw_seeds(3, lambda _: next(seq)) == [5, 7, 9]     # 겹친 5는 다시 뽑음
    got = M.draw_seeds(10)
    assert len(set(got)) == 10 and all(0 <= s <= M.SEED_MAX for s in got)
    with pytest.raises(ValueError):
        M.draw_seeds(0)


def test_consecutive_and_pick():
    assert M.consecutive_seeds(1234, 3) == [1234, 1235, 1236]
    assert M.pick_seeds("manual", 1, 42) == [42]
    it = iter([1, 2])
    assert M.pick_seeds("auto", 2, randbelow=lambda _: next(it)) == [1, 2]
    with pytest.raises(ValueError):
        M.consecutive_seeds(M.SEED_MAX, 2)
    with pytest.raises(ValueError):
        M.pick_seeds("manual", 3, None)
    with pytest.raises(ValueError):
        M.pick_seeds("other", 1)


# ---------------------------------------------------------------- 범위

def test_value_range_and_zero_crossing():
    r = M.value_range([0.284, 0.31, None, 0.332])
    assert r["n"] == 3 and r["min"] == 0.284 and r["max"] == 0.332
    assert r["mean"] == pytest.approx((0.284 + 0.31 + 0.332) / 3)
    assert M.value_range([None])["mean"] is None
    assert M.crosses_zero({"min": -0.01, "max": 0.02})
    assert not M.crosses_zero({"min": 0.0, "max": 0.02})
    assert not M.crosses_zero({"min": None, "max": None})


def test_primary_label_follows_funnel():
    assert M.primary_label(FACTS) == "제출 전환"
    no_funnel = {**FACTS, "elements": [e for e in FACTS["elements"] if e["phase"] != "funnel"]}
    assert M.primary_label(no_funnel).startswith("클릭 전환")


def test_aggregate_and_mean_elements():
    runs = [{"seed": 1, "run_id": "a", "summary": {"all": _blk(100, 0.30, 0.6, {
                 "hero": {"exit_intent": 10, "exit_patience": 0, "deferred": 0, "exit_axes": {"T4": 10}}})}},
            {"seed": 2, "run_id": "b", "summary": {"all": _blk(100, 0.20, 0.5, {
                 "hero": {"exit_intent": 4, "exit_patience": 2, "deferred": 0, "exit_axes": {"T4": 4, "T2": 2}}})}}]
    agg = M.aggregate(runs)
    assert agg["n_seeds"] == 2 and agg["seeds"] == [1, 2] and agg["min_n"] == 100
    assert agg["submit"]["mean"] == pytest.approx(0.25)
    assert (agg["submit"]["min"], agg["submit"]["max"]) == (0.20, 0.30)
    assert agg["per_seed"][0]["submit_count"] == 30
    rows = M.mean_element_rows(FACTS, [r["summary"] for r in runs])
    assert [r["element_id"] for r in rows] == ["hero", "cta", "float", "f1", "f2"]   # 요소 목록 순서 그대로
    hero = rows[0]
    assert hero["ended_here"]["mean"] == 8 and hero["ended_here"]["min"] == 6 and hero["ended_here"]["max"] == 10
    assert hero["per_seed_ended"] == [10, 6]
    assert hero["exit_axes_mean"] == {"T4": 7.0, "T2": 1.0}
    assert hero["position"] == "0px · 화면 1.0"
    assert rows[1]["ended_here"]["mean"] == 0


def test_compare_seeds_delta_and_flip():
    pairs = [{"seed": 1, "base_summary": _blk(50, 0.30, 0.5), "variant_summary": _blk(50, 0.34, 0.5)},
             {"seed": 2, "base_summary": _blk(50, 0.30, 0.5), "variant_summary": _blk(50, 0.28, 0.5)}]
    c = M.compare_seeds(pairs)
    assert [r["delta"] for r in c["per_seed"]] == [pytest.approx(0.04), pytest.approx(-0.02)]
    assert c["flips"] and not c["all_zero"]
    assert c["delta"]["mean"] == pytest.approx(0.01)
    same = M.compare_seeds([{"seed": 1, "base_summary": _blk(50, 0.3, 0.5), "variant_summary": _blk(50, 0.3, 0.5)}])
    assert same["all_zero"] and not same["flips"]


# ---------------------------------------------------------------- 파이프라인 seed 여러 개

@pytest.fixture()
def repo(tmp_path: Path):
    r = open_store(":memory:")
    pool.install(r, _make_pool_files(tmp_path))
    yield r
    r.close()


def _req(seed, variant=None):
    return RunRequest(pages=(PageSource("folder", str(FACE_SIGNUP), str(FACE_SIGNUP)),),
                      variant_pages=(PageSource("folder", str(variant), str(variant)),) if variant else None,
                      age_range=(25, 34), topic="finance", n=40, seed=seed, placeholders=True)


def test_multiseed_from_pipeline(repo, tmp_path):
    seeds = M.consecutive_seeds(100, 3)
    results = [run_simulation(_req(s), repo) for s in seeds]
    runs = []
    for s, res in zip(seeds, results):
        row = repo.get_run(res.run_id)
        assert row["seed"] == s                              # 뽑은 seed가 실행 기록에 남음
        runs.append({"seed": s, "run_id": res.run_id, "summary": row["summary"]})
    agg = M.aggregate(runs)
    rates = [r.summary["all"]["submit_rate"] for r in results]
    assert agg["submit"]["min"] == min(rates) and agg["submit"]["max"] == max(rates)
    facts = repo.get_page(results[0].page_id)
    rows = M.mean_element_rows(facts, [r["summary"] for r in runs])
    assert len(rows) == len(facts["elements"])

    # 원본 vs 원본 자신: seed마다 Δ = 0
    same = [run_simulation(_req(s, FACE_SIGNUP), repo) for s in seeds]
    for s, res in zip(seeds, same):
        assert repo.get_run(res.variant_run_id)["seed"] == s   # 변형도 같은 seed
    c = M.compare_seeds([{"seed": s, "base_summary": r.summary, "variant_summary": r.variant_summary}
                         for s, r in zip(seeds, same)])
    assert c["all_zero"] and c["delta"]["mean"] == 0
    ed = M.element_delta_seeds(facts, facts, [{"seed": s, "base_summary": r.summary,
                                               "variant_summary": r.variant_summary} for s, r in zip(seeds, same)])
    assert all(e["delta"]["max"] == 0 and e["delta"]["min"] == 0 for e in ed)

    # 진짜 변형: seed마다 Δ가 나오고 행 수 = seed 수
    var = [run_simulation(_req(s, _variant_facts(tmp_path)), repo) for s in seeds]
    c2 = M.compare_seeds([{"seed": s, "base_summary": r.summary, "variant_summary": r.variant_summary}
                          for s, r in zip(seeds, var)])
    assert c2["n_seeds"] == 3 and c2["delta"]["n"] == 3
