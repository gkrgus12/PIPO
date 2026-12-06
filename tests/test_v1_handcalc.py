"""엔진 v1 (24슬롯) 손계산: 고정 주사위로 봇 한두 명을 식(엔진_패치노트.md D12 + 구현 기록)으로 직접 계산해 1e-9까지 맞춘다.

파라미터는 이 파일에 직접 적은 손계산용 값 (설정 파일이 바뀌어도 손계산이 깨지지 않게).
이전 파일 test_v0_handcalc.py(등급 6종 식)를 새 식으로 다시 쓴 것.
"""

from __future__ import annotations

import math

import pytest

from pipo.engine import AXES, Bot, Element, Grade, InputField, Page, PageStatusError, simulate
from pipo.rng import DECISION_CODE as C
from pipo.rng import FixedDice

TOL = 1e-9

HAND = {
    "m0_by_interest": {1: 0.3, 3: 0.5, 5: 0.7}, "m0_unscored": 0.5, "p0": 1.0, "r2_half_width": 0.5,
    "t1_fail_prob": {1: 0.4, 3: 0.15, 5: 0.02},
    "op_difficulty_mult": {1: 2.0, 3: 1.0, 5: 0.5}, "op_fail_patience_cost": 0.5,
    "depth_unit": "pct", "t2_reach_depth_pct": {1: 30, 3: 60, 5: 100}, "t2_read_prob": {1: 0.2, 3: 0.5, 5: 0.9},
    "t3_unfamiliar_penalty": {1: 0.3, 3: 0.1, 5: 0.02}, "t3_retry_prob": {1: 0.2, 3: 0.5, 5: 0.8},
    "t4_allowed_steps": {1: 6, 3: 4, 5: 2}, "t4_fatigue_offset": 1.5, "m_cap": 1.0,
    "t5_click_threshold": {1: 0.7, 3: 0.5, 5: 0.3}, "click_tau": 0.1,
    "urgency_drop": {1: 0.02, 3: 0.05, 5: 0.12}, "delta_rejudge": 0.1,
    "t6_benefit_mult": {1: 0.8, 3: 1.0, 5: 1.5}, "benefit_base_gain": 0.1,
    "t7_field_penalty": {1: 0.02, 3: 0.06, 5: 0.15},
    "cta_unknown_destination_as": "participation",
    # 슬롯 세기 (설정 파일의 임시값과 같은 값을 손계산용으로 적어 둠)
    "k05": 0.1, "k07": 0.5, "a07": 0.5, "k09": 0.15, "k12": 0.1, "k13": 1.0, "k14": 2.0, "k15": 1.5, "k16": 2.0,
    "k17": 1.0, "k18": 2.0, "k19": 1.0, "k20": 1.0, "k21": 0.5, "k22": 0.3, "k23": 0.15, "w23": 0.2,
    "k24": 0.5, "b24": 0.5, "k_urg": 1.0,
}


def sig(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def bot(levels: dict | None = None, interest: int | None = None, uid: str = "b0") -> Bot:
    lv = {ax: 3 for ax in AXES}
    lv.update(levels or {})
    return Bot(persona_uuid=uid, levels=lv, scored={ax: True for ax in AXES}, interest_level=interest)


def r2(**over) -> dict:
    """R2 주사위: 기본 0.5 (= 단계 그대로)."""
    d = {(ax, C["R2"]): 0.5 for ax in AXES}
    for ax, u in over.items():
        d[(ax, C["R2"])] = u
    return d


def drawn_keys(dice: FixedDice) -> list[tuple[str, int]]:
    return [(k, c) for _, k, c, _ in dice.drawn]


G = Grade
PAGE = Page(page_id="hand", page_height_px=1000, viewport_h=812, elements=(
    Element("title", 0, "landing", "text", y_top_px=0, is_text=True, text_chars=10),
    Element("deco", 1, "landing", "image", y_top_px=100),
    Element("ben", 2, "landing", "benefit", y_top_px=200,
            grades={"benefit_value": G(3, "S06-3A"), "benefit_certainty": G(3, "S07-3"), "reward_delay": G(3, "S24-3")}),
    Element("notice", 3, "landing", "notice", y_top_px=300, is_text=True, text_chars=500),
    Element("cta", 4, "landing", "cta", y_top_px=400, interactive=True, is_cta=True,
            grades={"cta_size": G(4, "S01-4"), "cta_contrast": G(5, "S02-5"), "cta_font_size": G(4, "S03-4"),
                    "cta_access": G(5, "S04-5"), "cta_clarity": G(3, "S05-3"), "time_urgency": G(4, "S10-4")}),
    Element("cta_low", 5, "landing", "cta", y_top_px=900, interactive=True, is_cta=True,
            grades={"cta_size": G(3, "S01-3")}),
    Element("f1", 10, "funnel", "form", step_no=1, interactive=True,
            fields=(InputField("name", False, True), InputField("phone", True, True))),
    Element("f2", 11, "funnel", "auth", step_no=2, interactive=True, grades={"cta_size": G(3, "S01-3")}),
), grades={"purchase_burden": G(2, "S09-2"), "funnel_steps": G(3, "S13-3"), "required_fields": G(3, "S14-3"),
           "auth_burden": G(3, "S15-3"), "privacy_burden": G(4, "S16-4")})

# 봇: 모두 3단계(t2n = t5n = 0.5), T6만 4단계 + R2 u=0.25 -> 연속 3.75 -> T6 배수 1.0 + 0.375 × 0.5 = 1.1875
MULT = 1.1875
C07 = 1 - 0.5 * (5 - 3) / 4 * (1 - 0.5 * 0.5)          # 확정성 보정 0.8125
D24 = 1 - 0.5 * (3 - 1) / 4 * (0.5 + 0.5 * 0.5)        # 지연 보정 0.8125
GAIN = 0.1 * 3 * C07 * D24 * MULT * (1 - 0.5)          # base × g06 × c × d × T6 배수 × (1 - M)
M_BEN = 0.5 + GAIN
D09 = 0.15 * (2 - 1) / 4 * MULT                        # S09 2단계 × T6 배수
M_DEC = M_BEN - D09
THETA = 0.5 + 0.1 * (5 - 3) / 4 * (0.5 + 0.5 * 0.5)    # 클릭 기준 + S05 3단계
URG = 1.0 * (4 - 1) / 4 * 0.05                         # k_urg × S10 4단계 × urgency_drop(T5 3단계)
P_CLICK = sig((M_DEC - THETA + URG) / 0.1)
D16 = 2.0 * (4 - 1) / 4 * 0.06                         # S16 4단계 × T7 값(3단계 0.06)
M_F1 = M_DEC - D16


def dp_unit(allowed: float, m: float) -> float:
    """부담 1단위의 인내 감소."""
    return -(1 / allowed) * (1.5 - m)


def base_dice(over: dict | None = None) -> dict:
    d = r2(T6=0.25)
    d.update({
        ("title", C["READ"]): 0.3,
        ("notice", C["READ"]): 0.4,
        ("cta", C["OP"]): 0.05,          # 0.05 < 0.15 × 0.75 -> 실패
        ("cta", C["RETRY"]): 0.3,        # 0.3 < 0.5 -> 재시도
        ("cta#2", C["OP"]): 0.9,         # 성공
        ("cta", C["CLICK"]): 0.6,
        ("f2", C["OP"]): 0.2,
    })
    d.update(over or {})
    return d


def ev(res, element, step, outcome=None):
    out = [e for e in res.events if e["element_id"] == element and e["step"] == step
           and (outcome is None or e["outcome"] == outcome)]
    assert len(out) == 1, (element, step, outcome, out)
    return out[0]


def test_hand_full_path_exit_patience_in_funnel():
    # T4 4단계 -> 허용 단계 3
    res = simulate(PAGE, [bot({"T6": 4, "T4": 4})], HAND, FixedDice(base_dice()))
    s = res.sessions[0]
    b = ev(res, "ben", "3_intent")
    assert b["dM"] == pytest.approx(GAIN, abs=TOL) and b["M_after"] == pytest.approx(M_BEN, abs=TOL)
    assert (b["rule_id"], b["grade_rule_id"], b["axis"]) == ("E3-BENEFIT", "S06-3A;S07-3;S24-3", "T6")
    # 랜딩의 긴 유의사항은 읽어도 인내가 줄지 않음 (이전 "긴 안내" 단위는 S19로 대체, 이 페이지는 S19 등급 없음)
    assert ev(res, "notice", "1_read")["outcome"] == "read"
    assert not [x for x in res.events if x["element_id"] == "notice" and x["step"] == "4_patience"]
    # ② 조작: 최저 등급 = S01·S03의 4 -> 배수 0.75
    op = [x for x in res.events if x["element_id"] == "cta" and x["step"] == "2_op"]
    assert [x["outcome"] for x in op] == ["fail", "ok"]
    assert op[0]["p"] == pytest.approx(0.15 * 0.75, abs=TOL) and op[0]["u"] == 0.05
    assert op[0]["grade_rule_id"] == "S01-4"
    # S04는 계산에 쓰지 않고 1_see 이벤트에 등급만 남음
    see = ev(res, "cta", "1_see")
    assert (see["grade_rule_id"], see["detail"], see["dM"], see["dP"]) == ("S04-5", "S04=5", 0.0, 0.0)
    # 참여를 결정할 때 한 번: S09
    d9 = ev(res, "cta", "3_intent")
    assert (d9["outcome"], d9["rule_id"], d9["grade_rule_id"], d9["axis"]) == ("purchase_burden", "E3-S09", "S09-2", "T6")
    assert d9["dM"] == pytest.approx(-D09, abs=TOL) and d9["M_after"] == pytest.approx(M_DEC, abs=TOL)
    c = ev(res, "cta", "5_decide")
    assert c["outcome"] == "click" and c["p"] == pytest.approx(P_CLICK, abs=TOL) and c["u"] == 0.6
    assert c["grade_rule_id"] == "S10-4;S05-3"
    # 참여 경로: f1 = 입력 칸 (S16 의향, S13 1/2, S14), f2 = 인증 (S13 1/2, S15)
    e16 = ev(res, "f1", "3_intent")
    assert (e16["rule_id"], e16["axis"]) == ("E3-S16", "T7")
    assert e16["dM"] == pytest.approx(-D16, abs=TOL) and e16["M_after"] == pytest.approx(M_F1, abs=TOL)
    dp = dp_unit(3, M_F1)
    e13a, e14 = ev(res, "f1", "4_patience", "funnel_steps"), ev(res, "f1", "4_patience", "required_fields")
    assert e13a["dP"] == pytest.approx((3 - 1) * 1.0 / 2 * dp, abs=TOL) and e13a["rule_id"] == "E4-S13"
    assert e14["dP"] == pytest.approx(2.0 * (3 - 1) / 4 * dp, abs=TOL) and e14["rule_id"] == "E4-S14"
    p_f1 = 1.0 + 2 * dp
    assert e14["P_after"] == pytest.approx(p_f1, abs=TOL)
    e13b, e15 = ev(res, "f2", "4_patience", "funnel_steps"), ev(res, "f2", "4_patience", "auth_burden")
    assert e15["dP"] == pytest.approx(1.5 * (3 - 1) / 4 * dp, abs=TOL) and e15["grade_rule_id"] == "S15-3"
    p_f2 = p_f1 + 1.75 * dp
    assert e15["P_after"] == pytest.approx(p_f2, abs=TOL) and p_f2 < 0
    # S13: 나눠 반영한 단위의 합 = (등급 - 1) × k13
    assert e13a["dP"] + e13b["dP"] == pytest.approx((3 - 1) * 1.0 * dp, abs=TOL)
    assert s["end_type"] == "exit_patience" and s["end_element_id"] == "f2" and s["end_axis"] == "T4"
    assert s["clicked"] is True and s["submitted"] is False
    assert s["exit_share"]["f1"] == pytest.approx(2 / 3.75, abs=TOL)
    assert s["exit_share"]["f2"] == pytest.approx(1.75 / 3.75, abs=TOL)
    assert sum(s["exit_share"].values()) == pytest.approx(1.0, abs=TOL)
    assert s["applied_slots"] == ["S09", "S14", "S15", "S16"]
    # 장식 요소: ① 이벤트 하나, 변화 0
    d = [x for x in res.events if x["element_id"] == "deco"]
    assert len(d) == 1 and d[0]["dM"] == 0 and d[0]["dP"] == 0
    for x in res.events:
        for k in ("step", "element_id", "dM", "dP", "M_after", "P_after", "axis", "u", "p", "rule_id"):
            assert k in x


def test_hand_low_t4_submits():
    # T4 1단계(허용 6) + R2 0 -> 연속 1.0 : 인내 감소가 작아 끝까지
    d = base_dice()
    d[("T4", C["R2"])] = 0.0
    d[("f2", C["REJUDGE_END"])] = 0.0    # D20 제출 직전의 판단: 계속함 (u = 0)
    res = simulate(PAGE, [bot({"T6": 4, "T4": 1})], HAND, FixedDice(d))
    s = res.sessions[0]
    assert s["end_type"] == "convert_submit" and s["submitted"] and s["end_element_id"] == "f2"
    assert s["P_final"] == pytest.approx(1.0 + 3.75 * dp_unit(6, M_F1), abs=TOL)
    assert s["M_final"] == pytest.approx(M_F1, abs=TOL)


def test_hand_no_click_is_deferred():
    res = simulate(PAGE, [bot({"T6": 4})], HAND, FixedDice(base_dice({("cta", C["CLICK"]): 0.999})))
    s = res.sessions[0]
    assert s["end_type"] == "deferred" and s["end_element_id"] == "cta" and s["end_axis"] == "T5"
    assert ev(res, "cta_low", "1_see")["outcome"] == "unseen"
    assert not s["clicked"] and not s["submitted"]
    # 랜딩에서 끝난 봇은 참여 경로 슬롯을 겪지 않음
    assert s["applied_slots"] == ["S09"] and s["P_final"] == pytest.approx(1.0, abs=TOL)


def test_hand_unseen_cta():
    # T2 1단계, R2 0 -> 깊이 30% : cta(40%) 못 봄
    res = simulate(PAGE, [bot({"T6": 4, "T2": 1})], HAND, FixedDice(base_dice({("T2", C["R2"]): 0.0})))
    s = res.sessions[0]
    assert s["end_type"] == "unseen" and s["end_element_id"] is None and s["end_axis"] == "T2"
    assert s["depth"] == pytest.approx(30.0, abs=TOL)
    assert ev(res, "notice", "1_read")["outcome"] == "skip"      # 읽기 확률 0.2, u 0.4
    assert s["P_final"] == pytest.approx(1.0, abs=TOL)
    assert s["applied_slots"] == []                               # 결정에 이르지 못함 -> S09도 없음


def test_hand_op_fail_no_retry_costs_patience_and_blocks_click():
    dice = FixedDice(base_dice({("cta", C["RETRY"]): 0.9}))  # 재시도 안 함
    res = simulate(PAGE, [bot({"T6": 4})], HAND, dice)
    cost = ev(res, "cta", "2_op", "fail_cost")
    assert cost["dP"] == pytest.approx(-0.5, abs=TOL) and cost["P_after"] == pytest.approx(0.5, abs=TOL)
    assert ev(res, "cta", "5_decide")["outcome"] == "cta_op_failed"
    assert ("cta", C["CLICK"]) not in drawn_keys(dice)
    s = res.sessions[0]
    # 판정한 CTA가 없고 깊이 아래에 cta_low가 있으므로 "못 봄"
    assert s["end_type"] == "unseen" and s["cta_op_failed"] == ["cta"] and s["end_element_id"] is None


def test_hand_op_fail_only_cta_is_deferred():
    page = Page("o", 1000, 812, tuple(e for e in PAGE.elements if e.element_id != "cta_low"), grades=PAGE.grades)
    res = simulate(page, [bot({"T6": 4})], HAND, FixedDice(base_dice({("cta", C["RETRY"]): 0.9})))
    s = res.sessions[0]
    assert s["end_type"] == "deferred" and s["end_element_id"] == "cta" and s["end_axis"] is None


def test_hand_op_lowest_of_three_and_none():
    """② 배수는 S01·S02·S03 중 최저. 일부만 있으면 잰 것 중 최저, 다 없으면 1.0."""
    def page(grades):
        return Page("op", 1000, 812, (
            Element("cta", 0, "landing", "cta", y_top_px=0, interactive=True, is_cta=True, grades=grades),))

    def pf(grades):
        d = r2()
        d.update({("cta", C["OP"]): 0.99, ("cta", C["CLICK"]): 0.99})
        return ev(simulate(page(grades), [bot()], HAND, FixedDice(d)), "cta", "2_op")

    low = pf({"cta_size": G(5, "a"), "cta_contrast": G(1, "b"), "cta_font_size": G(4, "c")})
    assert low["p"] == pytest.approx(0.15 * 2.0, abs=TOL) and low["grade_rule_id"] == "b"
    assert pf({"cta_size": G(5, "a"), "cta_font_size": G(2, "c")})["p"] == pytest.approx(0.15 * 1.5, abs=TOL)
    none = pf({})
    assert none["p"] == pytest.approx(0.15, abs=TOL) and none["grade_rule_id"] is None


def test_hand_exit_intent_context_switch():
    """S17(외부·앱 전환, T3): 참여를 결정할 때 한 번. (이전 '낯선 방식' 이탈 손계산을 대신함)"""
    page = Page("u", 1000, 812, (
        Element("cta", 0, "landing", "cta", y_top_px=0, is_cta=True),
    ), grades={"context_switch": G(5, "S17-5")})
    res = simulate(page, [bot({"T3": 1}, interest=1)], HAND, FixedDice(r2(T3=0.0)))  # T3 연속 1.0 -> T3 값 0.3
    s = res.sessions[0]
    e = ev(res, "cta", "3_intent")
    assert (e["rule_id"], e["axis"]) == ("E3-S17", "T3") and e["dM"] == pytest.approx(-1.0 * 1.0 * 0.3, abs=TOL)
    assert s["end_type"] == "exit_intent" and s["end_element_id"] == "cta" and s["end_axis"] == "T3"
    assert s["M_final"] == pytest.approx(0.0, abs=TOL)
    assert s["exit_share"] == {"cta": pytest.approx(1.0)}


def test_hand_social_dependency_weak_t3():
    """S23: k23 × (등급 - 1)/4 × (1 - w23 × t3n). w23 = 0이면 T3 조절이 꺼짐."""
    page = Page("s23", 1000, 812, (Element("cta", 0, "landing", "cta", y_top_px=0, is_cta=True),),
                grades={"social_dependency": G(5, "S23-5")})
    d = r2()
    d[("cta", C["CLICK"])] = 0.99
    on = ev(simulate(page, [bot()], HAND, FixedDice(d)), "cta", "3_intent")
    assert on["dM"] == pytest.approx(-0.15 * 1.0 * (1 - 0.2 * 0.5), abs=TOL) and on["axis"] == "T3"
    off = ev(simulate(page, [bot()], dict(HAND, w23=0.0), FixedDice(d)), "cta", "3_intent")
    assert off["dM"] == pytest.approx(-0.15, abs=TOL) and off["axis"] is None


def test_hand_modal_on_entry():
    """S20: 들어올 때 한 번. 첫 이벤트, 페이지 전체(@page)에 붙음."""
    page = Page("m", 1000, 812, (Element("deco", 0, "landing", "image", y_top_px=0),),
                grades={"modal_friction": G(3, "S20-3")})
    res = simulate(page, [bot()], HAND, FixedDice(r2()))
    e = res.events[0]
    assert (e["step"], e["element_id"], e["rule_id"], e["grade_rule_id"], e["phase"]) == (
        "0_enter", "@page", "E0-S20", "S20-3", "landing")
    assert e["dP"] == pytest.approx(1.0 * (3 - 1) / 4 * dp_unit(4, 0.5), abs=TOL)      # -0.125
    assert res.sessions[0]["applied_slots"] == ["S20"]


def test_hand_social_proof_counts_only_increase():
    """S12(축 없음): 여러 요소가 있으면 지금까지 본 최고 등급까지의 증가분만."""
    page = Page("sp", 1000, 812, (
        Element("a", 0, "landing", "info", y_top_px=0, grades={"social_proof": G(3, "S12-3")}),
        Element("b", 1, "landing", "info", y_top_px=10, grades={"social_proof": G(2, "S12-2")}),
        Element("c", 2, "landing", "info", y_top_px=20, grades={"social_proof": G(5, "S12-5")}),
    ))
    res = simulate(page, [bot()], HAND, FixedDice(r2()))
    g1 = 0.1 * (3 - 1) / 4 * (1 - 0.5)
    assert ev(res, "a", "3_intent")["dM"] == pytest.approx(g1, abs=TOL)
    assert not [e for e in res.events if e["element_id"] == "b" and e["step"] == "3_intent"]
    assert ev(res, "c", "3_intent")["dM"] == pytest.approx(0.1 * (5 - 3) / 4 * (1 - 0.5 - g1), abs=TOL)
    assert ev(res, "c", "3_intent")["axis"] is None


def test_hand_urgency_uses_higher_of_time_and_quantity():
    page = Page("ug", 1000, 812, (
        Element("u", 0, "landing", "info", y_top_px=0,
                grades={"time_urgency": G(3, "S10-3"), "quantity_scarcity": G(5, "S11-5")}),
        Element("cta", 1, "landing", "cta", y_top_px=10, is_cta=True),
    ))
    d = r2()
    d[("cta", C["CLICK"])] = 0.99
    c = ev(simulate(page, [bot()], HAND, FixedDice(d)), "cta", "5_decide")
    assert c["p"] == pytest.approx(sig((0.5 - 0.5 + 1.0 * 1.0 * 0.05) / 0.1), abs=TOL)   # 5단계 하나만
    assert c["grade_rule_id"] == "S11-5"


def test_hand_benefit_disclosure_decides_when_known():
    """S08: 4~5 = 도달 시, 3 = 읽은 봇만, 1~2 = M을 올리지 않음. 따로 깎지 않는다."""
    def page(level):
        return Page("s8", 1000, 812, (
            Element("ben", 0, "landing", "benefit", y_top_px=0,
                    grades={"benefit_value": G(5, "S06-5A"), "benefit_disclosure": G(level, f"S08-{level}")}),))

    gain = 0.1 * 5 * 1.0 * (1 - 0.5)
    for lv in (4, 5):
        assert ev(simulate(page(lv), [bot()], HAND, FixedDice(r2())), "ben", "3_intent")["dM"] == pytest.approx(gain, abs=TOL)
    for lv in (1, 2):
        dice = FixedDice(r2())
        e = ev(simulate(page(lv), [bot()], HAND, dice), "ben", "3_intent")
        assert (e["outcome"], e["rule_id"], e["dM"]) == ("benefit_hidden", "E3-S08-HIDDEN", 0.0)
        assert ("ben", C["READ"]) not in drawn_keys(dice)
    read = simulate(page(3), [bot()], HAND, FixedDice({**r2(), ("ben", C["READ"]): 0.1}))    # 0.1 < 0.5
    assert ev(read, "ben", "3_intent")["dM"] == pytest.approx(gain, abs=TOL)
    skip = simulate(page(3), [bot()], HAND, FixedDice({**r2(), ("ben", C["READ"]): 0.9}))
    assert ev(skip, "ben", "3_intent")["outcome"] == "benefit_hidden" and skip.sessions[0]["M_final"] == 0.5


def test_hand_horizontal_friction_on_target_cta():
    """S21: 떠 있지 않은 목표 CTA를 볼 확률 × (1 - k21 × (등급 - 1)/4). 봇마다 주사위 한 번."""
    page = Page("hs", 1000, 812, (
        Element("c1", 0, "landing", "cta", y_top_px=0, is_cta=True),
        Element("c2", 1, "landing", "cta", y_top_px=10, is_cta=True),
    ), grades={"horizontal_friction": G(5, "S21-5")})
    dice = FixedDice({**r2(), ("@page", C["HSCROLL"]): 0.6})
    miss = simulate(page, [bot()], HAND, dice)
    e = [x for x in miss.events if x["rule_id"] == "E1-S21"]
    assert [(x["element_id"], x["outcome"], x["u"]) for x in e] == [("c1", "unseen", 0.6), ("c2", "unseen", 0.6)]
    assert e[0]["p"] == pytest.approx(1 - 0.5 * 1.0, abs=TOL)
    assert drawn_keys(dice).count(("@page", C["HSCROLL"])) == 1
    s = miss.sessions[0]
    assert s["end_type"] == "unseen" and s["end_axis"] is None and s["hscroll_missed"] == ["c1", "c2"]
    ok = simulate(page, [bot()], HAND, FixedDice({**r2(), ("@page", C["HSCROLL"]): 0.4, ("c1", C["CLICK"]): 0.0}))
    assert ok.sessions[0]["end_type"] == "convert_click"


def _notice_funnel(progress_level: int | None) -> Page:
    prog = {"progress_guide": G(progress_level, f"S22-{progress_level}")} if progress_level else {}
    return Page("nf", 1000, 812, (
        Element("cta", 0, "landing", "cta", y_top_px=0, is_cta=True, destination="funnel_step_1"),
        Element("prog", 1, "funnel", "info", step_no=1, grades=prog),
        Element("terms", 2, "funnel", "terms", step_no=1, is_text=True, text_chars=40),
    ), grades={"condition_burden": G(5, "S19-5")})


def test_hand_condition_burden_only_for_readers_and_progress_relief():
    """S19: 유의사항을 읽은 봇만. S22: 참여 경로의 인내 감소에 (1 - k22 × (등급 - 1)/4)."""
    def run(read_u, level):
        d = {**r2(), ("cta", C["CLICK"]): 0.0, ("terms", C["READ"]): read_u}
        return simulate(_notice_funnel(level), [bot()], HAND, FixedDice(d))

    e = ev(run(0.1, None), "terms", "4_patience")
    assert e["rule_id"] == "E4-S19" and e["dP"] == pytest.approx(1.0 * 1.0 * dp_unit(4, 0.5), abs=TOL)   # -0.25
    assert not [x for x in run(0.9, None).events if x["step"] == "4_patience"]
    r = ev(run(0.1, 5), "terms", "4_patience")
    assert r["dP"] == pytest.approx(dp_unit(4, 0.5) * (1 - 0.3 * 1.0), abs=TOL)
    assert r["grade_rule_id"] == "S19-5;S22-5" and r["detail"].endswith(";S22=5")
    assert ev(run(0.1, 1), "terms", "4_patience")["dP"] == pytest.approx(dp_unit(4, 0.5), abs=TOL)   # 1단계는 효과 없음


def test_hand_path_entry_fallback_when_no_anchor_element():
    """기준 요소가 없으면 참여 경로에 들어서는 순간(목표 CTA 클릭 직후) 한 번. in_place도 클릭 직후에 겪는다."""
    def page(extra):
        return Page("pe", 1000, 812, (
            Element("coupon", 0, "landing", "cta", y_top_px=0, is_cta=True, destination="in_place"),
        ), grades={"required_fields": G(5, "S14-5"), "privacy_burden": G(3, "S16-3"), **extra})

    d = {**r2(), ("coupon", C["CLICK"]): 0.0}
    d[("@page", C["REJUDGE_END"])] = 0.0   # D20 전환으로 기록하기 직전의 판단: 계속함 (u = 0)
    res = simulate(page({}), [bot()], HAND, FixedDice(d))
    path = [e for e in res.events if e["element_id"] == "@page"]
    assert [(e["rule_id"], e["phase"]) for e in path] == [("E3-S16", "funnel"), ("E4-S14", "funnel"),
                                                          ("E5-REJUDGE-END", "landing")]   # D20: 끝의 판단 기록 (계속함)
    m = 0.5 - 2.0 * (3 - 1) / 4 * 0.06
    assert path[0]["M_after"] == pytest.approx(m, abs=TOL)
    assert path[1]["dP"] == pytest.approx(2.0 * 1.0 * dp_unit(4, m), abs=TOL)
    s = res.sessions[0]
    assert s["end_type"] == "convert_click" and s["submitted"] and s["end_element_id"] == "coupon"
    # 부담이 더 크면 클릭하고도 인내 이탈로 끝남 (전환 아님)
    heavy = simulate(page({"auth_burden": G(5, "S15-5"), "task_complexity": G(5, "S18-5")}), [bot()], HAND,
                     FixedDice(d))
    h = heavy.sessions[0]
    assert h["P_final"] == pytest.approx(1.0 + (2.0 + 1.5 + 2.0) * dp_unit(4, m), abs=TOL) and h["P_final"] < 0
    assert (h["end_type"], h["end_element_id"], h["clicked"], h["submitted"]) == ("exit_patience", "@page", True, False)
    assert h["exit_share"] == {"@page": pytest.approx(1.0)}


def test_hand_no_grade_is_no_effect_not_level_3():
    """등급 없음(없음·N/A·null)은 효과 없음. 3단계로 가정하지 않는다."""
    page = Page("ng", 1000, 812, (
        Element("cta", 0, "landing", "cta", y_top_px=0, is_cta=True, destination="funnel_step_1"),
        Element("form", 1, "funnel", "form", step_no=1, fields=(InputField("a", None, True),)),
    ), unconfirmed_slots=("S13", "S14", "S16"))
    res = simulate(page, [bot()], HAND, FixedDice({**r2(), ("cta", C["CLICK"]): 0.0}))
    s = res.sessions[0]
    assert s["end_type"] == "convert_submit" and s["M_final"] == 0.5 and s["P_final"] == 1.0
    assert s["applied_slots"] == [] and s["unconfirmed_slots"] == ["S13", "S14", "S16"]
    assert res.info["unconfirmed_slots"] == ["S13", "S14", "S16"]


# ---- 결말 일곱 가지: 수집 구간 통과 (D11) ----
def test_partial_path_ends_as_pass_partial_not_conversion():
    els = (Element("cta", 0, "landing", "cta", y_top_px=0, is_cta=True, destination="funnel_step_1"),
           Element("form", 1, "funnel", "form", step_no=1))
    d = {**r2(), ("cta", C["CLICK"]): 0.0}
    full = simulate(Page("c", 1000, 812, els), [bot()], HAND, FixedDice(d)).sessions[0]
    assert full["end_type"] == "convert_submit" and full["submitted"] is True
    part = simulate(Page("p", 1000, 812, els, path_complete=False), [bot()], HAND, FixedDice(d)).sessions[0]
    assert (part["end_type"], part["end_element_id"], part["clicked"], part["submitted"]) == (
        "pass_partial", "form", True, False)
    # 수집된 funnel 요소가 없어도 "수집 안 됨"이면 클릭 전환이 아님. "원래 없음"(path_complete)이면 클릭 전환
    no_funnel = simulate(Page("n", 1000, 812, els[:1], path_complete=False), [bot()], HAND, FixedDice(d)).sessions[0]
    assert no_funnel["end_type"] == "pass_partial" and no_funnel["submitted"] is False
    none = simulate(Page("o", 1000, 812, els[:1]), [bot()], HAND, FixedDice(d)).sessions[0]
    assert none["end_type"] == "convert_click" and none["submitted"] is True


# ---- 페이지 상태 (D10) ----
def test_blocked_page_is_not_run_and_capture_failed_is_refused():
    els = (Element("cta", 0, "landing", "cta", y_top_px=0, is_cta=True),)
    res = simulate(Page("b", 1000, 812, els, status="blocked", status_reason="행사 종료"), [bot()], HAND,
                   FixedDice({}))
    assert res.status == "blocked" and res.sessions == [] and res.events == [] and res.bot_values == []
    assert res.info["page_status"] == "blocked" and res.info["page_status_reason"] == "행사 종료"
    with pytest.raises(PageStatusError, match="수집 실패"):
        simulate(Page("f", 1000, 812, els, status="capture_failed", status_reason="capture_status = failed"),
                 [bot()], HAND, FixedDice({}))


def test_bad_slot_strength_rejected():
    page = Page("p", 1000, 812, (Element("t", 0, "landing", "text", y_top_px=0),))
    for key, bad in (("k14", -1), ("k07", 1.5), ("b24", "0.5"), ("k21", True)):
        with pytest.raises(ValueError, match=key):
            simulate(page, [bot()], dict(HAND, **{key: bad}), FixedDice(r2(), default=0.99))
    missing = {k: v for k, v in HAND.items() if k != "k_urg"}
    with pytest.raises(ValueError, match="k_urg"):
        simulate(page, [bot()], missing, FixedDice(r2(), default=0.99))


def test_hand_repeat_cta_needs_rejudge_delta():
    page = Page("r", 1000, 812, (
        Element("c1", 0, "landing", "cta", y_top_px=0, is_cta=True),
        Element("c2", 1, "landing", "cta", y_top_px=100, is_cta=True),
        Element("ben", 2, "landing", "benefit", y_top_px=200, grades={"benefit_value": G(3, "S06-3A")}),   # +0.15
        Element("c3", 3, "landing", "cta", y_top_px=300, is_cta=True),
    ))
    d = r2()
    d.update({("c1", C["CLICK"]): 0.7, ("c3", C["CLICK"]): 0.1})   # c2는 주사위를 뽑으면 안 됨
    dice = FixedDice(d)
    res = simulate(page, [bot()], HAND, dice)
    assert ev(res, "c1", "5_decide")["p"] == pytest.approx(0.5, abs=TOL)
    assert ev(res, "c2", "5_decide")["outcome"] == "no_rejudge"
    c3 = ev(res, "c3", "5_decide")
    m = 0.5 + 0.1 * 3 * 1.0 * (1 - 0.5)
    assert c3["outcome"] == "click" and c3["p"] == pytest.approx(sig((m - 0.5) / 0.1), abs=TOL)
    assert ("c2", C["CLICK"]) not in drawn_keys(dice)
    s = res.sessions[0]
    assert s["end_type"] == "convert_click" and s["submitted"] and s["n_cta_judged"] == 2


def test_hand_sticky_cta_rejudged_after_benefit():
    page = Page("s", 3000, 812, (
        Element("sticky", 0, "landing", "cta", y_top_px=2900, sticky=True, is_cta=True),
        Element("ben", 1, "landing", "benefit", y_top_px=100, grades={"benefit_value": G(4, "S06-4A")}),  # +0.2
        Element("deco", 2, "landing", "image", y_top_px=200),
    ))
    d = r2()
    d.update({("sticky", C["CLICK"]): 0.7, ("sticky@ben", C["CLICK"]): 0.1})
    res = simulate(page, [bot()], HAND, FixedDice(d))
    assert ev(res, "sticky", "1_see")["rule_id"] == "E1-STICKY"
    decides = [e for e in res.events if e["step"] == "5_decide"]
    assert [e["detail"] for e in decides] == ["sticky", "sticky@ben"]
    assert decides[1]["p"] == pytest.approx(sig((0.7 - 0.5) / 0.1), abs=TOL)
    assert res.sessions[0]["click_element_id"] == "sticky"


def test_r2_interpolation_values():
    res = simulate(PAGE, [bot({"T6": 4, "T1": 2})], HAND, FixedDice(base_dice({("T1", C["R2"]): 1.0, ("f2", C["OP"]): 0.9,
                                                                               ("f2", C["REJUDGE_END"]): 0.0})))   # D20: 계속함
    v = res.bot_values[0]
    assert v["level_cont"]["T1"] == pytest.approx(2.5, abs=TOL)
    assert v["values"]["fail"] == pytest.approx(0.4 + 0.75 * (0.15 - 0.4), abs=TOL)
    assert v["level_cont"]["T6"] == pytest.approx(3.75, abs=TOL)
    assert v["values"]["benefit_mult"] == pytest.approx(1.1875, abs=TOL)
    assert v["values"]["t5n"] == pytest.approx(0.5, abs=TOL)      # (연속 단계 - 1) / 4


def test_unscored_axis_fixed_at_3_without_dice():
    b = Bot("x", {ax: 5 for ax in AXES}, {ax: ax != "T7" for ax in AXES}, None)
    dice = FixedDice(base_dice())
    res = simulate(PAGE, [b], HAND, dice)
    assert res.bot_values[0]["level_cont"]["T7"] == 3.0 and res.bot_values[0]["r2_u"]["T7"] is None
    assert ("T7", C["R2"]) not in drawn_keys(dice)
    assert res.bot_values[0]["M0"] == 0.5


# ---- T2 도달 깊이 단위 (D8: 화면 수가 기준. pct는 식만 남아 있음) ----
def _depth_page(height: float, ys: tuple[float, float]) -> Page:
    return Page("d", height, 812, (
        Element("edge", 0, "landing", "image", y_top_px=ys[0]),
        Element("cta", 1, "landing", "cta", y_top_px=ys[1], is_cta=True),
    ))


def test_hand_depth_pct():
    # T2 2단계 + R2 u=0.75 -> 연속 2.25 -> 30 + (1.25 / 2) × (60 - 30) = 48.75% -> 1000px 페이지의 487.5px
    page = _depth_page(1000, (487.5, 487.6))
    res = simulate(page, [bot({"T2": 2})], HAND, FixedDice(r2(T2=0.75)))
    s = res.sessions[0]
    assert s["depth_unit"] == "pct"
    assert s["depth"] == pytest.approx(48.75, abs=TOL) and s["depth_px"] == pytest.approx(487.5, abs=TOL)
    assert ev(res, "edge", "1_see")["outcome"] == "seen"          # 경계는 보임 (y <= D)
    assert ev(res, "cta", "1_see")["outcome"] == "unseen"
    assert s["end_type"] == "unseen" and s["end_axis"] == "T2"


def test_hand_depth_screens():
    # 화면 수 기준값 1.5 / 3.0 / end. 페이지 4060px = 5화면
    hand = dict(HAND, depth_unit="screens", t2_reach_depth_screens={1: 1.5, 3: 3.0, 5: "end"})
    # T2 4단계 + R2 u=0.25 -> 연속 3.75 -> 3.0 + (0.75 / 2) × (5.0 - 3.0) = 3.75화면 = 3.75 × 812 = 3045px
    page = _depth_page(4060, (3045, 3045.5))
    res = simulate(page, [bot({"T2": 4})], hand, FixedDice(r2(T2=0.25)))
    s = res.sessions[0]
    assert s["depth_unit"] == "screens" and res.info["depth_unit"] == "screens"
    assert s["depth"] == pytest.approx(3.75, abs=TOL) and s["depth_px"] == pytest.approx(3045.0, abs=TOL)
    assert ev(res, "edge", "1_see")["outcome"] == "seen"
    assert ev(res, "cta", "1_see")["outcome"] == "unseen"
    assert s["end_type"] == "unseen"
    # 같은 봇, 5단계 끝: "end" = 페이지 높이 / 화면 높이 -> 끝까지 봄, CTA 판정
    d = r2(T2=1.0)
    d[("cta", C["CLICK"])] = 0.0
    res5 = simulate(page, [bot({"T2": 5})], hand, FixedDice(d))
    assert res5.sessions[0]["depth_px"] == pytest.approx(4060.0, abs=TOL)
    assert ev(res5, "cta", "1_see")["outcome"] == "seen" and res5.sessions[0]["end_type"] == "convert_click"


# ---- 결정 D1 (2026-11-29): CTA 목적지 -> 참여 CTA만 클릭 판정 ----
def _dest_page(dest_a: str | None, *, y_a: float = 0) -> Page:
    return Page("dst", 1000, 812, (
        Element("cta_a", 0, "landing", "cta", y_top_px=y_a, interactive=True, is_cta=True,
                destination=dest_a, grades={"cta_size": G(3, "S01-3")}),
        Element("cta_p", 1, "landing", "cta", y_top_px=100, interactive=True, is_cta=True,
                destination="funnel_step_1", grades={"cta_size": G(3, "S01-3")}),
    ))


def _dest_dice() -> dict:
    d = r2()
    d.update({("cta_a", C["OP"]): 0.9, ("cta_a", C["CLICK"]): 0.0,
              ("cta_p", C["OP"]): 0.9, ("cta_p", C["CLICK"]): 0.4})
    return d


@pytest.mark.parametrize("dest", ["external", "same_page"])
def test_d1_non_participation_cta_has_no_op_no_click(dest):
    dice = FixedDice(_dest_dice())
    res = simulate(_dest_page(dest), [bot()], HAND, dice)
    a = [e for e in res.events if e["element_id"] == "cta_a"]
    # ① 보임 -> ②·⑤ 판정 없이 "참여 아님" 기록만. 계기판 그대로 (M0 0.5, P0 1.0)
    assert [(e["step"], e["outcome"]) for e in a] == [("1_see", "seen"), ("5_decide", "not_participation")]
    d = a[1]
    assert d["rule_id"] == "E5-NOT-PARTICIPATION" and d["participation"] is False and d["detail"] == dest
    assert d["unknown"] is None and d["u"] is None and d["p"] is None
    assert d["dM"] == 0 and d["dP"] == 0 and d["M_after"] == 0.5 and d["P_after"] == 1.0
    assert ("cta_a", C["OP"]) not in drawn_keys(dice) and ("cta_a", C["CLICK"]) not in drawn_keys(dice)
    # 참여 CTA는 첫 판정 (다시 판정 조건 없음): p = σ((0.5 - 0.5) / 0.1) = 0.5, u 0.4 -> 클릭
    c = ev(res, "cta_p", "5_decide")
    assert c["outcome"] == "click" and c["rule_id"] == "E5-CLICK" and c["participation"] is True
    assert c["p"] == pytest.approx(0.5, abs=TOL) and c["unknown"] is None
    s = res.sessions[0]
    assert s["click_element_id"] == "cta_p" and s["n_cta_judged"] == 1 and s["end_type"] == "convert_click"
    # landing CTA 판정 이벤트 말고는 participation = None
    assert all(e["participation"] is None for e in res.events if e["step"] != "5_decide")


def test_d1_only_non_participation_cta_is_deferred_not_unseen():
    # 참여 아닌 CTA가 도달 깊이(60%) 아래에 있어도 "못 봄"이 아니라 판정 없는 미룸
    page = Page("ext", 1000, 812, (
        Element("ben", 0, "landing", "benefit", y_top_px=0, grades={"benefit_value": G(1, "S06-1A")}),
        Element("cta_ext", 1, "landing", "cta", y_top_px=900, is_cta=True, destination="external"),
    ))
    res = simulate(page, [bot()], HAND, FixedDice(r2()))
    s = res.sessions[0]
    assert ev(res, "cta_ext", "1_see")["outcome"] == "unseen"
    assert s["end_type"] == "deferred" and s["end_element_id"] is None and s["end_axis"] is None
    assert s["n_cta_judged"] == 0 and not s["clicked"]


def test_d1_sticky_non_participation_cta_not_rejudged():
    page = Page("st", 3000, 812, (
        Element("sticky", 0, "landing", "cta", y_top_px=2900, sticky=True, is_cta=True, destination="external"),
        Element("ben", 1, "landing", "benefit", y_top_px=100, grades={"benefit_value": G(4, "S06-4A")}),
    ))
    dice = FixedDice(r2())
    res = simulate(page, [bot()], HAND, dice)
    assert [e["outcome"] for e in res.events if e["step"] == "5_decide"] == ["not_participation"]
    assert all(c != C["CLICK"] for _, c in drawn_keys(dice))
    assert res.sessions[0]["end_type"] == "deferred"


@pytest.mark.parametrize("dest", [None, "unknown"])
def test_d1_unknown_destination_follows_param(dest):
    # participation (설정 기본값): 전과 같이 판정. cta_a: p = 0.5, u 0.0 -> 클릭
    res = simulate(_dest_page(dest), [bot()], HAND, FixedDice(_dest_dice()))
    a = ev(res, "cta_a", "5_decide")
    assert a["outcome"] == "click" and a["participation"] is True and a["unknown"] == "destination"
    assert a["p"] == pytest.approx(0.5, abs=TOL)
    assert ev(res, "cta_a", "2_op")["outcome"] == "ok"
    assert res.sessions[0]["click_element_id"] == "cta_a"
    # not_participation: 판정 없이 지나가고 cta_p에서 판정
    hand = dict(HAND, cta_unknown_destination_as="not_participation")
    dice = FixedDice(_dest_dice())
    res2 = simulate(_dest_page(dest), [bot()], hand, dice)
    a2 = ev(res2, "cta_a", "5_decide")
    assert a2["outcome"] == "not_participation" and a2["participation"] is False and a2["unknown"] == "destination"
    assert ("cta_a", C["CLICK"]) not in drawn_keys(dice) and ("cta_a", C["OP"]) not in drawn_keys(dice)
    assert res2.sessions[0]["click_element_id"] == "cta_p"


def test_d1_unknown_destination_on_rejudge_and_opfail_events():
    # 모름 표시는 판정을 건너뛴 경우(no_rejudge)와 조작 실패(cta_op_failed)에도 남음
    page = Page("rj", 1000, 812, (
        Element("c1", 0, "landing", "cta", y_top_px=0, is_cta=True),
        Element("c2", 1, "landing", "cta", y_top_px=100, is_cta=True),
        Element("c3", 2, "landing", "cta", y_top_px=200, interactive=True, is_cta=True,
                grades={"cta_size": G(3, "S01-3")}),
    ))
    d = r2()
    d.update({("c1", C["CLICK"]): 0.9, ("c3", C["OP"]): 0.0, ("c3", C["RETRY"]): 0.9})
    res = simulate(page, [bot()], HAND, FixedDice(d))
    outs = [(e["element_id"], e["outcome"], e["unknown"], e["participation"])
            for e in res.events if e["step"] == "5_decide"]
    assert outs == [("c1", "no_click", "destination", True), ("c2", "no_rejudge", "destination", True),
                    ("c3", "cta_op_failed", "destination", True)]


def test_d1_bad_destination_or_param_rejected():
    with pytest.raises(ValueError, match="destination"):
        simulate(_dest_page("somewhere"), [bot()], HAND, FixedDice(_dest_dice()))
    with pytest.raises(ValueError, match="cta_unknown_destination_as"):
        simulate(_dest_page(None), [bot()], dict(HAND, cta_unknown_destination_as="yes"), FixedDice(_dest_dice()))


def test_d1_funnel_cta_still_operated():
    # funnel 안의 CTA(다음 단계 버튼)는 destination과 상관없이 ② 그대로, 클릭 판정 없음
    page = Page("fc", 1000, 812, (
        Element("cta", 0, "landing", "cta", y_top_px=0, is_cta=True, destination="funnel_step_1"),
        Element("next", 1, "funnel", "cta", step_no=1, interactive=True, is_cta=True, destination="external",
                grades={"cta_size": G(3, "S01-3")}),
    ))
    d = r2()
    d.update({("cta", C["CLICK"]): 0.0, ("next", C["OP"]): 0.9})
    res = simulate(page, [bot()], HAND, FixedDice(d))
    assert ev(res, "next", "2_op")["outcome"] == "ok"
    assert not [e for e in res.events if e["element_id"] == "next" and e["step"] == "5_decide"]
    assert res.sessions[0]["end_type"] == "convert_submit"


def test_funnel_form_is_not_operated():
    """② 조작 판정 대상은 S01~S03 대상(cta·auth·app_install). 입력 폼은 조작 판정을 하지 않는다 (구현 기록)."""
    page = Page("ff", 1000, 812, (
        Element("cta", 0, "landing", "cta", y_top_px=0, is_cta=True, destination="funnel_step_1"),
        Element("form", 1, "funnel", "form", step_no=1, interactive=True, fields=(InputField("a", False, True),)),
    ))
    dice = FixedDice({**r2(), ("cta", C["CLICK"]): 0.0})
    res = simulate(page, [bot()], HAND, dice)
    assert not [e for e in res.events if e["step"] == "2_op"]
    assert ("form", C["OP"]) not in drawn_keys(dice) and res.sessions[0]["end_type"] == "convert_submit"


def _in_place_page() -> Page:
    """in_place CTA(쿠폰 받기) + funnel 참여 CTA + funnel 단계가 함께 있는 페이지."""
    return Page("ip", 1000, 812, (
        Element("coupon", 0, "landing", "cta", y_top_px=0, interactive=True, is_cta=True,
                destination="in_place", grades={"cta_size": G(3, "S01-3")}),
        # 혜택으로 M이 Δ_rejudge 이상 올라야 다음 CTA가 다시 판정됨 (0.5 + 0.1 × 4 × 1.0 × (1 - 0.5) = 0.7)
        Element("ben", 1, "landing", "benefit", y_top_px=50, grades={"benefit_value": G(4, "S06-4A")}),
        Element("cta_p", 2, "landing", "cta", y_top_px=100, interactive=True, is_cta=True,
                destination="funnel_step_1", grades={"cta_size": G(3, "S01-3")}),
        Element("form", 10, "funnel", "form", step_no=1, interactive=True,
                fields=(InputField("phone", sensitive=True, required=True),)),
    ))


def _in_place_dice(coupon_click: float, cta_p_click: float = 0.0) -> dict:
    d = r2()
    d.update({("coupon", C["OP"]): 0.9, ("coupon", C["CLICK"]): coupon_click,
              ("cta_p", C["OP"]): 0.9, ("cta_p", C["CLICK"]): cta_p_click})
    return d


def test_d1_in_place_click_converts_without_funnel():
    dice = FixedDice(_in_place_dice(0.0))
    res = simulate(_in_place_page(), [bot()], HAND, dice)
    a = ev(res, "coupon", "5_decide")
    # 참여 CTA: ② 조작 + ⑤ 클릭 판정. p = σ(0) = 0.5, u 0.0 -> 클릭. 모름 표시 없음
    assert ev(res, "coupon", "2_op")["outcome"] == "ok"
    assert a["outcome"] == "click" and a["participation"] is True and a["unknown"] is None
    assert a["p"] == pytest.approx(0.5, abs=TOL)
    # funnel이 있어도 들어가지 않음: funnel 요소 이벤트·주사위 없음, 뒤 CTA도 판정 없음
    assert not [e for e in res.events if e["phase"] == "funnel"]
    assert not [e for e in res.events if e["element_id"] in ("ben", "form", "cta_p")]
    assert all(k not in ("form", "cta_p") for k, _ in drawn_keys(dice))
    end = res.events[-1]
    assert end["step"] == "5_end" and end["outcome"] == "convert_click" and end["detail"] == "in_place"
    assert end["rule_id"] == "E5-END" and end["element_id"] == "coupon" and end["phase"] == "landing"
    assert end["dM"] == 0 and end["dP"] == 0 and end["M_after"] == 0.5 and end["P_after"] == 1.0
    s = res.sessions[0]
    assert s["end_type"] == "convert_click" and s["submitted"] is True and s["clicked"] is True
    assert s["click_element_id"] == "coupon" and s["end_element_id"] == "coupon" and s["end_axis"] is None


def test_d1_in_place_no_click_then_funnel_cta_still_enters_funnel():
    # in_place 안 누름(u 0.9 >= 0.5) -> funnel_step CTA는 전처럼 funnel 진입, 5_end detail 없음
    res = simulate(_in_place_page(), [bot()], HAND, FixedDice(_in_place_dice(0.9)))
    assert ev(res, "coupon", "5_decide")["outcome"] == "no_click"
    c = ev(res, "cta_p", "5_decide")
    assert c["outcome"] == "click" and c["p"] == pytest.approx(sig((0.7 - 0.5) / 0.1), abs=TOL)
    assert ev(res, "form", "1_see")["rule_id"] == "E1-FUNNEL"
    end = res.events[-1]
    assert end["outcome"] == "convert_submit" and end["detail"] is None and end["phase"] == "funnel"
    s = res.sessions[0]
    assert s["click_element_id"] == "cta_p" and s["end_element_id"] == "form" and s["submitted"] is True


def test_d1_in_place_is_participation_without_unknown_mark():
    from pipo.engine.walk import cta_participation
    el = Element("coupon", 0, "landing", "cta", is_cta=True, destination="in_place")
    # 설정이 not_participation이어도 in_place는 모름이 아니므로 참여
    for as_ in ("participation", "not_participation"):
        assert cta_participation(el, dict(HAND, cta_unknown_destination_as=as_)) == (True, None)
    res = simulate(_in_place_page(), [bot()], HAND, FixedDice(_in_place_dice(0.9)))
    assert all(e["unknown"] is None for e in res.events)


def test_d1_bad_destination_message_lists_in_place():
    with pytest.raises(ValueError, match="in_place"):
        simulate(_dest_page("somewhere"), [bot()], HAND, FixedDice(_dest_dice()))


def test_d1_in_place_same_seed_same_bytes(params):
    import json

    from pipo.rng import RngDice

    bots = [bot({"T5": lv}, uid=f"b{i}") for i, lv in enumerate((1, 2, 3, 4, 5) * 4)]

    def dumps(seed: int) -> bytes:
        r = simulate(_in_place_page(), bots, params, RngDice(seed))
        rows = r.events + r.sessions
        return "\n".join(json.dumps(x, ensure_ascii=False, sort_keys=True) for x in rows).encode("utf-8")

    a = dumps(7)
    assert a == dumps(7)
    assert b'"detail": "in_place"' in a      # 이 집단에서 in_place 전환이 실제로 일어남


def test_d2_unscored_interest_start_equals_interest_level_3(params):
    # 결정 D2 개정 (2026-12-01): 미채점 = "모름" = INT 3단계
    assert params["m0_unscored"] == pytest.approx(0.5, abs=TOL)
    page = Page("m0", 1000, 812, (Element("deco", 0, "landing", "image", y_top_px=0),))
    lv = {ax: 3 for ax in AXES}
    unscored = Bot("u", lv, {ax: True for ax in AXES}, None)
    int3 = Bot("i3", lv, {ax: True for ax in AXES}, 3)
    res = simulate(page, [unscored, int3], params, FixedDice(r2()))
    m0 = {v["persona_uuid"]: v["M0"] for v in res.bot_values}
    assert m0["u"] == pytest.approx(0.5, abs=TOL) and m0["u"] == pytest.approx(m0["i3"], abs=TOL)
    first = next(e for e in res.events if e["persona_uuid"] == "u")
    assert first["M_after"] == pytest.approx(0.5, abs=TOL)


# ---- 결정 D4: 기본 전환 지표 = 제출 ----
def test_d4_summary_primary_metric_is_submit():
    from pipo.engine import summarize

    def sess(uid, end, clicked, submitted):
        return {"persona_uuid": uid, "end_type": end, "end_element_id": None, "end_axis": None,
                "clicked": clicked, "submitted": submitted, "exit_share": {}}

    ss = [sess("a", "convert_submit", True, True), sess("b", "exit_patience", True, False),
          sess("c", "deferred", False, False), sess("d", "unseen", False, False)]
    out = summarize(ss, {"a": {"in_target": True}, "b": {"in_target": True}, "c": {}, "d": {}})
    a = out["all"]
    assert a["primary_metric"] == "submit"
    assert a["primary_rate"] == a["submit_rate"] == pytest.approx(0.25, abs=TOL)
    # 클릭 = 참여 CTA를 누른 비율 (funnel 진입 포함). convert_click 끝은 0명이어도 0.5
    assert a["participation_click_rate"] == a["click_rate"] == pytest.approx(0.5, abs=TOL)
    assert a["end_counts"]["convert_click"] == 0
    assert out["in_target"]["primary_rate"] == pytest.approx(0.5, abs=TOL)
    assert out["out_target"]["primary_rate"] == 0.0 and out["out_target"]["primary_metric"] == "submit"
    empty = summarize([])["all"]
    assert empty["primary_metric"] == "submit" and empty["primary_rate"] is None
    assert empty["participation_click_rate"] is None


def test_summary_pass_partial_is_counted_but_not_a_conversion():
    """결말 일곱 가지. 수집 구간 통과는 따로 세고 전환율(submit_rate)에 넣지 않는다 (D11)."""
    from pipo.engine import END_TYPES, summarize
    from pipo.engine.ledger import END_ORDER

    assert len(END_TYPES) == 7 and set(END_TYPES) == set(END_ORDER) and "pass_partial" in END_TYPES

    def sess(uid, end, clicked, submitted):
        return {"persona_uuid": uid, "end_type": end, "end_element_id": None, "end_axis": None,
                "clicked": clicked, "submitted": submitted, "exit_share": {}}

    a = summarize([sess("a", "pass_partial", True, False), sess("b", "pass_partial", True, False),
                   sess("c", "deferred", False, False), sess("d", "convert_submit", True, True)])["all"]
    assert a["end_counts"]["pass_partial"] == 2 and sum(a["end_counts"].values()) == a["n"] == 4
    assert a["submit_rate"] == pytest.approx(0.25, abs=TOL) and a["click_rate"] == pytest.approx(0.75, abs=TOL)
