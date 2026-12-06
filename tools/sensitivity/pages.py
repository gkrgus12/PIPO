"""측정용 페이지 세 가지 (엔진_패치노트.md 8-1).

fixtures/synthetic/s1_slots_base.json의 **사실값만** 바꾼다. 파일은 만들지 않는다. 등급은 규칙표
(config/slot_rulebook_v1.csv)가 다시 매긴다. 엔진에 등급을 직접 써넣지 않는다.
사실값을 바꾸는 방식은 tests/test_sanity_24slots.py와 같다 (테스트 모듈을 import하지 않으려고 옮겨 적음).
차이: S01·S02·S03·S05는 랜딩 CTA(cta_join)와 참여 경로의 로그인 버튼(s1_login) 둘 다 바꾼다.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from pipo.engine.types import SLOT_ID, SLOTS
from pipo.page import build_page, load_rulebook
from pipo.paths import config_path
from pipo.resources import repo_root

ROOT = repo_root() or Path(__file__).resolve().parents[2]
BASE_FIXTURE = ROOT / "fixtures" / "synthetic" / "s1_slots_base.json"
RULEBOOK = "config/slot_rulebook_v1.csv"
CTA_IDS = ("cta_join", "s1_login")
FUNNEL_IDS = ("s1_progress", "s1_terms", "s1_login", "s2_form", "s3_mission", "s3_done")

BURDEN = ("S09", "S13", "S14", "S15", "S16", "S17", "S18", "S19", "S20", "S21", "S23", "S24")
POSITIVE = ("S01", "S02", "S03", "S05", "S08", "S22")
BENEFIT = ("S06", "S07", "S12")
URGENCY = ("S10", "S11")
# 페이지 이름 -> (부담, 긍정, 혜택·증거, 긴급) 목표 등급. S04는 계산에 쓰이지 않아 건드리지 않음
PAGE_LEVELS = {"light": (2, 4, 4, 3), "mid": (3, 3, 3, 3), "heavy": (4, 2, 2, 3)}
PAGE_KO = {"light": "가벼움", "mid": "중간", "heavy": "무거움"}
PAGES = tuple(PAGE_LEVELS)


def _el(doc: dict, eid: str) -> dict:
    return next(e for e in doc["elements"] if e["element_id"] == eid)


def _set_size(d, lv):
    for eid in CTA_IDS:
        _el(d, eid)["bbox"][3] = {1: 20, 2: 24, 3: 32, 4: 44, 5: 56}[lv]


def _set_contrast(d, lv):
    for eid in CTA_IDS:
        _el(d, eid)["contrast"] = {1: 1.5, 2: 2.5, 3: 3.5, 4: 5.0, 5: 7.5}[lv]


def _set_font(d, lv):
    for eid in CTA_IDS:
        _el(d, eid)["font_px"] = {1: 10, 2: 12, 3: 14, 4: 16, 5: 18}[lv]


def _set_clarity(d, lv):
    cues = {1: dict(action=False), 2: dict(action=None, info_only=True), 3: dict(action=True),
            4: dict(action=True, object=True), 5: dict(action=True, object=True, result=True)}[lv]
    for eid in CTA_IDS:
        _el(d, eid)["label_cues"] = {"action": None, "object": False, "result": False, "info_only": False,
                                     "mismatch": False, **cues}


def _set_value(d, lv):
    _el(d, "benefit_main")["benefit"]["amount_krw"] = {1: 500, 2: 1000, 3: 3000, 4: 10000, 5: 50000}[lv]


def _set_certainty(d, lv):
    b = _el(d, "benefit_main")["benefit"]
    b["type"] = {1: "lottery", 2: "lottery", 3: "max", 4: "min", 5: "fixed"}[lv]
    b["odds_disclosed"] = True if lv == 2 else None


def _set_disclosure(d, lv):
    e = _el(d, "benefit_main")
    e["reveal_via"] = {1: "after_submit", 2: "next_page", 3: "expand", 4: "none", 5: "none"}[lv]
    e["bbox"][1] = 800 if lv == 4 else 400          # 4단계: 같은 페이지지만 첫 화면 아래로 걸침 (스크롤 필요)


def _set_min_spend(d, lv):
    d["min_spend_krw"] = {1: 0, 2: 5000, 3: 30000, 4: 70000, 5: 100000}[lv]


def _set_time(d, lv):
    e = _el(d, "deadline")
    e["urgency_detail"]["remaining_hours"] = {1: None, 2: 1000, 3: 200, 4: 48, 5: 12}[lv]
    if lv == 1:
        e["urgency"] = "none"
        e["urgency_detail"]["deadline_text"] = None


def _set_quantity(d, lv):
    u = _el(d, "deadline")["urgency_detail"]
    u["remaining"] = {1: None, 2: 800, 3: 400, 4: 150, 5: 30}[lv]
    if lv == 1:
        u["supply_total"] = None


def _set_social(d, lv):
    _el(d, "social")["social_proof"] = {
        1: {"type": "none", "count": None, "rating": None, "has_basis": None, "source_link": None},
        2: {"type": "qualitative", "count": None, "rating": None, "has_basis": False, "source_link": False},
        3: {"type": "count", "count": 1200, "rating": None, "has_basis": False, "source_link": False},
        4: {"type": "count", "count": 1200, "rating": None, "has_basis": True, "source_link": False},
        5: {"type": "review", "count": 1200, "rating": None, "has_basis": True, "source_link": True},
    }[lv]


def _set_steps(d, lv):
    steps = {1: (1, 1, 1, 1, 1, 1), 2: (1, 1, 1, 2, 2, 2), 3: (1, 1, 1, 2, 3, 3), 4: (1, 1, 2, 3, 4, 4),
             5: (1, 2, 3, 4, 5, 5)}[lv]
    for eid, n in zip(FUNNEL_IDS, steps):
        _el(d, eid)["step_no"] = n


def _set_fields(d, lv):
    n = {1: 0, 2: 2, 3: 3, 4: 5, 5: 8}[lv]
    _el(d, "s2_form")["fields"] = [{"name": f"q{i + 1}", "type": "text", "required": True, "sensitive": False,
                                    "group": None, "data_category": "none"} for i in range(n)]


def _set_auth(d, lv):
    d["auth"] = {1: {"type": "none", "count": 0}, 2: {"type": "session", "count": 1}, 3: {"type": "login", "count": 1},
                 4: {"type": "signup", "count": 1}, 5: {"type": "identity", "count": 2}}[lv]


def _set_privacy(d, lv):
    _el(d, "s1_login")["fields"][0]["data_category"] = {1: "none", 2: "low", 3: "basic", 4: "contact", 5: "high"}[lv]


def _set_context(d, lv):
    _el(d, "cta_join")["context_switch"] = {1: "same_tab", 2: "new_tab", 3: "other_site", 4: "app_open",
                                            5: "app_install"}[lv]


def _set_tasks(d, lv):
    d["tasks"]["simple"] = {1: 1, 2: 4, 3: 9, 4: 19, 5: 20}[lv]


def _set_conditions(d, lv):
    n = {1: 0, 2: 2, 3: 4, 4: 6, 5: 7}[lv]
    d["conditions"] = [{"type": "eligibility", "text": f"조건 {i + 1}"} for i in range(n)]


def _set_modals(d, lv):
    blocking = {1: [], 2: [False], 3: [True], 4: [True, True], 5: [True, True, True]}[lv]
    d["elements"] = [e for e in d["elements"] if e["kind"] != "modal"]
    d["elements"] += [{"element_id": f"modal_{i + 1}", "order_idx": 6 + i, "phase": "landing", "kind": "modal",
                       "bbox": None, "source": "manual",
                       "modal": {"blocking": b, "dismissible": True, "reappears": False}}
                      for i, b in enumerate(blocking)]


def _set_hscroll(d, lv):
    d["required_hscroll_px"] = {1: 0, 2: 500, 3: 1440, 4: 2880, 5: 3000}[lv]


def _set_progress(d, lv):
    _el(d, "s1_progress")["progress"] = {1: "none", 2: "text", 3: "step_partial", 4: "step", 5: "percent_remaining"}[lv]


def _set_invite(d, lv):
    d["invite"] = {1: {"share_required": False, "invite_count": 0, "invitee_action": None},
                   2: {"share_required": True, "invite_count": 0, "invitee_action": None},
                   3: {"share_required": True, "invite_count": 1, "invitee_action": "signup"},
                   4: {"share_required": True, "invite_count": 2, "invitee_action": "signup"},
                   5: {"share_required": True, "invite_count": 5, "invitee_action": "signup"}}[lv]


def _set_delay(d, lv):
    _el(d, "benefit_main")["benefit"]["paid_after_hours"] = {1: 0, 2: 24, 3: 168, 4: 720, 5: 1000}[lv]


SETTERS = {
    "S01": _set_size, "S02": _set_contrast, "S03": _set_font, "S05": _set_clarity, "S06": _set_value,
    "S07": _set_certainty, "S08": _set_disclosure, "S09": _set_min_spend, "S10": _set_time, "S11": _set_quantity,
    "S12": _set_social, "S13": _set_steps, "S14": _set_fields, "S15": _set_auth, "S16": _set_privacy,
    "S17": _set_context, "S18": _set_tasks, "S19": _set_conditions, "S20": _set_modals, "S21": _set_hscroll,
    "S22": _set_progress, "S23": _set_invite, "S24": _set_delay,
}


def targets(name: str) -> dict[str, int]:
    burden, positive, benefit, urgency = PAGE_LEVELS[name]
    out = {no: burden for no in BURDEN}
    out.update({no: positive for no in POSITIVE})
    out.update({no: benefit for no in BENEFIT})
    out.update({no: urgency for no in URGENCY})
    return out


_RULES = None


def rules():
    global _RULES
    if _RULES is None:
        _RULES = load_rulebook(config_path(RULEBOOK))
    return _RULES


def make_doc(name: str, overrides: dict[str, int] | None = None) -> dict:
    doc = copy.deepcopy(json.loads(BASE_FIXTURE.read_text(encoding="utf-8")))
    levels = targets(name)
    levels.update(overrides or {})
    for no in sorted(levels):
        SETTERS[no](doc, levels[no])
    doc["page_id"] = f"sens_{name}" + "".join(f"_{k}{v}" for k, v in sorted((overrides or {}).items()))
    return doc


def make_page(name: str, overrides: dict[str, int] | None = None):
    page = build_page(make_doc(name, overrides), rules())
    if page.status != "ok":
        raise RuntimeError(f"측정용 페이지 {name}의 상태가 {page.status}: {page.status_reason}")
    return page


def grade_rows(name: str) -> list[dict]:
    """세 페이지에서 실제로 매겨진 24슬롯 등급 (요소 슬롯은 요소마다 한 줄)."""
    page = make_page(name)
    want = targets(name)
    rows = []
    for no, sid, unit in SLOTS:
        if unit == "page":
            g = page.grades.get(sid)
            rows.append((no, sid, "@page", g))
        else:
            got = [(e.element_id, e.grades[sid]) for e in page.elements if sid in e.grades]
            rows += [(no, sid, eid, g) for eid, g in got] or [(no, sid, "", None)]
    return [{"page": name, "slot": no, "slot_id": sid, "element_id": eid,
             "target": want.get(no, ""), "level": "" if g is None else g.level,
             "rule_id": "" if g is None else g.rule_id,
             "match": "" if no not in want else ("yes" if g is not None and g.level == want[no] else "no")}
            for no, sid, eid, g in rows]


assert set(SLOT_ID) - {"S04"} == set(SETTERS)
