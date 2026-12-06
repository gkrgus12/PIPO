"""단계 -> 행동 값 (명세 3-2), 시작값 (3-3), 클릭 확률."""

from __future__ import annotations

import math
from typing import Callable, Mapping

from pipo.engine.types import AXES, Bot
from pipo.rng import DECISION_CODE

# 슬롯 세기: 슬롯 하나에 숫자 하나, 등급에 따라 직선 (엔진_패치노트.md D12). 전부 설계 가정·TBD
SLOT_STRENGTH_KEYS: tuple[str, ...] = (
    "k05",            # S05 문구 구체성 -> 클릭 기준 상승
    "k07", "a07",     # S07 확정성 보정 폭, T5가 그 감소를 덜어 주는 비율
    "k09",            # S09 최소 결제 -> M 감소 (× T6 배수)
    "k12",            # S12 사회적 증거 -> M 상승
    "k13", "k14", "k15", "k18", "k19", "k20",   # 인내 부담 단위 (단계 하나 = 1)
    "k16",            # S16 개인정보 수준 -> M 감소 (× T7 값)
    "k17",            # S17 외부·앱 전환 -> M 감소 (× T3 값)
    "k21",            # S21 가로 탐색 -> 목표 CTA를 볼 확률 감소
    "k22",            # S22 진행 안내 -> 참여 경로 인내 감소를 줄이는 비율
    "k23", "w23",     # S23 타인 의존 -> M 감소, T3 조절 폭 (0 = 조절 없음)
    "k24", "b24",     # S24 지급 지연 보정 폭, T5 최저 봇에게 남는 비율
    "k_urg",          # 긴급성(max(S10, S11)) 세기 (× urgency_drop)
)
UNIT_INTERVAL_KEYS: tuple[str, ...] = ("k07", "a07", "k21", "k22", "w23", "k24", "b24")   # 0~1이어야 보정·확률이 0~1
BASE_PARAM_KEYS: tuple[str, ...] = (
    "m0_by_interest", "m0_unscored", "p0", "r2_half_width",
    "t1_fail_prob", "op_difficulty_mult", "op_fail_patience_cost",
    "depth_unit", "t2_read_prob",
    "t3_unfamiliar_penalty", "t3_retry_prob",
    "t4_allowed_steps", "t4_fatigue_offset", "m_cap",
    "t5_click_threshold", "click_tau", "urgency_drop", "delta_rejudge",
    "t6_benefit_mult", "benefit_base_gain",
    "t7_field_penalty",
    "cta_unknown_destination_as",
) + SLOT_STRENGTH_KEYS
CTA_DESTINATION_MODES: tuple[str, ...] = ("participation", "not_participation")
DEPTH_KEY = {"pct": "t2_reach_depth_pct", "screens": "t2_reach_depth_screens"}


def required_param_keys(depth_unit: str) -> list[str]:
    if depth_unit not in DEPTH_KEY:
        raise ValueError(f"depth_unit은 pct 또는 screens: {depth_unit!r}")
    return list(BASE_PARAM_KEYS) + [DEPTH_KEY[depth_unit]]


def check_params(params: Mapping[str, object]) -> None:
    missing = [k for k in required_param_keys(str(params.get("depth_unit"))) if params.get(k) is None]
    if missing:
        raise ValueError(f"엔진 파라미터 값이 없음: {missing}")
    if params["cta_unknown_destination_as"] not in CTA_DESTINATION_MODES:
        raise ValueError(f"cta_unknown_destination_as는 {' | '.join(CTA_DESTINATION_MODES)}: "
                         f"{params['cta_unknown_destination_as']!r}")
    for k in SLOT_STRENGTH_KEYS:
        v = params[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
            raise ValueError(f"{k}는 0 이상의 수: {v!r}")
        if k in UNIT_INTERVAL_KEYS and v > 1:
            raise ValueError(f"{k}는 0~1 (보정값·확률이 0~1을 벗어남): {v!r}")


def slot_scale(level: float) -> float:
    """부담·특성 슬롯: (등급 - 1) / 4. 1단계 = 0, 5단계 = 1."""
    return (float(level) - 1.0) / 4.0


def slot_gap(level: float) -> float:
    """긍정 슬롯의 부족분: (5 - 등급) / 4. 5단계 = 0, 1단계 = 1."""
    return (5.0 - float(level)) / 4.0


def axis01(level_cont: float) -> float:
    """축 연속 단계(1~5)를 0~1로: (연속값 - 1) / 4."""
    return (float(level_cont) - 1.0) / 4.0


def interp(anchors: Mapping[int, float], level: float) -> float:
    """1·3·5 기준값 사이 직선 보간 (2·4단계 = 양옆 평균과 같음). 등급표(1~5 전부)도 같은 식."""
    keys = sorted(int(k) for k in anchors)
    vals = {int(k): float(v) for k, v in anchors.items()}
    if level <= keys[0]:
        return vals[keys[0]]
    if level >= keys[-1]:
        return vals[keys[-1]]
    for a, b in zip(keys, keys[1:]):
        if a <= level <= b:
            t = (level - a) / (b - a)
            return vals[a] + t * (vals[b] - vals[a])
    raise AssertionError("unreachable")


def continuous_level(bot: Bot, axis: str, half_width: float,
                     dice: Callable[[str, str, int], float]) -> tuple[float, float | None]:
    """R2: 단계 L을 [L-w, L+w] ∩ [1, 5] 안 균등한 연속 단계로. unscored 축은 3 고정, 주사위 없음."""
    if not bot.scored.get(axis, False):
        return 3.0, None
    L = float(bot.levels[axis])
    lo, hi = max(1.0, L - half_width), min(5.0, L + half_width)
    u = dice(bot.persona_uuid, axis, DECISION_CODE["R2"])
    return lo + (hi - lo) * u, u


def bot_levels(bot: Bot, params: Mapping[str, object],
               dice: Callable[[str, str, int], float]) -> dict[str, tuple[float, float | None]]:
    w = float(params["r2_half_width"])  # type: ignore[arg-type]
    return {ax: continuous_level(bot, ax, w, dice) for ax in AXES}


def start_m(bot: Bot, params: Mapping[str, object]) -> float:
    if bot.interest_level is None:
        return float(params["m0_unscored"])  # type: ignore[arg-type]
    return interp(params["m0_by_interest"], bot.interest_level)  # type: ignore[arg-type]


def sigmoid(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    z = math.exp(x)
    return z / (1.0 + z)


def log_sigmoid(x: float) -> float:
    """log(sigmoid(x)). 유한한 x에서 항상 유한 (sigmoid가 0으로 내려앉는 값에서도)."""
    if x >= 0:
        return -math.log1p(math.exp(-x))
    return x - math.log1p(math.exp(x))


def continue_prob(x_now: float, x_last: float) -> float:
    """D19 계속 확률 = min(1, q(지금) / q(마지막 판단 때)), q = sigmoid. x = (M - 클릭 기준 + 긴급성) / click_tau.

    비율을 로그로 계산해 0으로 나누는 경우가 없다. 떨어지지 않았으면(x_now >= x_last) 1.
    """
    if x_now >= x_last:
        return 1.0
    return min(1.0, math.exp(log_sigmoid(x_now) - log_sigmoid(x_last)))
