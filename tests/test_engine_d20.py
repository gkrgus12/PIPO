"""엔진 D20: S16을 깎는 자리(가장 민감한 칸이 있는 요소)와 제출 직전의 판단 (docs/design/엔진_패치노트.md 11절).

미리 적은 기대 1~6 (11-5)을 그대로 테스트로 옮긴 것이다. 실패하면 기대나 허용 오차를 고쳐 통과시키지 않는다 (D9).

합성 페이지 fixtures/synthetic/s4_privacy_late.json: 뒤 단계마다 넘어가는 버튼(cta)이 있고, 가장 민감한 칸(주민등록번호)이
첫 입력 칸이 아니라 3단계에 있다. D19와 D20이 함께 걸린다.

기준 파일 tests/fixtures/d20_before.json 은 **D20 구현 전 엔진**(dev 923b5b7 = D19까지 들어간 엔진 v1.1)으로 만든 봇별
결과다. 이 파일의 snapshot()·s16_drops()와 같은 함수로 만들었다. 다시 만들지 않는다.
  - nodrop, mini, p5: 참여 절차 안에서 의향이 떨어지지 않는 실행. 기대 1의 기준
  - same_anchor: 가장 민감한 칸이 곧 첫 입력 칸이고 그 뒤에 버튼이 있는 페이지(test_engine_d19.d19_doc(s16=5)). 기대 2의 기준
  - s4, s4_s16: s4 그대로의 봇별 결과와 봇별 S16 감소량. 기대 3·4의 기준
"""

from __future__ import annotations

import copy
import dataclasses
import json
from collections import Counter, defaultdict

import pytest
from conftest import ROOT, RULEBOOK, HashDice, sanity_bots
from test_engine_d19 import _one_bot, d19_doc, snapshot

from pipo import slots
from pipo.engine import END_TYPES, simulate
from pipo.engine.model import continue_prob
from pipo.engine.walk import make_plan
from pipo.page import build_page, load_rulebook
from pipo.rng import DECISION_CODE, FixedDice

RULES = load_rulebook(RULEBOOK)
SYN = ROOT / "fixtures" / "synthetic"
BEFORE = ROOT / "tests" / "fixtures" / "d20_before.json"
S4 = json.loads((SYN / "s4_privacy_late.json").read_text(encoding="utf-8"))
N, SEED, TOL = 600, 42, 0.005
BOTS = sanity_bots(N)
AT_BUTTON, AT_END = "E5-REJUDGE-M", "E5-REJUDGE-END"
CATEGORY = {1: "none", 2: "low", 3: "basic", 4: "contact", 5: "high"}


def _el(doc: dict, eid: str) -> dict:
    return next(e for e in doc["elements"] if e["element_id"] == eid)


def s4_doc(s16: int = 5, submit_button: bool = True, in_place: bool = False) -> dict:
    """s4에서 사실 값만 바꿈: 3단계 칸의 개인정보 종류, 마지막 버튼 유무, 첫 장 CTA의 목적지."""
    d = copy.deepcopy(S4)
    _el(d, "s3_identity")["fields"][0]["data_category"] = CATEGORY[s16]
    if not submit_button:
        d["elements"] = [e for e in d["elements"] if e["element_id"] != "s3_submit"]
    if in_place:
        _el(d, "cta_join")["destination"] = "in_place"
    return d


def run_doc(doc: dict, params: dict, bots=BOTS, dice=None):
    page = build_page(doc, RULES)
    return page, simulate(page, bots, params, dice or HashDice(SEED))


def s16_drops(res) -> dict:
    """봇별 S16 감소: [요소, dM (소수 12자리)]. S16이 적용되지 않은 봇은 없음."""
    return {e["persona_uuid"]: [e["element_id"], round(e["dM"], 12)] for e in res.events if e["rule_id"] == "E3-S16"}


def before() -> dict:
    return json.loads(BEFORE.read_text(encoding="utf-8"))


def level(page) -> int | None:
    g = page.grades.get("privacy_burden")
    return g.level if g is not None else None


def rejudges(res, rule: str | None = None) -> list[dict]:
    return [e for e in res.events if e["rule_id"] in ((rule,) if rule else (AT_BUTTON, AT_END))]


def intent_exits(res) -> Counter:
    """의향 이탈을 (규칙, 종료 요소)로 나눠 셈."""
    last = {}
    for e in res.events:
        if e["step"] == "5_decide" and e["outcome"] == "exit_intent":
            last[e["persona_uuid"]] = e["rule_id"]
    return Counter((last.get(s["persona_uuid"]), s["end_element_id"]) for s in res.sessions
                   if s["end_type"] == "exit_intent")


# ---------------------------------------------------------------- (가) 기준 요소: 등급 계산과 같은 칸

def test_deciding_elements_come_from_the_same_scan_as_the_grade():
    assert slots.privacy_deciding_elements(S4) == ("s3_identity",)
    assert slots.page_slot_facts(S4)["privacy_level"] == 5
    # 가장 민감한 종류가 여러 요소에 있으면 전부 (문서 순서). 엔진은 걷는 순서로 첫 요소를 고름
    two = s4_doc()
    _el(two, "s2_form")["fields"][0]["data_category"] = "high"
    assert slots.privacy_deciding_elements(two) == ("s2_form", "s3_identity")
    page = build_page(two, RULES)
    assert make_plan(page, {"cta_unknown_destination_as": "participation"}).anchor["S16"] == "s2_form"
    # 필수가 아닌 칸·필수인지 모르는 칸은 등급을 정하지 않으므로 기준 요소도 아니다
    opt = s4_doc(s16=3)
    _el(opt, "s2_form")["fields"][0].update(required=False, data_category="high")
    assert slots.page_slot_facts(opt)["privacy_level"] == 3 and slots.privacy_deciding_elements(opt) == ("s3_identity",)
    # 등급이 1단계이거나 없으면(못 잼) 기준 요소도 없다
    assert slots.privacy_deciding_elements(s4_doc(s16=1)) == ()
    unk = s4_doc(s16=3)
    _el(unk, "s2_form")["fields"][0]["data_category"] = None
    assert "privacy_level" not in slots.page_slot_facts(unk) and slots.privacy_deciding_elements(unk) == ()


def test_anchor_falls_back_to_first_field_element_when_no_deciding_element_in_funnel(params):
    page = build_page(s4_doc(), RULES)
    assert page.privacy_elements == ("s3_identity",)
    assert make_plan(page, params).anchor["S16"] == "s3_identity"
    # 칸 정보 없이 등급만 있는 Page (직접 만든 Page, 옛 기록): 지금 규칙 = 입력 칸이 있는 첫 요소
    bare = dataclasses.replace(page, privacy_elements=())
    assert make_plan(bare, params).anchor["S16"] == "s1_login"
    # 등급을 정한 칸이 첫 장에만 있음: 참여 절차 안의 기준 요소가 아니므로 지금 규칙
    landing_only = dataclasses.replace(page, privacy_elements=("cta_join",))
    assert make_plan(landing_only, params).anchor["S16"] == "s1_login"


# ---------------------------------------------------------------- 기대 1: 의향이 떨어지지 않으면 봇 단위로 같다

def test_e1_runs_without_intent_drop_in_funnel_are_identical_to_before(params_before_d21, mini_doc):
    params = params_before_d21      # 기준 파일은 D21 전의 조작 실패 배수로 저장한 것 (엔진_패치노트.md 12절)
    ref = before()
    page, res = run_doc(s4_doc(s16=1), params)
    assert level(page) == 1 and snapshot(res) == ref["nodrop"] and not rejudges(res)
    _, res = run_doc(s4_doc(s16=1, submit_button=False), params)
    assert not rejudges(res)                                                   # 끝에서도 판단 없음
    assert snapshot(run_doc(mini_doc, params)[1]) == ref["mini"]
    p5 = json.loads((SYN / "p5_timesale.json").read_text(encoding="utf-8"))
    assert snapshot(run_doc(p5, params)[1]) == ref["p5"]
    dice = FixedDice({}, default=0.5)
    simulate(build_page(s4_doc(s16=1), RULES), BOTS[:50], params, dice)
    assert not any(c in (DECISION_CODE["REJUDGE"], DECISION_CODE["REJUDGE_END"]) for (_, _, c, _) in dice.drawn)


# ---------------------------------------------------------------- 기대 2: 가장 민감한 칸 = 첫 입력 칸이면 같다

def test_e2_page_whose_most_sensitive_field_is_the_first_field_is_identical_to_before(params_before_d21):
    params = params_before_d21      # 기준 파일은 D21 전의 조작 실패 배수로 저장한 것 (엔진_패치노트.md 12절)
    doc = d19_doc(s16=5)
    page, res = run_doc(doc, params)
    plan = make_plan(page, params)
    first_field = next(e.element_id for e in page.funnel() if e.fields)
    assert plan.anchor["S16"] == first_field == "s1_login" and page.privacy_elements == ("s1_login",)
    assert not rejudges(res, AT_END)                                           # (나)는 걸리지 않음
    assert snapshot(res) == before()["same_anchor"]


# ---------------------------------------------------------------- 기대 3: 깎이는 양은 같고 요소만 달라진다

def test_e3_s16_drop_per_bot_is_the_same_amount_at_a_different_element(params_before_d21):
    params = params_before_d21      # 기준 파일은 D21 전의 조작 실패 배수로 저장한 것 (엔진_패치노트.md 12절)
    ref = before()["s4_s16"]
    _, res = run_doc(s4_doc(), params)
    now = s16_drops(res)
    assert now and set(now) <= set(ref)                    # 뒤로 옮겨졌으므로 거기까지 간 봇만 깎임
    assert {v[0] for v in ref.values()} == {"s1_login"} and {v[0] for v in now.values()} == {"s3_identity"}
    for uid, (_, dm) in now.items():
        assert dm == ref[uid][1] and dm < 0, uid
    per_bot = Counter(e["persona_uuid"] for e in res.events if e["rule_id"] == "E3-S16")
    assert set(per_bot.values()) == {1}                    # 슬롯마다 봇 한 명에게 한 번


# ---------------------------------------------------------------- 기대 4: 의향 이탈의 위치가 옮겨진다

def test_e4_intent_exits_move_from_the_first_field_step_to_the_sensitive_field_step(params):
    """카드 신청 A(2장 -> 3장)와 같은 구조를 합성 페이지에서 확인: 1단계 버튼 -> 3단계 버튼."""
    ref = before()["s4"]
    was = Counter(v[1] for v in ref.values() if v[0] == "exit_intent")
    assert set(was) == {"s1_next"} and was["s1_next"] > 0                     # 구현 전: 보지 않은 칸 때문에 1단계에서
    _, res = run_doc(s4_doc(), params)
    now = intent_exits(res)
    assert set(now) == {(AT_BUTTON, "s3_submit")} and now[(AT_BUTTON, "s3_submit")] > 0
    assert not [e for e in rejudges(res) if e["element_id"] in ("s1_next", "s2_next")]


def test_e4_without_a_button_after_the_field_the_judgment_happens_before_submit(params):
    page, res = run_doc(s4_doc(submit_button=False), params)
    last = page.funnel()[-1].element_id
    assert last == "s3_done" and not rejudges(res, AT_BUTTON)
    now = intent_exits(res)
    assert set(now) == {(AT_END, last)} and now[(AT_END, last)] > 0
    ends = {e["persona_uuid"]: e for e in rejudges(res, AT_END)}
    for s in res.sessions:
        e = ends.get(s["persona_uuid"])
        if e is None:
            continue
        assert e["step"] == "5_decide" and e["element_id"] == last and 0.0 < e["p"] < 1.0
        assert (s["end_type"] == "exit_intent") == (e["outcome"] == "exit_intent")
        assert s["end_type"] in ("exit_intent", "convert_submit") and s["M_final"] > 0
    # 버튼이 있든 없든 판단은 봇 한 명에게 한 번 (같은 하락분으로 두 번 걸러지지 않음)
    for r in (res, run_doc(s4_doc(), params)[1]):
        assert set(Counter(e["persona_uuid"] for e in rejudges(r)).values()) == {1}


# ---------------------------------------------------------------- 기대 5: 단조, T7

@pytest.mark.parametrize("submit_button", [True, False])
def test_e5_raising_s16_never_adds_submits(params, submit_button):
    submits = []
    for lv in (1, 2, 3, 4, 5):
        page, res = run_doc(s4_doc(s16=lv, submit_button=submit_button), params)
        assert level(page) == lv
        submits.append(sum(1 for s in res.sessions if s["submitted"]) / N)
    assert all(b <= a + TOL for a, b in zip(submits, submits[1:])), submits
    assert submits[-1] < submits[0], submits


@pytest.mark.parametrize("submit_button", [True, False])
def test_e5_higher_t7_exits_on_intent_more(params, submit_button):
    _, res = run_doc(s4_doc(submit_button=submit_button), params)
    reached = set(s16_drops(res))                          # 그 칸까지 간 봇 가운데
    lv = {b.persona_uuid: b.levels["T7"] for b in BOTS}
    acc: dict[int, list[int]] = defaultdict(list)
    for s in res.sessions:
        if s["persona_uuid"] in reached:
            acc[lv[s["persona_uuid"]]].append(int(s["end_type"] == "exit_intent"))
    assert all(len(acc[k]) >= 20 for k in (1, 2, 3, 4, 5)), {k: len(v) for k, v in acc.items()}
    rates = [sum(acc[k]) / len(acc[k]) for k in (1, 2, 3, 4, 5)]
    assert all(b >= a - TOL for a, b in zip(rates, rates[1:])), rates
    assert rates[-1] > rates[0], rates


# ---------------------------------------------------------------- 기대 6: 결말의 합

@pytest.mark.parametrize("kw", [dict(), dict(submit_button=False), dict(in_place=True), dict(s16=1)])
def test_e6_endings_sum_to_all_bots(params, kw):
    _, res = run_doc(s4_doc(**kw), params)
    ends = Counter(s["end_type"] for s in res.sessions)
    assert sum(ends.values()) == N == len(res.sessions) and set(ends) <= set(END_TYPES)


# ---------------------------------------------------------------- (나) 손계산, 참여 절차가 없는 경우

def _hand(params: dict, doc: dict, u_end: float):
    code = DECISION_CODE
    dice = FixedDice({(ax, code["R2"]): 0.5 for ax in ("T1", "T2", "T3", "T4", "T5", "T6", "T7")}
                     | {("cta_join", code["CLICK"]): 0.0}, default=0.999)
    dice._values.update({(k, code["REJUDGE_END"]): u_end for k in ("s3_done", "@page")})
    bot = dataclasses.replace(_one_bot(), levels={**_one_bot().levels, "T4": 1})     # 인내로 먼저 끝나지 않는 봇
    page, res = run_doc(doc, params, bots=[bot], dice=dice)
    return page, res, dice


def test_hand_end_judgment_uses_the_click_formula_without_a_button(params):
    _, res, dice = _hand(params, s4_doc(in_place=True), u_end=0.0)
    ev = res.events
    click = next(e for e in ev if e["rule_id"] == "E5-CLICK")
    drop = next(e for e in ev if e["rule_id"] == "E3-S16")
    end = next(e for e in ev if e["rule_id"] == AT_END)
    v = res.bot_values[0]["values"]
    tau = float(params["click_tau"])
    # 버튼이 없으므로 클릭 기준 = T5 기준값 (S05 보정 없음). 긴급성은 클릭 식과 같은 값
    urg = float(params["k_urg"]) * (2 - 1) / 4 * v["urgency_drop"]                # 기준 페이지의 긴급성 2단계
    expect = continue_prob((drop["M_after"] - v["theta"] + urg) / tau, (click["M_after"] - v["theta"] + urg) / tau)
    assert 0.0 < expect < 1.0 and end["p"] == pytest.approx(expect, rel=1e-9)
    assert (end["outcome"], end["element_id"], end["u"]) == ("continue", "@page", 0.0)
    assert res.sessions[0]["end_type"] == "convert_click" and res.sessions[0]["submitted"] is True
    assert [k for (_, k, c, _) in dice.drawn if c == DECISION_CODE["REJUDGE_END"]] == ["@page"]


def test_hand_end_judgment_not_continuing_is_an_intent_exit(params):
    _, res, _ = _hand(params, s4_doc(in_place=True), u_end=0.999999)
    s = res.sessions[0]
    end = next(e for e in res.events if e["rule_id"] == AT_END)
    assert end["outcome"] == "exit_intent" and end["axis"] == "T7"
    assert (s["end_type"], s["end_element_id"], s["end_axis"]) == ("exit_intent", "@page", "T7")
    assert s["clicked"] is True and s["submitted"] is False and s["M_final"] > 0
    assert sum(s["exit_share"].values()) == pytest.approx(1.0)


def test_end_judgment_applies_to_partial_path_and_skips_when_intent_did_not_drop(params):
    doc = s4_doc(submit_button=False)
    doc["capture_status"] = "partial"
    page, res = run_doc(doc, params)
    assert page.path_complete is False
    ends = Counter(s["end_type"] for s in res.sessions)
    assert ends["convert_submit"] == 0 and ends["pass_partial"] > 0 and ends["exit_intent"] > 0
    assert set(intent_exits(res)) == {(AT_END, "s3_done")}


def test_new_dice_kind_keeps_old_codes():
    assert {k: DECISION_CODE[k] for k in ("SAMPLE", "R2", "READ", "OP", "RETRY", "CLICK", "HSCROLL", "REJUDGE")} == {
        "SAMPLE": 1, "R2": 2, "READ": 3, "OP": 41, "RETRY": 42, "CLICK": 5, "HSCROLL": 6, "REJUDGE": 51}
    assert len(set(DECISION_CODE.values())) == len(DECISION_CODE) and "REJUDGE_END" in DECISION_CODE
