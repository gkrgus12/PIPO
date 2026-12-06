"""24슬롯 엔진 상식 검사 (docs/design/엔진_패치노트.md D15: 구조 A1~A8, 방향 B1~B8, 묶음 C1~C3, 봇 방향 D1~D5).

엔진이 어떤 숫자를 쓰든 성립해야 하는 사실을 결과를 보기 전에 적어 둔 것이다 (D9).
- 실패하면 기대값·허용 오차를 고쳐 통과시키지 않는다. 식이나 구현을 보고, 고친 것은 패치노트에 남긴다.
- "전환율이 몇 %여야 한다", T5 높은 집단의 최종 전환 방향, T3 관련 검사는 일부러 넣지 않았다.

방법
- 합성 페이지 fixtures/synthetic/s1_slots_base.json(24슬롯이 모두 등급을 받음)의 **사실 값 하나만** 바꾸고
  등급은 규칙표(config/slot_rulebook_v1.csv)가 다시 매기게 한다. 등급을 직접 써 넣지 않는다.
- 봇은 seed 고정 합성 봇(축 독립), 주사위 seed 고정. 방향 검사 허용 오차 0.5%p (봇 수와 상관없이 같은 값).
- 이 파일의 테스트는 모두 pytest 마커 sanity가 붙어 있다. 봇 수는 환경 변수 PIPO_SANITY_BOTS (기본 2000).

쓰는 방법 (시간은 2026-12-03 Windows 노트북에서 잰 값)
- 평소 (상식 검사 포함, 봇 2,000명): 전체 약 1분, 이 파일만 약 40초
      python -I -X utf8 -m pytest -q
- 끄기 (상식 검사 제외): 전체 약 22초
      python -I -X utf8 -m pytest -q -m "not sanity"
- 전체 (봇 1만 명): 전체 약 3분 25초, 이 파일만(-m sanity) 약 3분
      PowerShell:  $env:PIPO_SANITY_BOTS = "10000"; python -I -X utf8 -m pytest -q
                   (끝난 뒤 Remove-Item Env:PIPO_SANITY_BOTS 로 되돌림. 안 지우면 그 창에서는 계속 1만 명)
      bash:        PIPO_SANITY_BOTS=10000 python -I -X utf8 -m pytest -q
- 병합 전과 엔진 식·숫자를 바꾼 뒤에는 1만 명 전체 검사를 돌린다. 2,000명과 1만 명 모두 A1~D5 전부 통과 (2026-12-03).
- 주사위는 conftest.HashDice: RngDice처럼 (seed, 봇, 요소, 판정 종류)에 묶여 있어 등급이 바뀌어도 같은 봇은 같은 운.
"""

from __future__ import annotations

import copy
import functools
import json
import os
from collections import Counter, defaultdict

import pytest
from conftest import PARAMS, ROOT, RULEBOOK, HashDice, sanity_bots

from pipo.engine import END_TYPES, PageStatusError, simulate
from pipo.env import getenv
from pipo.engine.types import SLOT_ID
from pipo.page import build_page, load_rulebook
from pipo.params import load_engine_params
from pipo.rng import RngDice

N_BOTS = int(getenv("PIPO_SANITY_BOTS", "2000"))   # 평소 2,000명. 전체 검사는 PIPO_SANITY_BOTS=10000
SEED = 42
TOL = 0.005                                  # 0.5%p
pytestmark = pytest.mark.sanity              # 이 파일의 테스트 전부 (pyproject.toml에 등록)
SYN = ROOT / "fixtures" / "synthetic"
RULES = load_rulebook(RULEBOOK)
P = load_engine_params(PARAMS, placeholders=True).values
BOTS = sanity_bots(N_BOTS)
LEVEL_OF = {ax: {b.persona_uuid: b.levels[ax] for b in BOTS} for ax in ("T1", "T2", "T4", "T6", "T7")}
BASE = json.loads((SYN / "s1_slots_base.json").read_text(encoding="utf-8"))
FUNNEL_IDS = ("s1_progress", "s1_terms", "s1_login", "s2_form", "s3_mission", "s3_done")
PATH_RULES = {"E3-S16", "E4-S13", "E4-S14", "E4-S15", "E4-S18", "E4-S19"}        # 참여 경로 슬롯 (A8)
LEVELS = (1, 2, 3, 4, 5)


# ---------------------------------------------------------------- 사실 값 바꾸기 (등급은 규칙표가 매김)

def _el(doc: dict, eid: str) -> dict:
    return next(e for e in doc["elements"] if e["element_id"] == eid)


def _set_size(d, lv):
    _el(d, "cta_join")["bbox"][3] = {1: 20, 2: 24, 3: 32, 4: 44, 5: 56}[lv]


def _set_contrast(d, lv):
    _el(d, "cta_join")["contrast"] = {1: 1.5, 2: 2.5, 3: 3.5, 4: 5.0, 5: 7.5}[lv]


def _set_font(d, lv):
    _el(d, "cta_join")["font_px"] = {1: 10, 2: 12, 3: 14, 4: 16, 5: 18}[lv]


def _set_clarity(d, lv):
    cues = {1: dict(action=False), 2: dict(action=None, info_only=True), 3: dict(action=True),
            4: dict(action=True, object=True), 5: dict(action=True, object=True, result=True)}[lv]
    _el(d, "cta_join")["label_cues"] = {"action": None, "object": False, "result": False, "info_only": False,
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
    if lv == 1:                                     # 1단계 = 마감 표시 없음
        e["urgency"] = "none"
        e["urgency_detail"]["deadline_text"] = None


def _set_quantity(d, lv):
    u = _el(d, "deadline")["urgency_detail"]
    u["remaining"] = {1: None, 2: 800, 3: 400, 4: 150, 5: 30}[lv]
    if lv == 1:                                     # 1단계 = 수량 제한 없음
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
    """같은 요소·같은 순서로 단계 묶음만 바꿈 (필수 단계 1~5개)."""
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
# 못 잰 상태(null)로 만들기: 요소·필드는 그대로 두고 그 사실만 비움
CLEARERS = {
    "S02": lambda d: _el(d, "cta_join").update(contrast=None),
    "S03": lambda d: _el(d, "cta_join").update(font_px=None),
    "S05": lambda d: _el(d, "cta_join").update(label_cues=None),
    "S07": lambda d: _el(d, "benefit_main")["benefit"].update(type=None),
    "S08": lambda d: _el(d, "benefit_main").update(material=None, reveal_via=None),
    "S09": lambda d: d.update(min_spend_krw=None),
    "S10": lambda d: _el(d, "deadline")["urgency_detail"].update(remaining_hours=None),
    "S11": lambda d: _el(d, "deadline")["urgency_detail"].update(supply_total=None),
    "S12": lambda d: _el(d, "social")["social_proof"].update(type=None),
    "S15": lambda d: d.update(auth=None),
    "S16": lambda d: _el(d, "s1_login")["fields"][0].update(data_category=None),
    "S18": lambda d: d.update(tasks=None),
    "S19": lambda d: d.update(conditions=None),
    "S21": lambda d: d.update(required_hscroll_px=None),
    "S22": lambda d: _el(d, "s1_progress").update(progress=None),
    "S23": lambda d: d.update(invite=None),
    "S24": lambda d: _el(d, "benefit_main")["benefit"].update(paid_after_hours=None),
}


def make_doc(levels: tuple = (), cleared: tuple = (), cta_y: float | None = None) -> dict:
    d = copy.deepcopy(BASE)
    for no, lv in levels:
        SETTERS[no](d, lv)
    for no in cleared:
        CLEARERS[no](d)
    if cta_y is not None:
        _el(d, "cta_join")["bbox"][1] = cta_y
    return d


class Run:
    def __init__(self, doc: dict, bots=BOTS, dice=None) -> None:
        self.page = build_page(doc, RULES)
        self.res = simulate(self.page, bots, P, dice or HashDice(SEED))
        self.sessions, self.events = self.res.sessions, self.res.events
        self.n = len(self.sessions)

    def grade(self, no: str) -> int | None:
        sid = SLOT_ID[no]
        if sid in self.page.grades:
            return self.page.grades[sid].level
        got = [e.grades[sid].level for e in self.page.elements if sid in e.grades and e.phase == "landing"]
        got += [e.grades[sid].level for e in self.page.elements if sid in e.grades and e.phase == "funnel"]
        return got[0] if got else None

    def rate(self, pred) -> float:
        return sum(1 for s in self.sessions if pred(s)) / self.n

    @property
    def conversion(self) -> float:
        return self.rate(lambda s: s["submitted"])

    @property
    def click(self) -> float:
        return self.rate(lambda s: s["clicked"])

    @property
    def patience_exit(self) -> float:
        return self.rate(lambda s: s["end_type"] == "exit_patience")

    @property
    def op_fail(self) -> float:
        return self.rate(lambda s: bool(s["cta_op_failed"]))

    def core(self) -> list[tuple]:
        """결과 비교용: 미확인 슬롯 목록(기록)만 빼고 세션 전체."""
        return [tuple(sorted((k, json.dumps(v, sort_keys=True)) for k, v in s.items() if k != "unconfirmed_slots"))
                for s in self.sessions]


@functools.lru_cache(maxsize=None)
def run(levels: tuple = (), cleared: tuple = (), cta_y: float | None = None) -> Run:
    return Run(make_doc(levels, cleared, cta_y))


def at(no: str, lv: int, *more: tuple) -> Run:
    return run(tuple(sorted({no: lv, **dict(more)}.items())))


def not_decreasing(values: list[float]) -> bool:
    return all(b >= a - TOL for a, b in zip(values, values[1:]))


def not_increasing(values: list[float]) -> bool:
    return all(b <= a + TOL for a, b in zip(values, values[1:]))


def _numbers(events: list[dict]) -> list[tuple]:
    """이벤트의 계산 결과만 (어느 규칙으로 등급이 매겨졌는지 적은 기록 칸은 뺌)."""
    return [(e["persona_uuid"], e["seq"], e["element_id"], e["step"], e["outcome"], e["dM"], e["dP"], e["M_after"],
             e["P_after"], e["u"], e["p"]) for e in events]


HEAVY = tuple(sorted({"S09": 3, "S14": 3, "S15": 3, "S16": 3, "S17": 3, "S18": 3, "S19": 3, "S20": 3, "S21": 3,
                      "S23": 3}.items()))      # 페이지 단위 슬롯 11개가 모두 2단계 이상 (S13은 기준 페이지가 3단계)


# ---------------------------------------------------------------- 준비 확인

def test_setters_move_only_the_intended_slot_grade():
    """사실 값만 바꿨을 때 규칙표가 의도한 등급을 매기고, 다른 슬롯 등급은 그대로다."""
    base = run()
    assert base.page.unconfirmed_slots == () and base.page.status == "ok" and base.page.path_complete
    all_base = {no: base.grade(no) for no in SLOT_ID}
    assert all(v is not None for v in all_base.values()), all_base
    for no in SETTERS:
        for lv in LEVELS:
            r = at(no, lv)
            if no in ("S10", "S11", "S12") and lv == 1:
                assert r.grade(no) is None            # 1단계 = 그런 요소가 없음 (규칙표에 1단계 없음)
            else:
                assert r.grade(no) == lv, (no, lv, r.grade(no))
            others = {k: r.grade(k) for k in SLOT_ID if k != no}
            assert others == {k: v for k, v in all_base.items() if k != no}, (no, lv)


# ---------------------------------------------------------------- A. 구조 (어기면 버그)

def test_a1_same_seed_same_bots_same_page_same_bytes():
    bots = BOTS[:min(1000, N_BOTS)]

    def dump(seed: int) -> bytes:
        r = Run(make_doc(HEAVY), bots, RngDice(seed)).res
        return json.dumps([r.events, r.sessions, r.bot_values, r.info], ensure_ascii=False, sort_keys=True).encode()

    assert dump(SEED) == dump(SEED)
    assert dump(SEED) != dump(SEED + 1)
    assert run().core() == Run(make_doc()).core()          # 같은 입력을 다시 만들어도 같음


@pytest.mark.parametrize("levels", [(), HEAVY])
def test_a2_seven_endings_sum_to_all_bots(levels):
    r = run(levels)
    ends = Counter(s["end_type"] for s in r.sessions)
    assert set(ends) <= set(END_TYPES) and len(END_TYPES) == 7
    assert sum(ends.values()) == N_BOTS == len(r.sessions)


@pytest.mark.parametrize("levels", [(), HEAVY, (("S06", 5), ("S12", 5), ("S07", 5))])
def test_a3_intent_and_patience_never_exceed_one(levels):
    r = run(levels)
    assert max(e["M_after"] for e in r.events) <= 1.0
    assert max(e["P_after"] for e in r.events) <= 1.0
    assert all(e["dP"] <= 0 for e in r.events)             # 인내는 오르지 않는다


@pytest.mark.parametrize("no", ["S09", "S10", "S11", "S12", "S15", "S16", "S18", "S19", "S21", "S22", "S23", "S24"])
def test_a4_level1_and_null_are_the_same_as_no_effect(no):
    """(등급 - 1)/4 꼴 슬롯: 1단계와 null(못 잼)은 결과가 같다. null은 미확인 슬롯 목록에만 남는다."""
    one, null = at(no, 1), run(cleared=(no,))
    assert null.grade(no) is None
    assert one.core() == null.core()
    assert _numbers(one.events) == _numbers(null.events)     # 계기판 변화가 이벤트 단위로 같음
    assert not any(e["rule_id"].endswith(f"-{no}") for e in one.events)        # 1단계는 이벤트도 없음
    if no != "S22":                                                             # S22는 미확인으로 세지 않음 (slots.py)
        assert no in null.page.unconfirmed_slots and no not in one.page.unconfirmed_slots
        assert all(no in s["unconfirmed_slots"] for s in null.sessions)


@pytest.mark.parametrize("no", ["S13", "S14", "S17", "S20"])
def test_a4_level1_of_count_slots_has_no_effect(no):
    """세어서 정하는 슬롯(단계·입력·전환·팝업)은 null이 없다. 1단계면 그 슬롯의 이벤트가 하나도 없다."""
    r = at(no, 1)
    assert r.grade(no) == 1 and not any(e["rule_id"].endswith(f"-{no}") for e in r.events)
    assert not any(no in s["applied_slots"] for s in r.sessions)


def test_a4_positive_slots_neutral_level_is_5_and_null_is_no_effect():
    """긍정 슬롯은 부족분 (5 - 등급)/4라 효과 0이 5단계다. null(못 잼)은 효과 없음 = 5단계와 같은 결과."""
    for no in ("S05", "S07", "S08"):
        assert at(no, 5).core() == run(cleared=(no,)).core(), no
    # S01~S03: 일부만 null이면 잰 것 중 최저 (D10 예외). 기준 페이지는 셋 다 5단계
    assert run(cleared=("S02",)).core() == run().core()
    assert run((("S01", 2),), cleared=("S02", "S03")).core() == at("S01", 2).core()


def test_a5_blocked_and_capture_failed_are_not_run():
    doc = json.loads((SYN / "s3_blocked.json").read_text(encoding="utf-8"))
    page = build_page(doc, RULES)
    assert page.status == "blocked" and "행사 종료" in page.status_reason
    res = simulate(page, BOTS[:100], P, HashDice(SEED))
    assert res.status == "blocked" and res.sessions == [] and res.events == []      # 이탈로 세지 않음
    failed = build_page({**make_doc(), "capture_status": "failed"}, RULES)
    assert failed.status == "capture_failed"
    with pytest.raises(PageStatusError):
        simulate(failed, BOTS[:100], P, HashDice(SEED))
    # 품절, 닫을 수 없는 차단 팝업도 등급이 아니라 blocked
    sold = make_doc()
    _el(sold, "deadline")["urgency_detail"]["remaining"] = 0
    assert build_page(sold, RULES).status == "blocked"
    wall = make_doc((("S20", 3),))
    _el(wall, "modal_1")["modal"]["dismissible"] = False
    assert build_page(wall, RULES).status == "blocked"


def test_a6_page_slots_apply_once_per_bot():
    r = run(HEAVY)
    k13 = float(P["k13"])
    per_bot: dict[str, Counter] = defaultdict(Counter)
    units13: dict[str, float] = defaultdict(float)
    hscroll_u: dict[str, set] = defaultdict(set)
    for e in r.events:
        rid = e["rule_id"] or ""
        if rid[-3:-2] == "S" and rid[-3:] in ("S09", "S14", "S15", "S16", "S17", "S18", "S19", "S20", "S23"):
            per_bot[e["persona_uuid"]][rid] += 1
        elif rid == "E4-S13":
            units13[e["persona_uuid"]] += float(e["detail"].split("units=")[1].split(";")[0])
            per_bot[e["persona_uuid"]]["S13-events"] += 1
        elif rid == "E1-S21":
            hscroll_u[e["persona_uuid"]].add(e["u"])
    seen_rules = Counter(k for c in per_bot.values() for k in c)
    for rid in ("E3-S09", "E3-S16", "E3-S17", "E3-S23", "E4-S14", "E4-S15", "E4-S18", "E4-S19", "E0-S20"):
        assert seen_rules[rid] > 0, rid                                   # 이 검사가 비어 있지 않음
        assert all(c[rid] <= 1 for c in per_bot.values()), rid
    assert hscroll_u and all(len(u) == 1 for u in hscroll_u.values())     # S21 주사위는 봇마다 하나
    g13 = r.grade("S13")
    done = [s["persona_uuid"] for s in r.sessions if s["end_type"] == "convert_submit"]
    assert done and g13 == 3
    for uid in done:                                                      # 나눠 반영한 S13의 합 = 전체 값
        assert units13[uid] == pytest.approx((g13 - 1) * k13, abs=1e-9)
        assert per_bot[uid]["S13-events"] == 3
    assert all(u <= (g13 - 1) * k13 + 1e-9 for u in units13.values())


def test_a7_partial_path_page_has_no_submit_conversion():
    doc = json.loads((SYN / "s2_partial_path.json").read_text(encoding="utf-8"))
    r = Run(doc)
    assert r.page.path_complete is False and "S13" in r.page.unconfirmed_slots
    ends = Counter(s["end_type"] for s in r.sessions)
    assert ends["convert_submit"] == 0 and ends["convert_click"] == 0
    assert ends["pass_partial"] > 0 and r.conversion == 0.0
    assert sum(ends.values()) == N_BOTS


def test_a8_landing_exits_never_blame_path_slots():
    r = run(HEAVY)
    landed = {s["persona_uuid"] for s in r.sessions if not s["clicked"]}
    assert len(landed) > N_BOTS * 0.01
    assert not [e for e in r.events if e["persona_uuid"] in landed and e["rule_id"] in PATH_RULES]
    for s in r.sessions:
        if not s["clicked"]:
            assert not set(s["applied_slots"]) & {"S13", "S14", "S15", "S16", "S18", "S19"}
    assert any(e["rule_id"] in PATH_RULES for e in r.events)              # 경로에 들어간 봇에게는 있음


# ---------------------------------------------------------------- B. 방향 (슬롯 하나의 등급만 1 -> 5)

def test_b1_raising_lowest_of_size_contrast_font_does_not_add_op_failures():
    fails = [run((("S01", lv), ("S02", lv), ("S03", lv))).op_fail for lv in LEVELS]
    assert not_increasing(fails), fails
    assert fails[-1] < fails[0]


@pytest.mark.parametrize("no", ["S05", "S08", "S12"])
def test_b2_clarity_disclosure_social_proof_do_not_reduce_conversion(no):
    conv = [at(no, lv).conversion for lv in LEVELS]
    assert not_decreasing(conv), conv


@pytest.mark.parametrize("no", ["S06", "S07"])
def test_b3_benefit_value_and_certainty_do_not_reduce_conversion(no):
    conv = [at(no, lv).conversion for lv in LEVELS]
    assert not_decreasing(conv), conv


def test_b4_reward_delay_does_not_raise_conversion():
    conv = [at("S24", lv).conversion for lv in LEVELS]
    assert not_increasing(conv), conv


@pytest.mark.parametrize("no, other", [("S10", "S11"), ("S11", "S10")])
def test_b5_urgency_does_not_reduce_clicks(no, other):
    clicks = [at(no, lv, (other, 1)).click for lv in LEVELS]
    assert not_decreasing(clicks), clicks


@pytest.mark.parametrize("no", ["S09", "S16", "S17", "S23"])
def test_b6_intent_burdens_do_not_raise_conversion(no):
    conv = [at(no, lv).conversion for lv in LEVELS]
    assert not_increasing(conv), conv


@pytest.mark.parametrize("no", ["S13", "S14", "S15", "S18", "S19", "S20"])
def test_b7_patience_burdens_do_not_reduce_patience_exits(no):
    exits = [at(no, lv).patience_exit for lv in LEVELS]
    assert not_decreasing(exits), exits


def test_b8_progress_guide_does_not_add_patience_exits():
    exits = [at("S22", lv).patience_exit for lv in LEVELS]
    assert not_increasing(exits), exits


# ---------------------------------------------------------------- C. 묶음

def test_c1_only_the_lowest_of_size_contrast_font_counts():
    ref = at("S01", 1, ("S02", 1)).core()
    for lv in LEVELS[1:]:
        assert at("S01", lv, ("S02", 1)).core() == ref, lv


def test_c2_only_the_higher_of_time_and_quantity_counts():
    ref = at("S11", 1, ("S10", 5)).core()
    for lv in LEVELS[1:]:
        assert at("S11", lv, ("S10", 5)).core() == ref, lv


@pytest.mark.parametrize("s08", [1, 2])
def test_c3_hidden_benefit_never_raises_intent_before_decision(s08):
    r = at("S08", s08, ("S06", 5), ("S12", 1))
    assert not [e for e in r.events if e["outcome"] == "benefit"]
    assert all(e["dM"] <= 0 for e in r.events)                             # 혜택이 아무리 커도 M이 오르지 않음
    assert sum(1 for e in r.events if e["rule_id"] == "E3-S08-HIDDEN") == N_BOTS
    shown = at("S08", 5, ("S06", 5), ("S12", 1))
    assert sum(1 for e in shown.events if e["outcome"] == "benefit" and e["dM"] > 0) == N_BOTS


# ---------------------------------------------------------------- D. 봇 방향 (같은 페이지, 축 단계별)

def _by_level(axis: str, pairs) -> list[float]:
    """(persona_uuid, 값) -> 축 단계 1~5별 평균."""
    acc: dict[int, list[float]] = defaultdict(list)
    for uid, v in pairs:
        acc[LEVEL_OF[axis][uid]].append(float(v))
    assert all(len(acc[lv]) > N_BOTS * 0.03 for lv in LEVELS), {lv: len(acc[lv]) for lv in LEVELS}
    return [sum(acc[lv]) / len(acc[lv]) for lv in LEVELS]


def test_d1_higher_t1_fails_operation_less():
    # D21: 기준을 전부 만족한 버튼(기본 페이지의 cta_join, S01·S02·S03 = 5)에서는 조작 실패가 없다.
    # 그래서 버튼 크기를 3단계로 둔 페이지에서 본다 (검사하는 방향과 단언은 그대로)
    r = at("S01", 3)
    first = [(e["persona_uuid"], e["outcome"] == "fail") for e in r.events
             if e["element_id"] == "cta_join" and e["rule_id"] == "E2-OP"]
    rates = _by_level("T1", first)
    assert not_increasing(rates) and rates[-1] < rates[0], rates


def test_d2_higher_t2_misses_the_cta_less():
    r = run(cta_y=2400.0)                                                   # CTA를 2.7화면 아래로 (도달 깊이가 갈림)
    rates = _by_level("T2", [(s["persona_uuid"], s["end_type"] == "unseen") for s in r.sessions])
    assert not_increasing(rates) and rates[-1] < rates[0], rates


def test_d3_higher_t4_exits_on_patience_more():
    r = run()
    rates = _by_level("T4", [(s["persona_uuid"], s["end_type"] == "exit_patience") for s in r.sessions])
    assert not_decreasing(rates) and rates[-1] > rates[0], rates


def test_d4_higher_t6_gains_more_intent_from_the_same_benefit():
    r = run()
    gains = _by_level("T6", [(e["persona_uuid"], e["dM"]) for e in r.events if e["outcome"] == "benefit"])
    assert all(b > a for a, b in zip(gains, gains[1:])), gains


def test_d5_higher_t7_loses_more_intent_at_privacy_slot():
    r = at("S16", 5)
    drops = _by_level("T7", [(e["persona_uuid"], -e["dM"]) for e in r.events if e["rule_id"] == "E3-S16"])
    assert all(b > a for a, b in zip(drops, drops[1:])), drops


# ---------------------------------------------------------------- D19. 참여 절차 안에서 다시 판단 (패치노트 10-5의 기대 1~4)
# 위의 A~D 검사는 고치지 않았다. 기준 페이지(s1)에는 뒤 단계 버튼이 없어 다시 판단할 자리가 없으므로,
# 뒤 단계마다 넘어가는 버튼(cta)을 하나씩 더한 페이지로 본다. 등급은 여전히 규칙표가 매긴다.

REJUDGE_RULE = "E5-REJUDGE-M"
D19_BUTTONS = ("s1_next", "s2_next", "s3_submit")


@functools.lru_cache(maxsize=None)
def run_d19(levels: tuple = ()) -> Run:
    d = make_doc(levels)
    src = _el(d, "cta_join")
    for eid, step, order, dest in (("s1_next", 1, 13, "funnel_step_2"), ("s2_next", 2, 21, "funnel_step_3"),
                                   ("s3_submit", 3, 32, None)):
        d["elements"].append({**copy.deepcopy(src), "element_id": eid, "phase": "funnel", "step_no": step,
                              "order_idx": order, "bbox": None, "destination": dest})
    return Run(d)


def _rejudge_events(r: Run) -> list[dict]:
    return [e for e in r.events if e["rule_id"] == REJUDGE_RULE]


def test_d19_1_no_intent_drop_in_funnel_means_no_rejudge():
    """기대 1: 참여 절차 안에서 의향이 떨어지지 않으면 다시 판단이 없다 (이벤트 없음, 의향 이탈 없음)."""
    assert not _rejudge_events(run())                                   # 뒤 단계 버튼이 없는 기준 페이지
    assert not _rejudge_events(at("S16", 5))                            # 버튼이 없으면 S16이 높아도 없음 (한계 10-6)
    r = run_d19((("S16", 1),))
    assert r.grade("S16") == 1 and not _rejudge_events(r)
    assert not any(s["end_type"] == "exit_intent" for s in r.sessions)
    heavy_landing = run_d19((("S09", 5), ("S16", 1), ("S17", 5), ("S23", 5)))   # 첫 클릭 전에 깎이는 부담만 큼
    assert not _rejudge_events(heavy_landing)


@pytest.mark.parametrize("no", ["S16", "S17"])
def test_d19_2_raising_s16_or_s17_does_not_raise_conversion(no):
    """기대 2: S16·S17 등급을 올리면 제출이 늘지 않는다."""
    runs = [run_d19(((no, lv),)) for lv in LEVELS]
    assert [r.grade(no) for r in runs] == list(LEVELS)
    conv = [r.conversion for r in runs]
    assert not_increasing(conv), conv
    assert conv[-1] < conv[0], conv


def test_d19_3_higher_t7_exits_on_intent_more_at_high_s16():
    """기대 3: T7이 높은 집단일수록 S16이 높은 페이지에서 의향 이탈이 많다."""
    r = run_d19((("S16", 5),))
    rates = _by_level("T7", [(s["persona_uuid"], s["end_type"] == "exit_intent") for s in r.sessions])
    assert not_decreasing(rates) and rates[-1] > rates[0], rates


def test_d19_4_intent_exits_come_out_of_submits_and_patience_exits():
    """기대 4: 의향 이탈이 생긴 만큼 제출·인내 이탈이 준다. 결말의 합은 봇 수."""
    low, high = run_d19((("S16", 1),)), run_d19((("S16", 5),))
    e_low, e_high = (Counter(s["end_type"] for s in r.sessions) for r in (low, high))
    assert sum(e_low.values()) == sum(e_high.values()) == N_BOTS
    assert e_low["exit_intent"] == 0 and e_high["exit_intent"] > 0
    out = {e["persona_uuid"] for e in _rejudge_events(high) if e["outcome"] == "exit_intent"}
    assert e_high["exit_intent"] == len(out)                            # 의향 이탈은 모두 다시 판단에서 나옴
    assert all(s["end_element_id"] in D19_BUTTONS and s["clicked"] for s in high.sessions if s["persona_uuid"] in out)
    # S16은 참여 절차 안에서만 걸리므로 첫 장에서 끝난 봇(못 봄·미룸)은 그대로, 들어간 봇의 결말만 서로 옮겨 감
    for k in ("unseen", "deferred", "convert_click", "pass_partial"):
        assert e_low[k] == e_high[k], k
    inside = ("convert_submit", "exit_patience", "exit_intent")
    assert sum(e_low[k] for k in inside) == sum(e_high[k] for k in inside)
    assert e_high["convert_submit"] + e_high["exit_patience"] == e_low["convert_submit"] + e_low["exit_patience"] - len(out)


# ---------------------------------------------------------------- D20. S16을 깎는 자리, 전환 직전의 판단 (패치노트 11-5)
# 위의 검사는 고치지 않았다. 가장 민감한 칸이 3단계에 있는 합성 페이지 s4_privacy_late로 본다 (사실 값만 바꿈).

S4 = json.loads((SYN / "s4_privacy_late.json").read_text(encoding="utf-8"))


@functools.lru_cache(maxsize=None)
def run_s4(s16: int = 5, submit_button: bool = True) -> Run:
    d = copy.deepcopy(S4)
    _el(d, "s3_identity")["fields"][0]["data_category"] = {1: "none", 2: "low", 3: "basic", 4: "contact", 5: "high"}[s16]
    if not submit_button:
        d["elements"] = [e for e in d["elements"] if e["element_id"] != "s3_submit"]
    return Run(d)


def test_d20_1_no_intent_drop_means_no_judgment_anywhere():
    for r in (run_s4(1), run_s4(1, False)):
        assert r.grade("S16") == 1
        assert not [e for e in r.events if e["rule_id"] in ("E5-REJUDGE-M", "E5-REJUDGE-END", "E3-S16")]
        assert not any(s["end_type"] == "exit_intent" for s in r.sessions)


def test_d20_3_s16_applies_once_at_the_most_sensitive_field_with_the_usual_amount():
    r = run_s4(5)
    drops = [e for e in r.events if e["rule_id"] == "E3-S16"]
    assert drops and {e["element_id"] for e in drops} == {"s3_identity"}
    assert set(Counter(e["persona_uuid"] for e in drops).values()) == {1}
    t7 = {v["persona_uuid"]: v["values"]["t7_penalty"] for v in r.res.bot_values}
    for e in drops:                                                     # k16 × (등급 - 1)/4 × T7 값
        assert e["dM"] == pytest.approx(-float(P["k16"]) * 1.0 * t7[e["persona_uuid"]], abs=1e-12)


@pytest.mark.parametrize("submit_button", [True, False])
def test_d20_4_intent_exits_happen_only_after_the_sensitive_field(submit_button):
    r = run_s4(5, submit_button)
    where = Counter(s["end_element_id"] for s in r.sessions if s["end_type"] == "exit_intent")
    assert where and set(where) == {"s3_submit" if submit_button else "s3_done"}
    rule = "E5-REJUDGE-M" if submit_button else "E5-REJUDGE-END"
    assert sum(1 for e in r.events if e["rule_id"] == rule and e["outcome"] == "exit_intent") == sum(where.values())
    assert set(Counter(e["persona_uuid"] for e in r.events
                       if e["rule_id"] in ("E5-REJUDGE-M", "E5-REJUDGE-END")).values()) == {1}


@pytest.mark.parametrize("submit_button", [True, False])
def test_d20_5_s16_is_monotone_and_higher_t7_exits_on_intent_more(submit_button):
    runs = [run_s4(lv, submit_button) for lv in LEVELS]
    assert [r.grade("S16") for r in runs] == list(LEVELS)
    conv = [r.conversion for r in runs]
    assert not_increasing(conv) and conv[-1] < conv[0], conv
    rates = _by_level("T7", [(s["persona_uuid"], s["end_type"] == "exit_intent") for s in runs[-1].sessions])
    assert not_decreasing(rates) and rates[-1] > rates[0], rates


@pytest.mark.parametrize("submit_button", [True, False])
def test_d20_6_endings_sum_to_all_bots(submit_button):
    for lv in (1, 5):
        ends = Counter(s["end_type"] for s in run_s4(lv, submit_button).sessions)
        assert sum(ends.values()) == N_BOTS and set(ends) <= set(END_TYPES)
