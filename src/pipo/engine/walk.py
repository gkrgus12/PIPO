"""요소 순회 (엔진 v1.2 = 24슬롯 + D19 + D20. 식과 결정은 docs/design/엔진_패치노트.md D1~D16 + 구현 기록, D19 = 10절, D20 = 11절). 순수 계산.

요소 하나마다 ① 보이나 -> ② 조작되나 -> ③ 의향 M -> ④ 인내 P -> ⑤ 결정 (③ -> ④ 순서 고정).
등급은 24슬롯(pipo.slots가 slot_rulebook_v1.csv로 매긴 것)만 읽는다. 슬롯 하나에 세기 k 하나:
  부담·특성 슬롯 효과 = k × (등급 - 1)/4,  긍정 슬롯 부족분 = k × (5 - 등급)/4.
1단계·등급 없음(없음·N/A·null)은 효과도 이벤트도 없다. null을 3단계로 가정하지 않는다 (미확인 슬롯 목록만 남김).

① 보이나 (T2): 요소 위치(화면 수) <= 도달 깊이. 떠 있는(sticky) CTA는 항상 보임.
   S04는 계산에 안 씀 (1_see 이벤트와 실행 정보에 등급만 남김). S21: 떠 있지 않은 목표 CTA를 볼 확률 × (1 - k21 × (g - 1)/4),
   봇마다 주사위 한 번. S08: 혜택 요소(S06)에 같이 붙은 등급이 4~5면 도달 시, 3이면 읽은 봇만, 1~2면 M을 올리지 않음.
② 조작 (T1, 재시도 T3): 실패 확률 = T1 값 × 배수(S01·S02·S03 중 최저 등급, 1·3·5 = 2.0·1.0·0.5 사이 직선, 다 없으면 1.0).
   대상: landing 참여 CTA, funnel의 cta·auth·app_install.
③ 의향 M: 혜택 ΔM = base × g06 × c(S07, T5) × d(S24, T5) × T6 배수 × (1 - M). 같은 혜택은 한 번.
   사회적 증거 S12 ΔM = k12 × (g - 1)/4 × (1 - M) (여러 요소면 지금까지 본 최고 등급까지의 증가분만).
   부담은 슬롯마다 봇 한 명에게 한 번: S09(T6)·S17(T3)·S23(T3 약하게) = 참여를 결정할 때(첫 목표 CTA 판정 직전),
   S16(T7) = 참여 경로에서 개인정보 등급을 정한 칸(가장 민감한 종류)이 있는 첫 요소 (D20). 그런 요소를 모르면 입력 칸이 있는 첫 요소.
④ 인내 P (T4): ΔP = -단위 × (1/허용 단계) × (t4_fatigue_offset - min(M, m_cap)).
   S20 = 들어올 때 한 번. S13 = (g - 1) × k13 단위를 참여 단계 수로 나눠 단계 진입마다. S14·S18 = 입력 칸·과제 요소,
   S15 = 인증 요소, S19 = 유의사항을 읽은 봇만. 기준 요소가 없으면 참여 경로에 들어서는 순간(목표 CTA 클릭 직후) 한 번.
   S22: 참여 경로의 슬롯 인내 감소에 (1 - k22 × (g - 1)/4). funnel 요소의 S22 중 최고 등급 하나.
⑤ 결정 (T5): 클릭 확률 = sigmoid((M - 클릭 기준 + 긴급성) / click_tau).
   긴급성 = k_urg × (max(S10, S11) - 1)/4 × urgency_drop(T5). 클릭 기준 += k05 × (5 - g05)/4 × (0.5 + 0.5 × t2n).
   D19 (참여 절차 안에서 다시 판단): funnel의 넘어가는 버튼(참여 CTA, 목적지가 external·same_page가 아님)을 만났을 때
   M이 마지막 판단 때보다 낮으면 계속 확률 = min(1, q(지금 M) / q(마지막 판단 때의 M)), q = 위 클릭 확률 식 (그 버튼의
   클릭 기준·긴급성). 계속하지 않으면 exit_intent (규칙 E5-REJUDGE-M), 계속하면 마지막 판단 때의 M을 지금 M으로 갱신.
   M이 같거나 높으면 아무 일도 없다 (이벤트·주사위 없음).
   D20 (전환으로 기록하기 직전의 판단): 전환(제출·클릭)·수집 구간 통과로 기록하기 직전에 같은 조건·같은 식으로 한 번.
   버튼이 없으므로 클릭 기준은 T5 기준값 그대로(S05 보정 없음). 계속하지 않으면 exit_intent (규칙 E5-REJUDGE-END),
   종료 위치는 참여 절차의 마지막 요소 (걷지 않았으면 @page).

CTA 목적지 (결정 D1, 2026-11-29): funnel_step_<n> = 참여 CTA(누르면 funnel 진입), in_place = 참여 CTA(그 자리에서 끝),
external·same_page = 참여 아님(②·⑤ 없이 지나감), unknown·없음 = cta_unknown_destination_as.

결말 일곱 가지 (END_TYPES). 경로가 중간까지만 수집된 페이지(Page.path_complete = False)에서 수집된 끝까지 지나가면
pass_partial (전환으로 세지 않음: submitted = False).
페이지 상태가 blocked면 돌리지 않고 상태만 돌려준다 (SimResult.status). capture_failed면 PageStatusError.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Mapping

from pipo.engine.ledger import exit_share
from pipo.engine.model import (axis01, bot_levels, check_params, continue_prob, interp, sigmoid, slot_gap,
                               slot_scale, start_m)
from pipo.engine.types import SLOT_ID, Bot, Element, Grade, Page
from pipo.rng import DECISION_CODE

Dice = Callable[[str, str, int], float]

PARTICIPATION_PREFIX = "funnel_step_"                      # 요소 사실 v1 destination 값 (스키마 문자열)
IN_PLACE = "in_place"                                      # 참여 CTA, 그 자리에서 참여 완료 (funnel 진입 없음)
NOT_PARTICIPATION = frozenset({"external", "same_page"})
PAGE_ELEMENT = "@page"                                     # 페이지 전체에 붙는 이벤트·페이지 슬롯 등급의 element_id
UNKNOWN_DESTINATION = frozenset({"unknown"})              # None(키 없음)도 모름
OP_KINDS = frozenset({"cta", "auth", "app_install"})      # ② 조작 판정 대상 = S01~S03 평가 대상
TASK_KINDS = frozenset({"roulette", "mission", "quiz"})   # S18 과제 요소
NOTICE_KINDS = frozenset({"notice", "terms"})             # S19 유의사항 요소
# 참여 경로에서 겪는 슬롯 (랜딩에서 떠난 봇에게는 적용되지 않음)
PATH_SLOT_NOS: tuple[str, ...] = ("S13", "S14", "S15", "S16", "S18", "S19")

END_TYPES: tuple[str, ...] = (
    "convert_click",    # 전환(클릭): 참여 단계가 원래 없는 페이지의 CTA 클릭, 또는 in_place CTA 클릭
    "convert_submit",   # 전환(제출): 끝까지 수집된 funnel의 마지막 단계 통과
    "pass_partial",     # 수집 구간 통과: 경로가 중간까지만 수집된 페이지에서 수집된 끝까지 통과. 전환 아님
    "exit_intent",      # 이탈(의향): M <= 0, 또는 참여 절차 안에서 다시 판단해 계속하지 않음 (D19)
    "exit_patience",    # 이탈(인내): P <= 0
    "unseen",           # 못 봄: CTA 판정 없이 끝났고 못 본 목표 CTA가 있음
    "deferred",         # 미룸: 끝까지 지나갔는데 누르지 않음
)


class PageStatusError(ValueError):
    """capture_failed 페이지: 실행 거부."""


@dataclass
class SimResult:
    events: list[dict]
    sessions: list[dict]
    bot_values: list[dict]
    status: str = "ok"                                  # ok | blocked (blocked면 위 세 목록은 비어 있음)
    info: dict = field(default_factory=dict)            # depth_unit, 미확인 슬롯, 페이지 상태·사유, S04 등급


@dataclass
class _Values:
    fail: float
    depth: float
    read: float
    t3_penalty: float       # t3_unfamiliar_penalty (S17에서 T3 축 값)
    retry: float
    allowed: float
    theta: float
    urgency_drop: float
    benefit_mult: float
    t7_penalty: float       # t7_field_penalty (S16에서 T7 축 값)
    t2n: float
    t3n: float
    t5n: float


@dataclass
class _State:
    M: float
    P: float
    seq: int = 0
    last_axis_M: str | None = None
    last_axis_P: str | None = None
    judged: int = 0
    M_last_judge: float | None = None
    last_judged_cta: str | None = None
    urgency_level: int = 1
    urgency_rule: str | None = None
    social_level: int = 1
    seen_steps: set = field(default_factory=set)
    applied: set = field(default_factory=set)          # 이미 적용한 슬롯 번호 (슬롯마다 봇 한 명에게 한 번)
    read_landing_notice: bool = False
    hscroll_u: float | None = None
    hscroll_missed: list = field(default_factory=list)
    cta_op_failed: list = field(default_factory=list)
    sticky_ready: list = field(default_factory=list)   # 위치를 지났고 조작에 성공한 sticky CTA


def _depth_anchors(page: Page, params: Mapping[str, object]) -> dict[int, float]:
    unit = params["depth_unit"]
    if unit == "pct":
        raw = params["t2_reach_depth_pct"]
    else:
        raw = params["t2_reach_depth_screens"]
    end = 100.0 if unit == "pct" else page.page_height_px / page.viewport_h
    return {int(k): (end if v == "end" else float(v)) for k, v in raw.items()}  # type: ignore[union-attr]


def depth_px(page: Page, depth: float, unit: str) -> float:
    """도달 깊이를 px로: pct면 페이지 높이 × %, screens면 화면 수 × viewport_h."""
    if unit == "pct":
        return depth / 100.0 * page.page_height_px
    return depth * page.viewport_h


def cta_participation(el: Element, params: Mapping[str, object]) -> tuple[bool, str | None]:
    """landing CTA가 참여 CTA인가 (결정 D1). 반환 (참여 여부, 모름 표시 "destination" 또는 None)."""
    dest = el.destination
    if dest is not None and (dest.startswith(PARTICIPATION_PREFIX) or dest == IN_PLACE):
        return True, None
    if dest in NOT_PARTICIPATION:
        return False, None
    if dest is None or dest in UNKNOWN_DESTINATION:
        return params["cta_unknown_destination_as"] == "participation", "destination"
    raise ValueError(f"{el.element_id}: 모르는 destination {dest!r} "
                     "(funnel_step_<n> | in_place | external | same_page | unknown | null)")


def _position(page: Page, el: Element, unit: str) -> float | None:
    if el.y_top_px is None:
        return None
    if unit == "pct":
        return el.y_top_px / page.page_height_px * 100.0
    return el.y_top_px / page.viewport_h


def _values(page: Page, params: Mapping[str, object], lv: Mapping[str, tuple[float, float | None]]) -> _Values:
    L = {ax: v[0] for ax, v in lv.items()}
    g = params.__getitem__
    return _Values(
        fail=interp(g("t1_fail_prob"), L["T1"]),
        depth=interp(_depth_anchors(page, params), L["T2"]),
        read=interp(g("t2_read_prob"), L["T2"]),
        t3_penalty=interp(g("t3_unfamiliar_penalty"), L["T3"]),
        retry=interp(g("t3_retry_prob"), L["T3"]),
        allowed=interp(g("t4_allowed_steps"), L["T4"]),
        theta=interp(g("t5_click_threshold"), L["T5"]),
        urgency_drop=interp(g("urgency_drop"), L["T5"]),
        benefit_mult=interp(g("t6_benefit_mult"), L["T6"]),
        t7_penalty=interp(g("t7_field_penalty"), L["T7"]),
        t2n=axis01(L["T2"]),
        t3n=axis01(L["T3"]),
        t5n=axis01(L["T5"]),
    )


def _step_anchors(page: Page) -> dict[str, object]:
    """funnel 단계 진입을 맡는 요소: 그 단계에서 처음 나오는 조작·입력 요소, 없으면 첫 요소.

    단계 안의 장식 요소가 단계 비용을 가져가지 않게 함 (마찰 없는 요소 무변화).
    step_no가 없는 funnel 요소는 그 요소 하나가 한 단계.
    """
    groups: dict[object, list[Element]] = {}
    for el in page.funnel():
        groups.setdefault(el.step_no if el.step_no is not None else ("el", el.element_id), []).append(el)
    out: dict[str, object] = {}
    for key, els in groups.items():
        anchor = next((e for e in els if e.interactive or e.fields), els[0])
        out[anchor.element_id] = key
    return out


@dataclass(frozen=True)
class _Plan:
    """페이지에서만 정해지는 것 (봇·주사위와 무관). simulate가 한 번 만든다."""
    landing: tuple[Element, ...]
    funnel: tuple[Element, ...]
    step_anchor: Mapping[str, object]
    n_steps: int
    part: Mapping[str, tuple[bool, str | None]]     # landing CTA마다 (참여 여부, 모름 표시)
    anchor: Mapping[str, str | None]                # 슬롯 번호 -> 그 부담을 겪는 funnel 요소 id (없으면 None)
    funnel_notices: frozenset
    has_landing_notice: bool
    relief: Grade | None                            # funnel 요소의 S22 중 최고 등급
    hscroll_targets: frozenset                      # S21 적용 대상: 떠 있지 않은 landing 참여 CTA


def _first(els, pred) -> str | None:
    return next((e.element_id for e in els if pred(e)), None)


def make_plan(page: Page, params: Mapping[str, object]) -> _Plan:
    landing, funnel = tuple(page.landing()), tuple(page.funnel())
    step_anchor = _step_anchors(page)
    part = {e.element_id: cta_participation(e, params) for e in landing if e.is_cta}
    relief = None
    for e in funnel:
        g = e.grades.get("progress_guide")
        if g is not None and (relief is None or g.level > relief.level):
            relief = g
    return _Plan(
        landing=landing, funnel=funnel, step_anchor=step_anchor, n_steps=len(set(step_anchor.values())), part=part,
        anchor={
            "S14": _first(funnel, lambda e: bool(e.fields) and e.kind != "auth"),
            "S15": _first(funnel, lambda e: e.kind == "auth"),
            # D20: 개인정보 등급을 정한 칸이 있는 첫 요소 (걷는 순서). 참여 절차에 그런 요소가 없거나 모르면 입력 칸이 있는 첫 요소
            "S16": (_first(funnel, lambda e: e.element_id in page.privacy_elements)
                    or _first(funnel, lambda e: bool(e.fields))),
            "S18": _first(funnel, lambda e: e.kind in TASK_KINDS),
        },
        funnel_notices=frozenset(e.element_id for e in funnel if e.kind in NOTICE_KINDS),
        has_landing_notice=any(e.kind in NOTICE_KINDS for e in landing),
        relief=relief,
        hscroll_targets=frozenset(e.element_id for e in landing if e.is_cta and not e.sticky and part[e.element_id][0]),
    )


class _BotRun:
    def __init__(self, page: Page, bot: Bot, params: Mapping[str, object], dice: Dice, plan: _Plan) -> None:
        self.page, self.bot, self.p, self.dice, self.plan = page, bot, params, dice, plan
        self.unit = str(params["depth_unit"])
        self.lv = bot_levels(bot, params, dice)
        self.x = _values(page, params, self.lv)
        self.s = _State(M=start_m(bot, params), P=float(params["p0"]))  # type: ignore[arg-type]
        self.events: list[dict] = []
        self.seen_benefits: set[str] = set()
        self.part = plan.part
        self.in_funnel = False      # funnel을 실제로 지나가는 중인가 (S22 완화는 이때만)

    # ---- 기록 ----
    def emit(self, step: str, el: Element | None, outcome: str, *, dM: float = 0.0, dP: float = 0.0,
             axis: str | None = None, u: float | None = None, p: float | None = None,
             rule_id: str | None = None, grade_rule_id: str | None = None, phase: str | None = None,
             detail: str | None = None, element_id: str | None = None, unknown: str | None = None,
             participation: bool | None = None) -> None:
        s = self.s
        s.M += dM
        s.P += dP
        if dM < 0 and axis:
            s.last_axis_M = axis
        if dP < 0 and axis:
            s.last_axis_P = axis
        self.events.append({
            "persona_uuid": self.bot.persona_uuid,
            "seq": s.seq,
            "phase": phase if phase is not None else (el.phase if el else None),
            "element_id": el.element_id if el else element_id,
            "step": step,
            "outcome": outcome,
            "dM": dM,
            "dP": dP,
            "M_after": s.M,
            "P_after": s.P,
            "axis": axis,
            "u": u,
            "p": p,
            "rule_id": rule_id,              # 엔진 규칙. 슬롯 효과는 E<단계>-S<번호> (E3-S16, E4-S13 ...)
            "grade_rule_id": grade_rule_id,  # 그 등급을 만든 슬롯 규칙표 규칙 (S16-4 ...). 여러 개면 ; 로 이음
            "detail": detail,
            "unknown": unknown,     # 모름(null) 사실을 파라미터로 가정한 항목: destination
            "participation": participation,   # landing CTA 판정 이벤트만: 참여 CTA면 True, 아니면 False
        })
        s.seq += 1

    def page_el(self, element_id: str | None) -> Element:
        return next(e for e in self.plan.landing if e.element_id == element_id)

    def roll(self, key: str, code: str) -> float:
        return self.dice(self.bot.persona_uuid, key, DECISION_CODE[code])

    def slot(self, no: str) -> Grade | None:
        """아직 적용하지 않았고 효과가 있는(2단계 이상) 페이지 슬롯 등급. 없으면 None."""
        if no in self.s.applied:
            return None
        g = self.page.grades.get(SLOT_ID[no])
        return g if g is not None and g.level > 1 else None

    # ---- 슬롯 효과 ----
    def intent_burden(self, no: str, el: Element | None, phase: str) -> None:
        """③ 의향 부담 (S09·S16·S17·S23). 슬롯마다 한 번."""
        g = self.slot(no)
        if g is None:
            return
        x, p = self.x, self.p
        sc = slot_scale(g.level)
        axis: str | None
        if no == "S09":
            d, axis = float(p["k09"]) * sc * x.benefit_mult, "T6"  # type: ignore[arg-type]
        elif no == "S16":
            d, axis = float(p["k16"]) * sc * x.t7_penalty, "T7"  # type: ignore[arg-type]
        elif no == "S17":
            d, axis = float(p["k17"]) * sc * x.t3_penalty, "T3"  # type: ignore[arg-type]
        else:
            w = float(p["w23"])  # type: ignore[arg-type]
            d, axis = float(p["k23"]) * sc * (1.0 - w * x.t3n), ("T3" if w > 0 else None)  # type: ignore[arg-type]
        self.s.applied.add(no)
        self.emit("3_intent", el, SLOT_ID[no], dM=-d, axis=axis, rule_id=f"E3-{no}", grade_rule_id=g.rule_id,
                  detail=f"{no}={g.level}", phase=phase, element_id=None if el else PAGE_ELEMENT)

    def patience(self, no: str, units: float, g: Grade, el: Element | None, phase: str, *, relief: bool,
                 step: str = "4_patience", mark: bool = True) -> None:
        """④ 인내 감소 한 건. units = 부담 단위 (단계 하나 = 1)."""
        s, x, p = self.s, self.x, self.p
        m_eff = min(s.M, float(p["m_cap"]))  # type: ignore[arg-type]
        d = -units * (1.0 / x.allowed) * (float(p["t4_fatigue_offset"]) - m_eff)  # type: ignore[arg-type]
        detail = f"{no}={g.level};units={units:.12g}"
        rule = g.rule_id
        rg = self.plan.relief
        if relief and self.in_funnel and rg is not None and rg.level > 1:
            d *= 1.0 - float(p["k22"]) * slot_scale(rg.level)  # type: ignore[arg-type]
            detail += f";S22={rg.level}"
            rule = f"{rule};{rg.rule_id}"
        if mark:
            s.applied.add(no)
        self.emit(step, el, SLOT_ID[no], dP=d, axis="T4", rule_id=f"E{step[0]}-{no}", grade_rule_id=rule,
                  detail=detail, phase=phase, element_id=None if el else PAGE_ELEMENT)

    def unit_burden(self, no: str, el: Element | None, phase: str) -> None:
        """S14·S15·S18·S19: k × (등급 - 1)/4 단위. 슬롯마다 한 번."""
        g = self.slot(no)
        if g is not None:
            self.patience(no, float(self.p["k" + no[1:]]) * slot_scale(g.level), g, el, phase, relief=True)  # type: ignore[arg-type]

    def enter_path(self) -> None:
        """참여 경로에 들어서는 순간 (목표 CTA 클릭 직후). 기준 요소가 없는 경로 슬롯을 한 번씩 적용.

        funnel을 지나가지 않는 경우(in_place, funnel 없음)는 기준 요소를 만날 일이 없으므로 전부 여기서.
        """
        plan = self.plan
        walk = self.in_funnel
        if not (walk and plan.anchor["S16"]):
            self.intent_burden("S16", None, "funnel")
        g13 = self.slot("S13")
        if g13 is not None and not (walk and plan.n_steps > 0):
            self.patience("S13", float(self.p["k13"]) * (g13.level - 1), g13, None, "funnel", relief=True)  # type: ignore[arg-type]
        for no in ("S14", "S15", "S18"):
            if not (walk and plan.anchor[no]):
                self.unit_burden(no, None, "funnel")
        if not (walk and plan.funnel_notices):
            # 유의사항 요소가 funnel에 없음: 랜딩에 있으면 거기서 읽은 봇만, 어디에도 없으면 모두
            if self.s.read_landing_notice or not plan.has_landing_notice:
                self.unit_burden("S19", None, "funnel")

    # ---- 판정 ----
    def click_terms(self, cta: Element | None) -> tuple[float, float, list[str]]:
        """클릭 식의 (클릭 기준, 긴급성, 근거 규칙) — 그 버튼에서의 값. 처음 클릭과 D19 다시 판단이 같이 씀.

        cta가 None이면 버튼 없는 자리(D20 끝의 판단): 클릭 기준은 T5 기준값 그대로 (S05 보정 없음).
        """
        s, x, p = self.s, self.x, self.p
        urg = float(p["k_urg"]) * slot_scale(s.urgency_level) * x.urgency_drop  # type: ignore[arg-type]
        theta = x.theta
        rules = [s.urgency_rule] if s.urgency_level > 1 and s.urgency_rule else []
        g05 = cta.grades.get("cta_clarity") if cta is not None else None
        if g05 is not None and g05.level < 5:
            theta += float(p["k05"]) * slot_gap(g05.level) * (0.5 + 0.5 * x.t2n)  # type: ignore[arg-type]
            rules.append(g05.rule_id)
        return theta, urg, rules

    def rejudge(self, cta: Element | None, *, end_el: str | None = None, end_phase: str | None = None) -> bool:
        """D19: 참여 절차 안의 넘어가는 버튼에서, M이 마지막 판단 때보다 낮으면 계속할지 다시 판단. 반환 = 계속하나.

        계속 확률 = min(1, q(지금 M) / q(마지막 판단 때의 M)). 새 숫자 없음 (처음 클릭의 식 q를 그대로 씀).
        M이 같거나 높으면 아무 일도 없다 (이벤트·주사위 없음, 마지막 판단 때의 M도 그대로).
        D20: cta가 None이면 전환으로 기록하기 직전의 판단 (버튼 없음). end_el = 종료 위치 (마지막 요소 또는 @page).
        """
        s = self.s
        if s.M_last_judge is None or not s.M < s.M_last_judge:
            return True
        theta, urg, rules = self.click_terms(cta)
        tau = float(self.p["click_tau"])  # type: ignore[arg-type]
        prob = continue_prob((s.M - theta + urg) / tau, (s.M_last_judge - theta + urg) / tau)
        if cta is None:
            u = self.roll(str(end_el), "REJUDGE_END")
            go = u < prob
            self.emit("5_decide", None, "continue" if go else "exit_intent", axis=s.last_axis_M, u=u, p=prob,
                      rule_id="E5-REJUDGE-END", grade_rule_id=";".join(rules) or None, phase=end_phase,
                      element_id=end_el)
            if go:
                s.M_last_judge = s.M
            return go
        u = self.roll(cta.element_id, "REJUDGE")
        go = u < prob
        self.emit("5_decide", cta, "continue" if go else "exit_intent", axis=s.last_axis_M, u=u, p=prob,
                  rule_id="E5-REJUDGE-M", grade_rule_id=";".join(rules) or None)
        if go:
            s.M_last_judge = s.M            # 같은 하락분으로 두 번 걸러지지 않게
        return go

    def judge_click(self, cta: Element, key: str, *, force_event: bool) -> bool:
        s, p = self.s, self.p
        unk = self.part[cta.element_id][1]
        if s.judged > 0 and s.M < s.M_last_judge + float(p["delta_rejudge"]):  # type: ignore[operator]
            if force_event:
                self.emit("5_decide", cta, "no_rejudge", rule_id="E5-REJUDGE", detail=key, unknown=unk,
                          participation=True)
            return False
        theta, urg, rules = self.click_terms(cta)
        prob = sigmoid((s.M - theta + urg) / float(p["click_tau"]))  # type: ignore[arg-type]
        u = self.roll(key, "CLICK")
        s.judged += 1
        s.M_last_judge = s.M
        s.last_judged_cta = cta.element_id
        clicked = u < prob
        self.emit("5_decide", cta, "click" if clicked else "no_click", axis="T5", u=u, p=prob,
                  rule_id="E5-CLICK", grade_rule_id=";".join(rules) or None, detail=key, unknown=unk,
                  participation=True)
        return clicked

    def gauge_exit(self, el: Element | None, phase: str | None = None) -> str | None:
        s = self.s
        kw: dict = {} if el is not None else {"phase": phase, "element_id": PAGE_ELEMENT}
        if s.M <= 0:
            self.emit("5_decide", el, "exit_intent", axis=s.last_axis_M, rule_id="E5-EXIT-M", **kw)
            return "exit_intent"
        if s.P <= 0:
            self.emit("5_decide", el, "exit_patience", axis=s.last_axis_P, rule_id="E5-EXIT-P", **kw)
            return "exit_patience"
        return None

    def see(self, el: Element, phase: str) -> bool:
        """① 보이나. S04 등급은 계산에 쓰지 않고 이벤트에만 남긴다."""
        s, x, p = self.s, self.x, self.p
        g04 = el.grades.get("cta_access")
        note: dict = dict(grade_rule_id=g04.rule_id, detail=f"S04={g04.level}") if g04 is not None else {}
        if phase != "landing":
            self.emit("1_see", el, "seen", rule_id="E1-FUNNEL", **note)
            return True
        pos = _position(self.page, el, self.unit)
        if el.sticky:
            seen, rule = True, "E1-STICKY"
        elif pos is None:
            seen, rule = True, "E1-NOPOS"
        else:
            seen, rule = pos <= x.depth, "E1-DEPTH"
        self.emit("1_see", el, "seen" if seen else "unseen", axis="T2" if rule == "E1-DEPTH" else None,
                  rule_id=rule, **note)
        if not seen:
            return False
        g21 = self.page.grades.get("horizontal_friction")
        if g21 is not None and g21.level > 1 and el.element_id in self.plan.hscroll_targets:
            # S21: 가로 이동이 필요한 목표 CTA. 봇마다 주사위 한 번 (슬롯은 봇 한 명에게 한 번)
            if s.hscroll_u is None:
                s.hscroll_u = self.roll(PAGE_ELEMENT, "HSCROLL")
            p_see = 1.0 - float(p["k21"]) * slot_scale(g21.level)  # type: ignore[arg-type]
            ok = s.hscroll_u < p_see
            self.emit("1_see", el, "seen" if ok else "unseen", u=s.hscroll_u, p=p_see, rule_id="E1-S21",
                      grade_rule_id=g21.rule_id, detail=f"S21={g21.level}")
            if not ok:
                s.hscroll_missed.append(el.element_id)
                return False
        return True

    def process(self, el: Element, phase: str) -> tuple[str | None, bool, float]:
        """요소 하나. 반환 (끝 종류 또는 None, 봤는가, 이 요소의 dM 합)."""
        s, x, p, plan = self.s, self.x, self.p, self.plan
        M_before = s.M
        # ① 보이나
        if not self.see(el, phase):
            return None, False, 0.0
        read: bool | None = None
        if el.is_text:
            u = self.roll(el.element_id, "READ")
            read = u < x.read
            self.emit("1_read", el, "read" if read else "skip", axis="T2", u=u, p=x.read, rule_id="E1-READ")
            if read and phase == "landing" and el.kind in NOTICE_KINDS:
                s.read_landing_notice = True

        # ② 조작되나 (S01·S02·S03 중 최저 등급. landing은 참여 CTA만, funnel은 cta·auth·app_install)
        part = self.part.get(el.element_id) if phase == "landing" else None
        op_failed = False
        if phase == "landing":
            op_target = el.interactive and el.is_cta and part is not None and part[0]
        else:
            op_target = el.interactive and el.kind in OP_KINDS
        if op_target:
            low = min((g for g in (el.grades.get(k) for k in ("cta_size", "cta_contrast", "cta_font_size"))
                       if g is not None), key=lambda g: g.level, default=None)
            mult = interp(p["op_difficulty_mult"], low.level) if low is not None else 1.0  # type: ignore[arg-type]
            op_rule = low.rule_id if low is not None else None
            pf = min(1.0, x.fail * mult)
            u = self.roll(el.element_id, "OP")
            failed = u < pf
            self.emit("2_op", el, "fail" if failed else "ok", axis="T1", u=u, p=pf,
                      rule_id="E2-OP", grade_rule_id=op_rule)
            if failed:
                ur = self.roll(el.element_id, "RETRY")
                retry = ur < x.retry
                self.emit("2_retry", el, "retry" if retry else "give_up", axis="T3", u=ur, p=x.retry,
                          rule_id="E2-RETRY")
                if retry:
                    u2 = self.roll(el.element_id + "#2", "OP")
                    failed = u2 < pf
                    self.emit("2_op", el, "fail" if failed else "ok", axis="T1", u=u2, p=pf,
                              rule_id="E2-OP-2ND", grade_rule_id=op_rule)
                if failed:
                    op_failed = True
                    self.emit("2_op", el, "fail_cost", dP=-float(p["op_fail_patience_cost"]), axis="T1",  # type: ignore[arg-type]
                              rule_id="E2-FAILCOST")

        # ③ 의향: 혜택 (S06 × S07 보정 × S24 보정). 같은 요소의 S08이 알게 되는 시점을 정함
        g06 = el.grades.get("benefit_value")
        if g06 is not None:
            g08 = el.grades.get("benefit_disclosure")
            hidden = False
            if g08 is not None and g08.level <= 2:
                hidden = True                           # 신청 뒤·다른 화면: M을 올리지 않음
            elif g08 is not None and g08.level == 3:
                if read is None:                        # 글 요소가 아니면 여기서 읽기 판정
                    u = self.roll(el.element_id, "READ")
                    read = u < x.read
                    self.emit("1_read", el, "read" if read else "skip", axis="T2", u=u, p=x.read, rule_id="E1-READ")
                hidden = not read                       # 접힌 곳: 읽은 봇만
            if hidden and g08 is not None:
                self.emit("3_intent", el, "benefit_hidden", axis="T2" if g08.level == 3 else None,
                          rule_id="E3-S08-HIDDEN", grade_rule_id=g08.rule_id, detail=f"S08={g08.level}")
            elif el.benefit_key is not None and el.benefit_key in self.seen_benefits:
                self.emit("3_intent", el, "benefit_repeat", axis="T6", rule_id="E3-BENEFIT-REPEAT",
                          grade_rule_id=g06.rule_id)
            else:
                if el.benefit_key is not None:
                    self.seen_benefits.add(el.benefit_key)
                rules, c, dl = [g06.rule_id], 1.0, 1.0
                g07, g24 = el.grades.get("benefit_certainty"), el.grades.get("reward_delay")
                if g07 is not None:
                    c = 1.0 - float(p["k07"]) * slot_gap(g07.level) * (1.0 - float(p["a07"]) * x.t5n)  # type: ignore[arg-type]
                    rules.append(g07.rule_id)
                if g24 is not None:
                    b = float(p["b24"])  # type: ignore[arg-type]
                    dl = 1.0 - float(p["k24"]) * slot_scale(g24.level) * (b + (1.0 - b) * x.t5n)  # type: ignore[arg-type]
                    rules.append(g24.rule_id)
                d = float(p["benefit_base_gain"]) * g06.level * c * dl * x.benefit_mult * max(0.0, 1.0 - s.M)  # type: ignore[arg-type]
                self.emit("3_intent", el, "benefit", dM=d, axis="T6", rule_id="E3-BENEFIT",
                          grade_rule_id=";".join(rules), detail=f"S06={g06.level};c={c:.6g};d={dl:.6g}")
        g12 = el.grades.get("social_proof")
        if g12 is not None and g12.level > s.social_level:
            d = float(p["k12"]) * (g12.level - s.social_level) / 4.0 * max(0.0, 1.0 - s.M)  # type: ignore[arg-type]
            s.social_level = g12.level
            self.emit("3_intent", el, "social_proof", dM=d, rule_id="E3-S12", grade_rule_id=g12.rule_id,
                      detail=f"S12={g12.level}")
        for sid in ("time_urgency", "quantity_scarcity"):          # 둘 중 높은 등급 하나만 (⑤에서 씀)
            g = el.grades.get(sid)
            if g is not None and g.level > s.urgency_level:
                s.urgency_level, s.urgency_rule = g.level, g.rule_id
        if phase == "funnel" and el.element_id == plan.anchor["S16"]:
            self.intent_burden("S16", el, phase)

        # ④ 인내 (③에서 바뀐 M으로). 참여 경로에서만
        if phase == "funnel":
            if el.element_id in plan.step_anchor:
                step_key = plan.step_anchor[el.element_id]
                if step_key not in s.seen_steps:
                    s.seen_steps.add(step_key)
                    g13 = self.page.grades.get("funnel_steps")
                    if g13 is not None and g13.level > 1:
                        # 전체 (등급 - 1) × k13 단위를 단계 수로 나눠 단계 진입마다 (합 = 전체)
                        self.patience("S13", float(p["k13"]) * (g13.level - 1) / plan.n_steps, g13, el, phase,  # type: ignore[arg-type]
                                      relief=True, mark=False)
            for no in ("S14", "S15", "S18"):
                if el.element_id == plan.anchor[no]:
                    self.unit_burden(no, el, phase)
            if read and el.element_id in plan.funnel_notices:
                self.unit_burden("S19", el, phase)

        # ⑤ 결정
        end = self.gauge_exit(el)
        if end:
            return end, True, s.M - M_before
        if phase == "landing" and el.is_cta:
            is_part, unk = self.part[el.element_id]
            if not is_part:
                # 참여 아닌 CTA (매장 찾기·설문 등 다른 곳으로 감): 클릭 판정 없이 지나감
                self.emit("5_decide", el, "not_participation", rule_id="E5-NOT-PARTICIPATION",
                          detail=el.destination, unknown=unk, participation=False)
            elif op_failed:
                s.cta_op_failed.append(el.element_id)
                self.emit("5_decide", el, "cta_op_failed", rule_id="E5-NOCLICK-OPFAIL", unknown=unk,
                          participation=True)
            else:
                # 참여를 결정할 때 한 번: 랜딩에 적혀 있는 조건 (최소 결제·앱 전환·타인 의존)
                before = len(self.events)
                for no in ("S09", "S17", "S23"):
                    self.intent_burden(no, el, phase)
                if len(self.events) > before:
                    end = self.gauge_exit(el)
                    if end:
                        return end, True, s.M - M_before
                if self.judge_click(el, el.element_id, force_event=True):
                    return "click", True, s.M - M_before
                if el.sticky:
                    s.sticky_ready.append(el)
        elif phase == "funnel" and el.is_cta and el.destination not in NOT_PARTICIPATION:
            # D19: 다음으로 넘어가는 참여 버튼. 의향이 마지막 판단 때보다 떨어졌으면 계속할지 다시 판단
            if not self.rejudge(el):
                return "exit_intent", True, s.M - M_before
        return None, True, s.M - M_before

    def run(self) -> dict:
        s, plan = self.s, self.plan
        end: str | None = None
        end_el: str | None = None
        click_el: str | None = None
        landing = plan.landing
        # ⓐ 들어올 때 한 번: S20 팝업
        g20 = self.slot("S20")
        if g20 is not None:
            self.patience("S20", float(self.p["k20"]) * slot_scale(g20.level), g20, None, "landing",  # type: ignore[arg-type]
                          relief=False, step="0_enter")
            r0 = self.gauge_exit(None, "landing")
            if r0:
                end, end_el = r0, PAGE_ELEMENT
        for el in (landing if end is None else ()):
            r, seen, dm = self.process(el, "landing")
            if r == "click":
                click_el = el.element_id
                break
            if r:
                end, end_el = r, el.element_id
                break
            # sticky CTA: M이 Δ_rejudge 이상 올랐을 때만 다시 판정 기회 (3-7)
            if seen and dm > 0 and s.sticky_ready:
                for st in list(s.sticky_ready):
                    if st.element_id == el.element_id:
                        continue
                    if self.judge_click(st, f"{st.element_id}@{el.element_id}", force_event=False):
                        click_el = st.element_id
                        break
                if click_el:
                    break

        clicked = click_el is not None
        submitted = False
        end_detail: str | None = None
        funnel = plan.funnel
        in_place = clicked and self.page_el(click_el).destination == IN_PLACE
        if clicked:
            self.in_funnel = bool(funnel) and not in_place
            self.enter_path()
            r1 = self.gauge_exit(None, "funnel")
            if r1:
                end, end_el = r1, PAGE_ELEMENT
            elif in_place:
                # 그 자리에서 참여가 끝나는 CTA (쿠폰 받기 등): funnel이 있어도 들어가지 않음 (설계 가정)
                if not self.rejudge(None, end_el=PAGE_ELEMENT, end_phase="landing"):      # D20
                    end, end_el = "exit_intent", PAGE_ELEMENT
                else:
                    end, end_el, submitted, end_detail = "convert_click", click_el, True, IN_PLACE
            elif not funnel:
                if not self.rejudge(None, end_el=PAGE_ELEMENT, end_phase="funnel"):       # D20
                    end, end_el = "exit_intent", PAGE_ELEMENT
                elif self.page.path_complete:
                    end, end_el, submitted = "convert_click", click_el, True
                else:
                    end, end_el = "pass_partial", click_el
            else:
                for el in funnel:
                    r, _, _ = self.process(el, "funnel")
                    if r:
                        end, end_el = r, el.element_id
                        break
                else:
                    # D20: 전환·수집 구간 통과로 기록하기 직전에 한 번 (의향이 마지막 판단 때보다 낮을 때만)
                    if not self.rejudge(None, end_el=funnel[-1].element_id, end_phase="funnel"):
                        end, end_el = "exit_intent", funnel[-1].element_id
                    elif self.page.path_complete:
                        end, end_el, submitted = "convert_submit", funnel[-1].element_id, True
                    else:
                        end, end_el = "pass_partial", funnel[-1].element_id
        elif end is None:
            unseen_cta = [e for e in landing if e.is_cta and not e.sticky and self.part[e.element_id][0]
                          and (pos := _position(self.page, e, self.unit)) is not None and pos > self.x.depth]
            if s.judged > 0:
                end, end_el = "deferred", s.last_judged_cta
            elif unseen_cta or s.hscroll_missed:
                end, end_el = "unseen", None
            else:
                end = "deferred"
                end_el = s.cta_op_failed[-1] if s.cta_op_failed else None
        end_axis = None
        if end == "exit_intent":
            end_axis = s.last_axis_M
        elif end == "exit_patience":
            end_axis = s.last_axis_P
        elif end == "deferred":
            end_axis = "T5" if s.judged > 0 else None
        elif end == "unseen":
            end_axis = None if s.hscroll_missed else "T2"
        self.emit("5_end", None, str(end), axis=end_axis, rule_id="E5-END", detail=end_detail,
                  phase="funnel" if clicked and not in_place else "landing", element_id=end_el)
        return {
            "persona_uuid": self.bot.persona_uuid,
            "end_type": end,
            "end_element_id": end_el,
            "end_axis": end_axis,
            "clicked": clicked,
            "click_element_id": click_el,
            "submitted": submitted,
            "M_final": s.M,
            "P_final": s.P,
            "depth": self.x.depth,
            "depth_unit": self.unit,
            "depth_px": depth_px(self.page, self.x.depth, self.unit),
            "n_cta_judged": s.judged,
            "cta_op_failed": list(s.cta_op_failed),
            "hscroll_missed": list(s.hscroll_missed),
            "applied_slots": sorted(s.applied),
            "unconfirmed_slots": list(self.page.unconfirmed_slots),
            "exit_share": exit_share(self.events, end),
        }


def page_info(page: Page, params: Mapping[str, object]) -> dict:
    """실행 결과에 남길 페이지 정보: 깊이 단위, 미확인 슬롯, 상태, 목표 CTA의 S04 등급 (S04는 계산에 쓰지 않음)."""
    return {
        "depth_unit": str(params.get("depth_unit")),
        "unconfirmed_slots": list(page.unconfirmed_slots),
        "page_status": page.status,
        "page_status_reason": page.status_reason,
        "path_complete": page.path_complete,
        "cta_access": {e.element_id: e.grades["cta_access"].level for e in page.landing()
                       if e.is_cta and "cta_access" in e.grades},
    }


def simulate(page: Page, bots: list[Bot], params: Mapping[str, object], dice: Dice) -> SimResult:
    """봇마다 독립. 봇 순서는 결과에 영향을 주지 않는다 (주사위가 persona_uuid에 묶임).

    page.status가 blocked면 돌리지 않고 status만 돌려준다 (이탈로 세지 않음). capture_failed면 PageStatusError.
    """
    check_params(params)
    info = page_info(page, params)
    if page.status == "capture_failed":
        raise PageStatusError(f"수집 실패 페이지는 실행하지 않음: {page.status_reason}")
    if page.status != "ok":
        return SimResult(events=[], sessions=[], bot_values=[], status=page.status, info=info)
    plan = make_plan(page, params)
    events: list[dict] = []
    sessions: list[dict] = []
    values: list[dict] = []
    for bot in bots:
        run = _BotRun(page, bot, params, dice, plan)
        sessions.append(run.run())
        events.extend(run.events)
        values.append({
            "persona_uuid": bot.persona_uuid,
            "level_cont": {ax: v[0] for ax, v in run.lv.items()},
            "r2_u": {ax: v[1] for ax, v in run.lv.items()},
            "values": dict(vars(run.x)),
            "M0": start_m(bot, params),
        })
    return SimResult(events=events, sessions=sessions, bot_values=values, info=info)
