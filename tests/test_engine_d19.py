"""엔진 D19: 참여 절차 안에서 의향이 떨어지면 계속할지 다시 판단 (docs/design/엔진_패치노트.md 10절).

미리 적은 기대 1~4 (10-5)를 그대로 테스트로 옮긴 것이다. 실패하면 기대나 허용 오차를 고쳐 통과시키지 않는다 (D9).

기준 파일 tests/fixtures/d19_before.json 은 **D19 구현 전 엔진**(설계 커밋 1c5adef 시점의 src/pipo/engine)으로 만든
봇별 결과다. 이 파일의 snapshot()과 같은 함수로 만들었다. 다시 만들지 않는다 (구현 뒤 엔진으로 만들면 비교가 의미를 잃음).
  - nodrop: 참여 절차에 넘어가는 버튼은 있지만 의향 부담(S16)이 1단계인 페이지. 기대 1의 기준
  - mini, p5: 저장소의 기존 fixture 그대로 (참여 절차에 cta 요소 없음). 기대 1의 기준
  - drop: 같은 페이지에서 S16만 5단계. 기대 4의 기준 (다시 판단이 없던 때의 봇별 결말)
"""

from __future__ import annotations

import copy
import json
import math
from collections import Counter, defaultdict

import pytest
from conftest import MINI, ROOT, RULEBOOK, HashDice, sanity_bots

from pipo.engine import END_TYPES, Bot, simulate
from pipo.engine.model import sigmoid
from pipo.page import build_page, load_rulebook
from pipo.rng import DECISION_CODE, FixedDice

RULES = load_rulebook(RULEBOOK)
SYN = ROOT / "fixtures" / "synthetic"
BEFORE = ROOT / "tests" / "fixtures" / "d19_before.json"
BASE = json.loads((SYN / "s1_slots_base.json").read_text(encoding="utf-8"))
N, SEED, TOL = 600, 42, 0.005
BOTS = sanity_bots(N)
REJUDGE = "E5-REJUDGE-M"
BUTTONS = ("s1_next", "s2_next", "s3_submit")
PRIVACY = {1: "none", 2: "low", 3: "basic", 4: "contact", 5: "high"}
CONTEXT = {1: "same_tab", 2: "new_tab", 3: "other_site", 4: "app_open", 5: "app_install"}


def _el(doc: dict, eid: str) -> dict:
    return next(e for e in doc["elements"] if e["element_id"] == eid)


def d19_doc(s16: int = 1, s17: int = 1, buttons: bool = True) -> dict:
    """s1 기준 페이지 + 뒤 단계마다 넘어가는 버튼(cta) 하나. 사실 값만 바꾸고 등급은 규칙표가 매김."""
    d = copy.deepcopy(BASE)
    _el(d, "s1_login")["fields"][0]["data_category"] = PRIVACY[s16]
    _el(d, "cta_join")["context_switch"] = CONTEXT[s17]
    if buttons:
        src = _el(d, "cta_join")
        for eid, step, order, dest in (("s1_next", 1, 13, "funnel_step_2"), ("s2_next", 2, 21, "funnel_step_3"),
                                       ("s3_submit", 3, 32, None)):
            d["elements"].append({**copy.deepcopy(src), "element_id": eid, "phase": "funnel", "step_no": step,
                                  "order_idx": order, "bbox": None, "destination": dest, "label": "다음", "text": "다음",
                                  "text_chars": 2})
    return d


def run_doc(doc: dict, params: dict, bots=BOTS, dice=None):
    page = build_page(doc, RULES)
    return page, simulate(page, bots, params, dice or HashDice(SEED))


def snapshot(res) -> dict:
    """봇별 결과: [결말, 종료 요소, 이벤트 수, M_final, P_final] (소수 9자리)."""
    n_ev = Counter(e["persona_uuid"] for e in res.events)
    return {s["persona_uuid"]: [s["end_type"], s["end_element_id"], n_ev[s["persona_uuid"]],
                                round(s["M_final"], 9), round(s["P_final"], 9)] for s in res.sessions}


def before() -> dict:
    return json.loads(BEFORE.read_text(encoding="utf-8"))


def grade(page, sid: str) -> int | None:
    g = page.grades.get(sid)
    return g.level if g is not None else None


# ---------------------------------------------------------------- 기대 1: 의향이 떨어지지 않으면 봇 단위로 같다

def test_e1_page_without_intent_drop_in_funnel_is_identical_to_before(params_before_d21, mini_doc):
    params = params_before_d21      # 기준 파일은 D21 전의 조작 실패 배수로 저장한 것 (엔진_패치노트.md 12절)
    ref = before()
    page, res = run_doc(d19_doc(s16=1), params)
    assert grade(page, "privacy_burden") == 1
    assert {e.element_id for e in page.funnel() if e.is_cta} == set(BUTTONS)      # 다시 판단할 자리는 있음
    assert snapshot(res) == ref["nodrop"]
    assert not [e for e in res.events if e["rule_id"] == REJUDGE]
    assert not any(k[2] == DECISION_CODE["REJUDGE"] for k in _drawn(d19_doc(s16=1), params))
    # 저장소의 기존 fixture (참여 절차에 cta 요소가 없음)
    assert snapshot(run_doc(mini_doc, params)[1]) == ref["mini"]
    p5 = json.loads((SYN / "p5_timesale.json").read_text(encoding="utf-8"))
    assert snapshot(run_doc(p5, params)[1]) == ref["p5"]


def _drawn(doc: dict, params: dict) -> list[tuple]:
    dice = FixedDice({}, default=0.5)
    simulate(build_page(doc, RULES), BOTS[:50], params, dice)
    return dice.drawn


def test_e1_no_button_no_rejudge_even_when_intent_drops(params):
    """넘어가는 버튼이 없는 참여 절차 (한계 10-6): S16이 5단계여도 다시 판단이 없다."""
    page, res = run_doc(d19_doc(s16=5, buttons=False), params)
    assert grade(page, "privacy_burden") == 5
    assert any(e["rule_id"] == "E3-S16" for e in res.events)
    assert not [e for e in res.events if e["rule_id"] == REJUDGE]


# ---------------------------------------------------------------- 기대 2: S16·S17 등급을 올리면 제출이 늘지 않는다

@pytest.mark.parametrize("slot, sid", [("s16", "privacy_burden"), ("s17", "context_switch")])
def test_e2_raising_s16_or_s17_never_adds_submits(params, slot, sid):
    submits = []
    for lv in (1, 2, 3, 4, 5):
        page, res = run_doc(d19_doc(**{slot: lv}), params)
        assert grade(page, sid) == lv
        submits.append(sum(1 for s in res.sessions if s["submitted"]) / N)
    assert all(b <= a + TOL for a, b in zip(submits, submits[1:])), submits
    assert submits[-1] < submits[0], submits


# ---------------------------------------------------------------- 기대 3: T7이 높을수록 S16 높은 페이지에서 의향 이탈이 많다

def test_e3_higher_t7_exits_on_intent_more_at_high_s16(params):
    _, res = run_doc(d19_doc(s16=5), params)
    acc: dict[int, list[int]] = defaultdict(list)
    lv = {b.persona_uuid: b.levels["T7"] for b in BOTS}
    for s in res.sessions:
        if s["clicked"]:                                   # 참여 절차에 들어간 봇 가운데
            acc[lv[s["persona_uuid"]]].append(int(s["end_type"] == "exit_intent"))
    assert all(len(acc[k]) >= 30 for k in (1, 2, 3, 4, 5)), {k: len(v) for k, v in acc.items()}
    rates = [sum(acc[k]) / len(acc[k]) for k in (1, 2, 3, 4, 5)]
    assert all(b >= a - TOL for a, b in zip(rates, rates[1:])), rates
    assert rates[-1] > rates[0], rates


# ---------------------------------------------------------------- 기대 4: 생긴 의향 이탈만큼 인내 이탈·제출이 준다

def test_e4_new_intent_exits_come_out_of_submits_and_patience_exits(params_before_d21):
    params = params_before_d21      # 기준 파일은 D21 전의 조작 실패 배수로 저장한 것 (엔진_패치노트.md 12절)
    ref = before()["drop"]
    page, res = run_doc(d19_doc(s16=5), params)
    assert grade(page, "privacy_burden") == 5
    now = snapshot(res)
    assert set(now) == set(ref) and len(now) == N
    ends_now, ends_ref = Counter(v[0] for v in now.values()), Counter(v[0] for v in ref.values())
    assert sum(ends_now.values()) == N and set(ends_now) <= set(END_TYPES)
    rejudged_out = {e["persona_uuid"] for e in res.events if e["rule_id"] == REJUDGE and e["outcome"] == "exit_intent"}
    assert rejudged_out                                                            # 이 검사가 비어 있지 않음
    continued = Counter(e["persona_uuid"] for e in res.events if e["rule_id"] == REJUDGE and e["outcome"] == "continue")
    assert continued
    moved = Counter()
    for uid, v in now.items():
        if uid in rejudged_out:
            assert v[0] == "exit_intent" and v[1] in BUTTONS
            assert ref[uid][0] in ("convert_submit", "exit_patience"), ref[uid]   # 전에는 제출이나 인내 이탈이던 봇
            moved[ref[uid][0]] += 1
        else:                                                                      # 나머지 봇은 전과 완전히 같음
            assert v[:2] == ref[uid][:2] and v[3:] == ref[uid][3:], uid
            assert v[2] == ref[uid][2] + continued[uid], uid                       # 이벤트는 "계속" 기록만 늘어남
    assert ends_now["exit_intent"] - ends_ref["exit_intent"] == len(rejudged_out)
    assert ends_ref["convert_submit"] - ends_now["convert_submit"] == moved["convert_submit"]
    assert ends_ref["exit_patience"] - ends_now["exit_patience"] == moved["exit_patience"]
    for k in END_TYPES:
        if k not in ("exit_intent", "convert_submit", "exit_patience"):
            assert ends_now[k] == ends_ref[k], k


# ---------------------------------------------------------------- 식 (손계산)

def _one_bot() -> Bot:
    return Bot(persona_uuid="hand-1", levels={ax: 3 for ax in ("T1", "T2", "T3", "T4", "T5", "T6")} | {"T7": 5},
               scored={ax: True for ax in ("T1", "T2", "T3", "T4", "T5", "T6", "T7")}, interest_level=3)


def _hand(params: dict, u_rejudge: float):
    """봇 한 명: 개인차 없음(R2 u = 0.5), 조작 실패 없음, 글 안 읽음, 처음 클릭은 누름."""
    code = DECISION_CODE
    dice = FixedDice({(k, code["REJUDGE"]): u_rejudge for k in BUTTONS}
                     | {(ax, code["R2"]): 0.5 for ax in ("T1", "T2", "T3", "T4", "T5", "T6", "T7")}
                     | {("cta_join", code["CLICK"]): 0.0}, default=0.999)
    page, res = run_doc(d19_doc(s16=5), params, bots=[_one_bot()], dice=dice)
    return page, res, dice


def test_hand_continue_probability_is_ratio_of_click_probabilities(params):
    _, res, dice = _hand(params, u_rejudge=0.0)
    ev = res.events
    click = next(e for e in ev if e["rule_id"] == "E5-CLICK")
    m_last = click["M_after"]
    drop = next(e for e in ev if e["rule_id"] == "E3-S16")
    t7_value = res.bot_values[0]["values"]["t7_penalty"]
    assert drop["element_id"] == "s1_login" and drop["dM"] == pytest.approx(-float(params["k16"]) * t7_value)
    m_now = drop["M_after"]
    rj = [e for e in ev if e["rule_id"] == REJUDGE]
    assert [(e["element_id"], e["outcome"], e["step"]) for e in rj] == [("s1_next", "continue", "5_decide")]
    # 클릭 기준: T5 3단계 0.5, 이 버튼의 S05는 5단계(보정 없음). 긴급성: 처음 클릭의 p에서 되짚음
    tau = float(params["click_tau"])
    logit_last = math.log(click["p"] / (1.0 - click["p"]))
    shift = logit_last - m_last / tau                     # (-클릭 기준 + 긴급성) / tau
    expect = sigmoid(m_now / tau + shift) / sigmoid(m_last / tau + shift)
    assert 0.0 < expect < 1.0
    assert rj[0]["p"] == pytest.approx(expect, rel=1e-9) and rj[0]["u"] == 0.0
    assert rj[0]["dM"] == 0.0 and rj[0]["dP"] == 0.0
    # 계속했으면 마지막 판단 때의 M이 갱신됨: 뒤의 버튼 둘에서는 다시 판단하지 않음 (주사위도 뽑지 않음)
    assert [k for (_, k, c, _) in dice.drawn if c == DECISION_CODE["REJUDGE"]] == ["s1_next"]
    assert res.sessions[0]["end_type"] != "exit_intent"                     # 버튼을 지나 다음 장으로 감
    assert any(e["element_id"] == "s2_form" for e in ev)


def test_hand_not_continuing_ends_as_intent_exit_at_the_button(params):
    _, res, _ = _hand(params, u_rejudge=0.999999)
    s = res.sessions[0]
    rj = [e for e in res.events if e["rule_id"] == REJUDGE]
    assert len(rj) == 1 and rj[0]["outcome"] == "exit_intent" and rj[0]["axis"] == "T7"
    assert s["end_type"] == "exit_intent" and s["end_element_id"] == "s1_next" and s["end_axis"] == "T7"
    assert s["submitted"] is False and s["clicked"] is True and s["M_final"] > 0      # M <= 0 이탈이 아님
    assert s["exit_share"] and sum(s["exit_share"].values()) == pytest.approx(1.0)
    assert s["exit_share"]["s1_login"] > 0                                             # 의향을 깎은 요소가 남음
    assert not [e for e in res.events if e["element_id"] in ("s2_form", "s2_next", "s3_submit")]
    end = res.events[-1]
    assert end["step"] == "5_end" and end["outcome"] == "exit_intent" and end["element_id"] == "s1_next"


def test_rejudge_dice_is_a_new_kind_and_old_kinds_keep_their_codes():
    assert {k: DECISION_CODE[k] for k in ("SAMPLE", "R2", "READ", "OP", "RETRY", "CLICK", "HSCROLL")} == {
        "SAMPLE": 1, "R2": 2, "READ": 3, "OP": 41, "RETRY": 42, "CLICK": 5, "HSCROLL": 6}
    assert len(set(DECISION_CODE.values())) == len(DECISION_CODE) and "REJUDGE" in DECISION_CODE


def test_continue_probability_is_stable_when_click_probability_underflows():
    """q(마지막 M)이 0으로 내려앉는 값에서도 계속 확률이 0~1의 유한한 수다 (로그로 계산)."""
    from pipo.engine.model import continue_prob
    assert continue_prob(-800.0, -790.0) == pytest.approx(math.exp(-10.0))
    assert continue_prob(-5000.0, -4999.0) == pytest.approx(math.exp(-1.0))
    assert continue_prob(3.0, 3.0) == 1.0 and continue_prob(4.0, 3.0) == 1.0          # 떨어지지 않았으면 1
    assert continue_prob(-1.0, 2.0) == pytest.approx(sigmoid(-1.0) / sigmoid(2.0))
    assert 0.0 < continue_prob(-1e6, 50.0) or continue_prob(-1e6, 50.0) == 0.0
