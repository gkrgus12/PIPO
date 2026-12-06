"""엔진 입력 자료형. 파일·DB를 모름 (page.py·personas.py가 채워서 넘김)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

AXES: tuple[str, ...] = ("T1", "T2", "T3", "T4", "T5", "T6", "T7")
# 24슬롯 (번호, 슬롯 ID, 단위). 단위: element = 요소마다, page = 페이지 하나 (슬롯_필드_대조.md 2장, 엔진_패치노트.md D1)
SLOTS: tuple[tuple[str, str, str], ...] = (
    ("S01", "cta_size", "element"),
    ("S02", "cta_contrast", "element"),
    ("S03", "cta_font_size", "element"),
    ("S04", "cta_access", "element"),
    ("S05", "cta_clarity", "element"),
    ("S06", "benefit_value", "element"),
    ("S07", "benefit_certainty", "element"),
    ("S08", "benefit_disclosure", "element"),
    ("S09", "purchase_burden", "page"),
    ("S10", "time_urgency", "element"),
    ("S11", "quantity_scarcity", "element"),
    ("S12", "social_proof", "element"),
    ("S13", "funnel_steps", "page"),
    ("S14", "required_fields", "page"),
    ("S15", "auth_burden", "page"),
    ("S16", "privacy_burden", "page"),
    ("S17", "context_switch", "page"),
    ("S18", "task_complexity", "page"),
    ("S19", "condition_burden", "page"),
    ("S20", "modal_friction", "page"),
    ("S21", "horizontal_friction", "page"),
    ("S22", "progress_guide", "element"),
    ("S23", "social_dependency", "page"),
    ("S24", "reward_delay", "element"),
)
SLOT_ID: dict[str, str] = {no: sid for no, sid, _ in SLOTS}     # "S06" -> "benefit_value"
SLOT_NO: dict[str, str] = {sid: no for no, sid, _ in SLOTS}     # "benefit_value" -> "S06"
GRADE_IDS: tuple[str, ...] = tuple(sid for _, sid, unit in SLOTS if unit == "element")     # 요소 슬롯 13개
PAGE_GRADE_IDS: tuple[str, ...] = tuple(sid for _, sid, unit in SLOTS if unit == "page")   # 페이지 슬롯 11개
# 등급의 방향은 세 종류 (엔진_패치노트.md 4장 1번). "5 = 좋음"으로 일괄 처리하지 않는다
SLOTS_HIGHER_BETTER: frozenset[str] = frozenset(SLOT_ID[n] for n in ("S01", "S02", "S03", "S04", "S05", "S08", "S22"))
SLOTS_HIGHER_STRONGER: frozenset[str] = frozenset(SLOT_ID[n] for n in ("S06", "S07", "S10", "S11", "S12"))
SLOTS_HIGHER_BURDEN: frozenset[str] = frozenset(
    SLOT_ID[n] for n in ("S09", "S13", "S14", "S15", "S16", "S17", "S18", "S19", "S20", "S21", "S23", "S24"))
# 엔진이 더 읽지 않는 옛 등급 6종 (config/element_rulebook_v1.csv). 옛 실행 기록·규칙표를 읽을 때만 씀
LEGACY_GRADE_IDS: tuple[str, ...] = ("cta_ident", "benefit", "unfamiliar", "urgency", "readability")
LEGACY_PAGE_GRADE_IDS: tuple[str, ...] = ("defects",)
PAGE_STATUSES: tuple[str, ...] = ("ok", "blocked", "capture_failed")


@dataclass(frozen=True)
class Grade:
    level: int
    rule_id: str


@dataclass(frozen=True)
class InputField:
    """입력 항목 하나. None = 하네스가 읽지 못함(모름).

    모름을 어느 쪽으로 볼지는 엔진 파라미터 field_required_unknown_as / field_sensitive_unknown_as가 정한다
    (bool(None) = False로 몰래 바뀌지 않게).
    """
    name: str
    sensitive: bool | None = None
    required: bool | None = None


@dataclass(frozen=True)
class Element:
    element_id: str
    order_idx: int
    phase: str                       # "landing" | "funnel"
    kind: str
    y_top_px: float | None = None
    sticky: bool = False
    is_text: bool = False
    text_chars: int = 0
    interactive: bool = False
    is_cta: bool = False
    step_no: int | None = None
    fields: tuple[InputField, ...] = ()
    benefit_key: str | None = None      # 같은 혜택(type·금액·비율·상한)을 한 봇이 두 번 세지 않게
    destination: str | None = None      # funnel_step_<n> | in_place | external | same_page | unknown | None. landing CTA의 참여 여부를 정함 (D1)
    grades: Mapping[str, Grade] = field(default_factory=dict)     # 요소 슬롯 등급 (GRADE_IDS)


@dataclass(frozen=True)
class Page:
    page_id: str
    page_height_px: float
    viewport_h: float
    elements: tuple[Element, ...]
    grades: Mapping[str, Grade] = field(default_factory=dict)   # 페이지 슬롯 등급 (PAGE_GRADE_IDS)
    path_complete: bool = True            # False = 참여 경로가 중간까지만 수집됨 (capture_status = partial)
    status: str = "ok"                    # ok | blocked(행사 종료·품절·닫을 수 없는 팝업) | capture_failed
    status_reason: str | None = None
    unconfirmed_slots: tuple[str, ...] = ()   # 평가 대상인데 못 잰 슬롯 번호 (S09 ...). 효과 없이 계산됨
    # 개인정보 등급(S16)을 정한 칸이 들어 있는 요소 id들 (slots.privacy_deciding_elements, D20). 비어 있으면 모름
    privacy_elements: tuple[str, ...] = ()

    def landing(self) -> list[Element]:
        return sorted((e for e in self.elements if e.phase == "landing"), key=lambda e: (e.order_idx, e.element_id))

    def funnel(self) -> list[Element]:
        def k(e: Element):
            return (e.step_no if e.step_no is not None else 10**9, e.order_idx, e.element_id)
        return sorted((e for e in self.elements if e.phase == "funnel"), key=k)


@dataclass(frozen=True)
class Bot:
    persona_uuid: str
    levels: Mapping[str, int]             # T1..T7, 단계 1~5
    scored: Mapping[str, bool]            # False면 unscored (3단계 고정, R2 없음)
    interest_level: int | None = None     # INT 1~5 (1·3·5 기준값 사이 보간), None = unscored
