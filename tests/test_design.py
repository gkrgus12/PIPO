"""혜택으로 오르는 의향은 남은 여유에 비례 (디자인_판단기준.md 4-4에서 정한 형태. 24슬롯 엔진에서는 식에 고정).

2026-12-03: 이 파일에 있던 readability·defects·cta_ident 등급 테스트와 타임세일 시연 3종 순서 검사는
엔진이 등급 6종을 버리면서(엔진_패치노트.md D1) 통합 담당 확인을 받고 삭제했다. 목록은 엔진_패치노트.md 7-5.
"""

from __future__ import annotations

import pytest

from pipo.engine import AXES, Bot, Element, Grade, Page, simulate
from pipo.rng import DECISION_CODE as C
from pipo.rng import FixedDice

TOL = 1e-9


def bot3() -> Bot:
    return Bot("b0", {ax: 3 for ax in AXES}, {ax: True for ax in AXES}, interest_level=3)


def r2_mid() -> dict:
    return {(ax, C["R2"]): 0.5 for ax in AXES}


def test_benefit_gain_uses_remaining_headroom(params):
    """혜택 ΔM = base × S06 등급 × T6 배수 × (1 - M): 남은 여유에 비례해서 혜택 하나로 상한에 붙지 않는다.

    (이전 test_benefit_headroom을 24슬롯 식으로 옮김. linear 형태와 benefit_gain_form 키는 없어짐)
    """
    el = Element("b", 0, "landing", "benefit", y_top_px=0, grades={"benefit_value": Grade(5, "S06-5A")})
    page = Page("p", 1000, 812, (el,))
    res = simulate(page, [bot3()], params, FixedDice(r2_mid(), default=0.99))
    e = next(x for x in res.events if x["step"] == "3_intent")
    assert e["dM"] == pytest.approx(params["benefit_base_gain"] * 5 * 1.0 * (1.0 - 0.5), abs=TOL)       # 0.25
    assert e["M_after"] < 1.0
