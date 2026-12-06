"""24슬롯 규칙표 (config/slot_rulebook_v1.csv) -> 요소·페이지 슬롯 등급. 엔진이 읽는 등급은 이것뿐 (엔진_패치노트.md D1).

- 기준: docs/design/슬롯_필드_대조.md (팀원 정의서 「PIPO 최종 슬롯 설계」 2026-12-02의 24슬롯 · 1~5단계)
- 규칙 문법과 고르는 방식은 page.py와 같음: 슬롯마다 위에서부터 처음 맞는 기본 규칙 하나 + 조정 규칙(+n/-n) 전부, 1~5로 자름.
  필드가 없으면 그 조건은 거짓 → 맞는 규칙이 없으면 등급 없음 (모름·해당 없음·blocked는 등급이 아님).
- 요소 슬롯은 요소 사실 + 파생(scroll_screens, remaining_pct)으로, 페이지 슬롯은 문서 최상위 사실 + 요소에서 모은 파생으로 매김.
- 미확인 슬롯(unconfirmed_slots): 평가 대상인데 등급이 없는 슬롯. 엔진은 효과 없이 계산하고 목록만 남김 (3단계로 가정하지 않음)
- 페이지 상태(page_status): blocked(행사 종료·품절·닫을 수 없는 차단 팝업) / capture_failed는 등급이 아니라 상태. 사실에서 유도
- 순수 계산: DB·네트워크·LLM을 쓰지 않음. 같은 입력이면 같은 결과.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pipo.engine.types import SLOT_NO, SLOTS, Grade
from pipo.page import ElementRule, _derived, _facts, matches

ELEMENT_SLOT_IDS = tuple(sid for _, sid, unit in SLOTS if unit == "element")
PAGE_SLOT_IDS = tuple(sid for _, sid, unit in SLOTS if unit == "page")
# 1단계가 "그런 요소가 없음"이라 규칙표에 1단계가 없는 슬롯 (엔진이 판단. 슬롯_필드_대조.md 4장)
NO_LEVEL1_SLOTS = frozenset({"time_urgency", "quantity_scarcity", "social_proof"})

# S18 작업량 단위 가중치: 단순 1, 짧은 주관식·공유 2, 긴 주관식·업로드·제작 4 (정의서 S18의 자체 가정)
TASK_WEIGHTS = {"simple": 1, "short_text": 2, "long_text": 4}
PRIVACY_LEVEL = {"none": 1, "low": 2, "basic": 3, "contact": 4, "high": 5}
CONTEXT_LEVEL = {"same_tab": 1, "new_tab": 2, "other_site": 3, "app_open": 4, "app_install": 5}
PARTICIPATION_KINDS = frozenset({"cta", "auth", "app_install"})


def _leaves_unknown(e: Mapping[str, Any]) -> bool:
    """context_switch가 없는 참여 요소가 어디로 가는지 모르는가 (S17을 '전환 없음'으로 둘 수 없는 경우).

    목적지가 수집한 장 안(다음 장·그 자리 참여·같은 페이지)이면 지금 웹 환경으로 본다. external·unknown은 모름.
    목적지가 아예 없을 때: 첫 장 요소는 모름, 뒤 단계 요소는 단계 순서대로 넘어가는 것이라 장 안으로 본다.
    """
    dest = e.get("destination")
    if isinstance(dest, str):
        return not (dest.startswith("funnel_step_") or dest in ("in_place", "same_page"))
    return e.get("phase") != "funnel"


def load_slot_rulebook(path: str | Path) -> list[ElementRule]:
    known = {sid for _, sid, _ in SLOTS}
    rules = []
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            r = ElementRule(row["rule_id"].strip(), row["grade_id"].strip(), row["pattern"].strip(),
                            row["grade"].strip(), row["rationale"].strip())
            if r.grade_id not in known:
                raise ValueError(f"{r.rule_id}: 모르는 슬롯 {r.grade_id!r}")
            int(r.grade)
            rules.append(r)
    ids = [r.rule_id for r in rules]
    if len(set(ids)) != len(ids):
        raise ValueError("rule_id가 겹침")
    return rules


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def element_slot_facts(raw: dict, viewport_h: float) -> dict:
    """요소 사실 + 파생. scroll_screens: 요소 아래 끝이 보이려면 필요한 세로 스크롤 ÷ 뷰포트 높이."""
    facts = _derived(raw)
    y, h = _num(facts.get("bbox_y")), _num(facts.get("bbox_h"))
    if y is not None and h is not None and viewport_h > 0:
        if raw.get("sticky") and y < viewport_h:
            facts["scroll_screens"] = 0.0
        else:
            facts["scroll_screens"] = max(0.0, y + h - viewport_h) / viewport_h
    urg = raw.get("urgency_detail")
    if isinstance(urg, dict):
        rem, total = _num(urg.get("remaining")), _num(urg.get("supply_total"))
        if rem is not None and total:
            facts["remaining_pct"] = rem / total * 100
    return facts


def _field_scan(els: list) -> tuple[set, bool, int | None, tuple[str, ...]]:
    """입력 칸을 한 번 훑어 S14·S16의 재료를 낸다.

    반환 (필수 칸 묶음, 필수 여부를 모르는 칸이 있나, privacy_level 또는 None, 그 등급을 정한 칸이 있는 요소 id들).
    마지막 값(엔진_패치노트.md D20): 필수로 확인된 칸 가운데 개인정보 수준이 privacy_level과 같은 칸이 들어 있는 요소,
    문서 순서. 등급과 같은 칸 집합·같은 순위표(PRIVACY_LEVEL)에서 나오므로 등급 계산과 다른 칸을 가리키지 않는다.
    등급이 없거나 1단계면 빈 튜플.
    """
    groups, levels, any_field = set(), [], False
    unknown_required = False        # 인증 요소가 아닌 칸 중 필수 여부를 모르는 칸이 있음 (S14)
    unknown_privacy = False         # 필수이거나 필수일 수 있는 칸의 개인정보 종류를 모름 (S16)
    maybe_levels = []               # 필수 여부를 모르는 칸의 개인정보 수준 (필수라면 이만큼)
    holders: list[tuple[str, int]] = []     # (요소 id, 확인된 필수 칸의 개인정보 수준)
    for e in els:
        for i, f in enumerate(e.get("fields") or []):
            if not isinstance(f, dict):
                continue
            any_field = True
            req, cat = f.get("required"), f.get("data_category")
            if req is False:
                continue
            if req is None:
                if e.get("kind") != "auth":
                    unknown_required = True
                if cat in PRIVACY_LEVEL:
                    maybe_levels.append(PRIVACY_LEVEL[cat])
                else:
                    unknown_privacy = True
                continue
            if e.get("kind") != "auth":
                groups.add(f.get("group") or f"{e.get('element_id')}:{f.get('name', i)}")
            if cat in PRIVACY_LEVEL:
                levels.append(PRIVACY_LEVEL[cat])
                holders.append((str(e.get("element_id")), PRIVACY_LEVEL[cat]))
            else:
                unknown_privacy = True
    # 개인정보: 확인된 필수 칸의 최댓값. 모르는 것이 그 값을 넘을 수 있으면 등급 없음 (D18: 못 잰 것을 1단계로 두지 않음)
    known = max(levels) if levels else 1
    privacy: int | None = None
    if not any_field:
        privacy = 1
    elif known == 5 or (not unknown_privacy and all(lv <= known for lv in maybe_levels)):
        privacy = known                     # 필수 칸이 하나도 없으면(전부 required=false) 1
    deciding: list[str] = []
    if privacy is not None and privacy > 1:
        for eid, lv in holders:
            if lv == privacy and eid not in deciding:
                deciding.append(eid)
    return groups, unknown_required, privacy, tuple(deciding)


def privacy_deciding_elements(doc: dict) -> tuple[str, ...]:
    """페이지의 개인정보 등급(S16)을 정한 칸이 들어 있는 요소 id들 (문서 순서). 엔진이 S16을 깎는 자리를 고를 때 씀 (D20)."""
    return _field_scan([e for e in (doc.get("elements") or []) if isinstance(e, dict)])[3]


def page_slot_facts(doc: dict) -> dict:
    """문서 최상위 사실 + 요소에서 모은 파생 (슬롯_필드_대조.md 3장)."""
    facts = _facts(doc)
    els = [e for e in (doc.get("elements") or []) if isinstance(e, dict)]

    steps = {e.get("step_no") for e in els if e.get("phase") == "funnel" and e.get("step_no") is not None}
    facts["funnel_steps"] = len(steps) if steps else max(0, len(doc.get("sources") or []) - 1)
    facts["path_complete"] = doc.get("capture_status") not in ("partial", "failed")

    # 필수 입력: required=true만, group이 같으면 하나. 인증 요소의 칸은 S15로 빼고 셈.
    # D18: 필수로 확인된 칸이 하나도 없는데 required가 null(필수인지 못 읽음)인 칸이 있으면 "필수 입력 0개"로
    #      확정하지 않는다 (등급 없음). 확인된 필수 칸이 있으면 그 수만 센다 (모르는 칸은 세지 않음: 기존 결정 그대로).
    groups, unknown_required, privacy, _ = _field_scan(els)
    if groups or not unknown_required:
        facts["required_field_count"] = len(groups)
    if privacy is not None:
        facts["privacy_level"] = privacy

    # 맥락 전환: 참여 요소마다 전환을 아는가. context_switch가 있거나, 없더라도 목적지가 수집한 장 안(다음 장·그 자리·같은 페이지).
    # D18: 어디로 가는지 모르고 context_switch도 없는 참여 요소가 있거나 참여 요소가 하나도 없으면 "전환 없음"으로 두지 않는다
    part = [e for e in els if e.get("kind") in PARTICIPATION_KINDS]
    ctx = [CONTEXT_LEVEL[e["context_switch"]] for e in part if e.get("context_switch") in CONTEXT_LEVEL]
    unknown_ctx = any(e.get("context_switch") not in CONTEXT_LEVEL and _leaves_unknown(e) for e in part)
    if ctx and (max(ctx) == 5 or not unknown_ctx):
        facts["context_level"] = max(ctx)
    elif part and not ctx and not unknown_ctx:
        facts["context_level"] = 1

    tasks = doc.get("tasks")
    if isinstance(tasks, dict) and any(_num(tasks.get(k)) is not None for k in TASK_WEIGHTS):
        facts["task_units"] = sum(w * (_num(tasks.get(k)) or 0) for k, w in TASK_WEIGHTS.items())

    conds = doc.get("conditions")
    if isinstance(conds, list):
        facts["condition_count"] = len({(c.get("type"), c.get("text")) for c in conds if isinstance(c, dict)})

    # 팝업: D18. 팝업 요소가 없을 때 "없음"(modal_count = 0)은 팝업을 확인했다는 표시(modal_checked = true)가 있을 때만.
    # 표시가 없으면 못 잰 것 (스크립트로 뜨는 팝업은 정적 분석으로 알 수 없음)
    modals = [e.get("modal") or {} for e in els if e.get("kind") == "modal"]
    if modals or doc.get("modal_checked") is True:
        facts["modal_count"] = len(modals)
    facts["blocking_modal_count"] = sum(1 for m in modals if m.get("blocking") is True)
    facts["nonblocking_modal_count"] = sum(1 for m in modals if m.get("blocking") is False)
    facts["modal_reappears"] = any(m.get("reappears") is True for m in modals)

    hs, vw = _num(doc.get("required_hscroll_px")), _num((doc.get("viewport") or {}).get("w"))
    if hs is not None and vw:
        facts["hscroll_ratio"] = hs / vw
    return facts


def _pick(facts: dict, rules: list[ElementRule], slot_ids: tuple[str, ...]) -> dict[str, Grade]:
    out: dict[str, Grade] = {}
    for sid in slot_ids:
        mine = [r for r in rules if r.grade_id == sid]
        base = next((r for r in mine if not r.is_adjust and matches(facts, r.pattern)), None)
        if base is None:
            continue
        level, ids = int(base.grade), [base.rule_id]
        for r in mine:
            if r.is_adjust and matches(facts, r.pattern):
                level += int(r.grade)
                ids.append(r.rule_id)
        out[sid] = Grade(level=max(1, min(5, level)), rule_id=";".join(ids))
    return out


@dataclass(frozen=True)
class SlotGrades:
    elements: dict[str, dict[str, Grade]]   # element_id -> 슬롯 ID -> 등급 (등급이 하나도 없는 요소는 빠짐)
    page: dict[str, Grade]


def grade_slots(doc: dict, rules: list[ElementRule]) -> SlotGrades:
    vh = _num((doc.get("viewport") or {}).get("h")) or 900.0
    elements = {}
    for e in doc.get("elements") or []:
        g = _pick(element_slot_facts(e, vh), rules, ELEMENT_SLOT_IDS)
        if g:
            elements[str(e["element_id"])] = g
    return SlotGrades(elements=elements, page=_pick(page_slot_facts(doc), rules, PAGE_SLOT_IDS))


# ---------------------------------------------------------------- 미확인 슬롯 · 페이지 상태 (엔진_패치노트.md D10)

CTA_SLOT_KINDS = frozenset({"cta", "auth", "app_install"})          # S01~S05 평가 대상 (규칙표 pattern과 같음)
_CTA_SLOTS = ("cta_size", "cta_contrast", "cta_font_size", "cta_access", "cta_clarity")
_BENEFIT_SLOTS = ("benefit_value", "benefit_certainty", "reward_delay")


def _slot_targets(e: dict) -> list[str]:
    """이 요소가 평가 대상인 요소 슬롯 ID. 스키마에 N/A 표시가 없어 N/A는 '못 잼'과 구분되지 않는다."""
    out: list[str] = []
    if e.get("kind") in CTA_SLOT_KINDS:
        out += _CTA_SLOTS
    if isinstance(e.get("benefit"), dict):
        out += _BENEFIT_SLOTS
    if e.get("material") is True:
        out.append("benefit_disclosure")
    urg = e.get("urgency_detail") if isinstance(e.get("urgency_detail"), dict) else {}
    if e.get("urgency") == "deadline" or any(urg.get(k) is not None for k in ("deadline_text", "deadline_at",
                                                                               "remaining_hours")):
        out.append("time_urgency")
    if e.get("urgency") == "limited_qty" or any(urg.get(k) is not None for k in ("remaining", "supply_total")):
        out.append("quantity_scarcity")
    sp = e.get("social_proof")
    if isinstance(sp, dict) and sp.get("type") != "none":
        out.append("social_proof")
    return out


def unconfirmed_slots(doc: dict, grades: SlotGrades) -> list[str]:
    """평가 대상인데 등급이 없는 슬롯 번호 (S01 ... 순서).

    - 페이지 슬롯: 등급이 없으면 미확인 (확인된 '없음'은 규칙표가 1단계로 매김)
    - 요소 슬롯: 대상 요소가 있는데 등급이 없을 때만. 요소 자체가 없으면 '없음' (S10~S12는 1단계와 같음)
    - S22(진행 안내)는 표시가 없는 요소와 못 잰 요소를 가를 사실이 없어 미확인으로 세지 않음
    """
    missing = {sid for sid in PAGE_SLOT_IDS if sid not in grades.page}
    for e in doc.get("elements") or []:
        if not isinstance(e, dict):
            continue
        got = grades.elements.get(str(e.get("element_id")), {})
        missing.update(sid for sid in _slot_targets(e) if sid not in got)
    return sorted(SLOT_NO[sid] for sid in missing)


def page_status(doc: dict) -> tuple[str, str | None]:
    """(상태, 사유). blocked·capture_failed는 등급이 아니라 상태 (규칙표 S10·S11·S20 rationale, 슬롯_필드_대조.md 4장).

    스키마에 blocked 필드가 없어 사실에서 유도한다: 남은 시간 <= 0(종료), 남은 수량 0(품절),
    차단형인데 닫을 수 없는 팝업. capture_status = failed면 capture_failed.
    """
    if doc.get("capture_status") == "failed":
        return "capture_failed", "capture_status = failed"
    for e in doc.get("elements") or []:
        if not isinstance(e, dict):
            continue
        eid = e.get("element_id")
        urg = e.get("urgency_detail")
        if isinstance(urg, dict):
            hours, rem = _num(urg.get("remaining_hours")), _num(urg.get("remaining"))
            if hours is not None and hours <= 0:
                return "blocked", f"행사 종료: {eid} (remaining_hours = {hours:g})"
            if rem is not None and rem <= 0:
                return "blocked", f"품절: {eid} (remaining = {rem:g})"
        m = e.get("modal")
        if e.get("kind") == "modal" and isinstance(m, dict) and m.get("blocking") is True and m.get("dismissible") is False:
            return "blocked", f"닫을 수 없는 차단 팝업: {eid}"
    return "ok", None
