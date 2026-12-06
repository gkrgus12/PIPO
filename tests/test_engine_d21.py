"""엔진 D21: 기준을 전부 만족한 버튼은 조작 실패의 원인이 아니다 (엔진_패치노트.md 12절).

미리 적은 기대 1~4를 확인만 한다 (맞추려고 숫자를 고치지 않는다).
봇 수는 상식 검사와 같다 (평소 2,000명, PIPO_SANITY_BOTS=10000이면 1만 명).
"""
from __future__ import annotations

import json
from collections import Counter

import pytest
from conftest import PARAMS, ROOT, HashDice
from test_sanity_24slots import BOTS, LEVELS, N_BOTS, RULES, SEED, _el, make_doc

from pipo.engine import END_TYPES, simulate
from pipo.engine.model import interp
from pipo.page import build_page
from pipo.params import load_engine_params

OP_SLOTS = ("cta_size", "cta_contrast", "cta_font_size")
SYN = ROOT / "fixtures" / "synthetic"


def doc_at(lv: int | None) -> dict:
    """기본 합성 페이지에서 조작 판정을 받는 버튼 전부(cta_join, s1_login)의 S01·S02·S03을 lv단계로. None이면 그대로(전부 5)."""
    if lv is None:
        return make_doc()
    d = make_doc((("S01", lv), ("S02", lv), ("S03", lv)))
    cta, login = _el(d, "cta_join"), _el(d, "s1_login")
    login["bbox"] = [login["bbox"][0], login["bbox"][1], cta["bbox"][2], cta["bbox"][3]]
    for k in ("contrast", "font_px", "font_weight"):
        login[k] = cta.get(k)
    return d


def run(doc: dict, params: dict):
    page = build_page(doc, RULES)
    return page, simulate(page, BOTS, params, HashDice(SEED))


def judged(page, res) -> dict[str, int | None]:
    """조작 판정을 받은 요소 -> S01·S02·S03 가운데 있는 등급의 최솟값 (없으면 None)."""
    els = {e.element_id: e for e in page.elements}
    out = {}
    for eid in {e["element_id"] for e in res.events if e["rule_id"] == "E2-OP"}:
        levels = [els[eid].grades[k].level for k in OP_SLOTS if k in els[eid].grades]
        out[eid] = min(levels) if levels else None
    return out


def fails(res) -> int:
    return sum(1 for e in res.events if e["step"] == "2_op" and e["outcome"] == "fail")


def snapshot(res) -> str:
    return json.dumps([res.events, res.sessions], ensure_ascii=False, sort_keys=True)


def test_placeholder_is_zero_at_level_5_and_the_line_between_is_kept(params):
    mult = params["op_difficulty_mult"]
    assert mult == {1: 2.0, 3: 1.0, 5: 0.0}
    assert [interp(mult, lv) for lv in LEVELS] == pytest.approx([2.0, 1.5, 1.0, 0.5, 0.0])
    loaded = load_engine_params(PARAMS, placeholders=True)
    assert "op_difficulty_mult" in loaded.placeholder_keys           # status는 TBD 그대로 (임시값)
    assert (ROOT / "config/engine_params_v1.yaml").read_bytes() == (ROOT / "src/pipo/config/engine_params_v1.yaml").read_bytes()


def test_e1_no_operation_failure_when_every_judged_button_meets_all_three(params):
    """기대 1: 목표 버튼의 S01·S02·S03이 전부 5단계인 페이지에서는 조작 실패 이벤트가 0건."""
    page, res = run(doc_at(None), params)
    low = judged(page, res)
    assert low and set(low.values()) == {5}
    els = {e.element_id: e for e in page.elements}
    assert all(k in els[eid].grades for eid in low for k in OP_SLOTS)          # 일부만 잰 것이 아니라 셋 다 5
    assert fails(res) == 0
    assert not any(e["rule_id"] in ("E2-RETRY", "E2-FAILCOST") for e in res.events)
    assert not any(s["cta_op_failed"] for s in res.sessions)
    for name in ("s1_slots_base", "s2_partial_path"):                          # 합성 fixture 그대로도 같다
        doc = json.loads((SYN / f"{name}.json").read_text(encoding="utf-8"))
        page, res = run(doc, params)
        assert set(judged(page, res).values()) == {5} and fails(res) == 0, name


def test_e2_lower_button_grade_never_fails_less(params):
    """기대 2: 버튼 등급이 낮아질수록 조작 실패가 늘지 줄지 않는다."""
    counts = []
    for lv in LEVELS:
        page, res = run(doc_at(lv), params)
        assert set(judged(page, res).values()) == {lv}, lv
        first = [e for e in res.events if e["rule_id"] == "E2-OP" and e["element_id"] == "cta_join"]
        assert len(first) == N_BOTS                                           # 같은 봇 전부가 같은 버튼에서 판정받음
        counts.append(sum(e["outcome"] == "fail" for e in first))
    assert all(a >= b for a, b in zip(counts, counts[1:])), counts            # 1단계 >= 2 >= 3 >= 4 >= 5
    assert counts[-1] == 0 and counts[-2] > 0 and counts[0] > counts[2] > counts[3], counts


@pytest.mark.parametrize("lv", [1, 2, 3])
def test_e3_pages_whose_buttons_are_level_3_or_lower_are_identical_to_before(params, params_before_d21, lv):
    """기대 3: 버튼 등급이 3단계 이하인 페이지는 구현 전(5단계 배수 0.5)과 봇 단위로 같다."""
    page, now = run(doc_at(lv), params)
    assert set(judged(page, now).values()) == {lv}
    assert snapshot(now) == snapshot(run(doc_at(lv), params_before_d21)[1])


def test_e3_fixture_with_a_low_grade_button_is_identical_to_before(params, params_before_d21):
    doc = json.loads((SYN / "p6_quiz_survey.json").read_text(encoding="utf-8"))      # 목표 버튼의 대비가 1단계
    page, now = run(doc, params)
    assert max(v for v in judged(page, now).values() if v is not None) <= 3
    assert snapshot(now) == snapshot(run(doc, params_before_d21)[1])


def test_e3_pages_with_level_4_or_5_buttons_do_change(params, params_before_d21):
    """바뀌어야 하는 쪽: 4단계는 실패가 줄고(0.75 -> 0.5), 5단계는 없어진다. 구현 전에는 둘 다 실패가 있었다."""
    for lv in (4, 5):
        now, old = run(doc_at(lv), params)[1], run(doc_at(lv), params_before_d21)[1]
        assert 0 < fails(old) and fails(now) < fails(old), lv
    assert fails(run(doc_at(4), params)[1]) > 0


@pytest.mark.parametrize("lv", [None, 1, 2, 3, 4, 5])
def test_e4_endings_sum_to_all_bots(params, lv):
    """기대 4: 결말의 합은 봇 수."""
    _, res = run(doc_at(lv), params)
    ends = Counter(s["end_type"] for s in res.sessions)
    assert sum(ends.values()) == N_BOTS == len({s["persona_uuid"] for s in res.sessions})
    assert set(ends) <= set(END_TYPES)
