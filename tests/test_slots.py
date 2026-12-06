"""24슬롯 규칙표 (config/slot_rulebook_v1.csv, src/pipo/slots.py). 예시는 팀원 정의서의 값 (슬롯_필드_대조.md)."""

import csv
import json
from pathlib import Path

import pytest

from pipo.slots import (ELEMENT_SLOT_IDS, NO_LEVEL1_SLOTS, PAGE_SLOT_IDS, SLOTS, grade_slots,
                        load_slot_rulebook)

ROOT = Path(__file__).resolve().parents[1]
RULEBOOK = ROOT / "config" / "slot_rulebook_v1.csv"
RULES = load_slot_rulebook(RULEBOOK)
VP = {"w": 1440, "h": 900}


def doc(elements=(), **top):
    d = {"schema_version": "v1", "page_id": "p", "viewport": dict(VP), "page_height_px": 4000,
         "elements": [dict({"order_idx": i, "phase": "landing"}, **e) for i, e in enumerate(elements)]}
    d.update(top)
    return d


def el_grade(slot, **e):
    e.setdefault("element_id", "e1")
    g = grade_slots(doc([e]), RULES).elements.get("e1", {}).get(slot)
    return g.level if g else None


def page_grade(slot, elements=(), **top):
    els = [dict({"element_id": f"e{i}"}, **e) for i, e in enumerate(elements)]
    g = grade_slots(doc(els, **top), RULES).page.get(slot)
    return g.level if g else None


CTA = {"kind": "cta", "interactive": True}


# ---------- 규칙표 형식 ----------

def test_rulebook_rows_have_five_columns_and_known_slots():
    with open(RULEBOOK, encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0] == ["rule_id", "grade_id", "pattern", "grade", "rationale"]
    assert all(len(r) == 5 for r in rows), [r[0] for r in rows if len(r) != 5]
    assert len(SLOTS) == 24 and len(ELEMENT_SLOT_IDS) + len(PAGE_SLOT_IDS) == 24


@pytest.mark.parametrize("slot", [sid for _, sid, _ in SLOTS])
def test_every_slot_has_levels(slot):
    levels = {int(r.grade) for r in RULES if r.grade_id == slot}
    want = {2, 3, 4, 5} if slot in NO_LEVEL1_SLOTS else {1, 2, 3, 4, 5}
    assert levels == want


def test_every_rule_names_its_basis():
    assert all(r.rationale for r in RULES)
    assert all("설계 가정" in r.rationale or "WCAG" in r.rationale for r in RULES)


def test_unknown_slot_rejected(tmp_path):
    p = tmp_path / "r.csv"
    p.write_text("rule_id,grade_id,pattern,grade,rationale\nX,cta_ident,kind=cta,3,x\n", encoding="utf-8")
    with pytest.raises(ValueError, match="모르는 슬롯"):
        load_slot_rulebook(p)


def test_package_copy_matches():
    assert (ROOT / "src" / "pipo" / "config" / "slot_rulebook_v1.csv").read_bytes() == RULEBOOK.read_bytes()


# ---------- 스키마: 새 필드는 선택 항목 ----------

def test_new_fields_pass_schema():
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((ROOT / "schemas" / "page_facts_v1.json").read_text(encoding="utf-8"))
    d = doc([
        dict(CTA, element_id="c", label="쿠폰 즉시 발급받기", context_switch="app_install",
             label_cues={"action": True, "object": True, "result": True, "info_only": False, "mismatch": None},
             fields=[{"name": "tel1", "type": "tel", "required": True, "group": "phone", "data_category": "contact"}]),
        {"element_id": "b", "kind": "benefit", "material": True, "reveal_via": "expand", "repeat_n": 3,
         "benefit": {"type": "lottery", "amount_krw": 10000, "odds_disclosed": False, "paid_after_hours": 720},
         "urgency": "limited_qty", "urgency_detail": {"remaining": 50, "supply_total": 1000, "remaining_hours": 1.6},
         "social_proof": {"type": "count", "count": 12350, "rating": None, "has_basis": True, "source_link": False},
         "progress": "step_partial"},
        {"element_id": "m", "kind": "modal", "modal": {"blocking": True, "dismissible": True, "reappears": False}},
    ], capture_status="complete", min_spend_krw=0, auth={"type": "signup", "count": 1},
        tasks={"simple": 5, "short_text": 2, "long_text": 0},
        conditions=[{"type": "min_purchase", "text": "3만 원 이상 구매 시"}],
        invite={"share_required": True, "invite_count": 0, "invitee_action": None}, required_hscroll_px=0)
    errors = list(jsonschema.Draft202012Validator(schema).iter_errors(d))
    assert errors == []


# ---------- 요소 슬롯 ----------

@pytest.mark.parametrize("short, level", [(23, 1), (24, 2), (31.9, 2), (32, 3), (44, 4), (55, 4), (56, 5)])
def test_s01_cta_size_boundaries(short, level):
    assert el_grade("cta_size", **CTA, bbox=[0, 100, 300, short]) == level


def test_s01_to_s05_skip_plain_buttons():
    """탭·필터·공유 버튼(kind=button)은 CTA 슬롯 대상 아님 (팀장 피드백 1)."""
    e = {"kind": "button", "bbox": [0, 100, 300, 60], "contrast": 10, "font_px": 20}
    assert grade_slots(doc([dict(e, element_id="e1")]), RULES).elements.get("e1") is None


@pytest.mark.parametrize("font_px, weight, contrast, level", [
    (16, 400, 4.5, 4), (16, 400, 7, 5), (16, 400, 2.5, 2), (16, 400, 1.9, 1),
    (24, 400, 3, 4), (24, 400, 4.5, 5), (19, 700, 3.2, 4), (24, 400, 1.6, 2), (24, 400, 1.2, 1),
])
def test_s02_contrast_normal_and_large_text(font_px, weight, contrast, level):
    assert el_grade("cta_contrast", **CTA, font_px=font_px, font_weight=weight, contrast=contrast) == level


def test_s02_unknown_contrast_no_grade():
    assert el_grade("cta_contrast", **CTA, font_px=16, contrast=None) is None


@pytest.mark.parametrize("px, level", [(11, 1), (12, 2), (14, 3), (16, 4), (18, 5)])
def test_s03_font_size(px, level):
    assert el_grade("cta_font_size", **CTA, font_px=px) == level


@pytest.mark.parametrize("y, sticky, level", [
    (800, False, 5),     # 아래 끝 850 < 900: 첫 화면
    (880, False, 4),     # 930 → 30px 스크롤
    (2000, False, 3),    # 2050 - 900 = 1150 → 1.28화면
    (3500, False, 2),    # 3550 - 900 = 2650 → 2.94화면
    (800, True, 5),
])
def test_s04_cta_access(y, sticky, level):
    assert el_grade("cta_access", **CTA, bbox=[0, y, 300, 50], sticky=sticky) == level


def test_s04_more_than_three_screens():
    assert el_grade("cta_access", **CTA, bbox=[0, 3700, 300, 50]) == 1


@pytest.mark.parametrize("cues, level", [
    ({"action": True, "object": True, "result": True}, 5),     # 쿠폰 즉시 발급받기
    ({"action": True, "object": True}, 4),                     # 이벤트 응모하기
    ({"action": True}, 3),                                     # 참여하기
    ({"action": False, "info_only": True}, 2),                 # 자세히 보기
    ({"action": False}, 1),                                    # 확인
    ({"action": True, "object": True, "result": True, "mismatch": True}, 1),
])
def test_s05_cta_clarity(cues, level):
    assert el_grade("cta_clarity", **CTA, label_cues=cues) == level


def test_s06_price_example_from_definition():
    """정상가 100,000 · 판매가 70,000 · 30% 할인: 실제 할인액 30,000원 = 4단계. 같은 혜택의 율로 두 번 세지 않음."""
    assert el_grade("benefit_value", kind="benefit", benefit={"type": "fixed", "amount_krw": 30000, "rate_pct": 30}) == 4
    assert el_grade("benefit_value", kind="benefit", benefit={"type": "rate", "rate_pct": 30}) == 4
    assert el_grade("benefit_value", kind="benefit", benefit={"type": "fixed", "amount_krw": 999}) == 1
    assert el_grade("benefit_value", kind="text", benefit=None) is None


@pytest.mark.parametrize("benefit, level", [
    ({"type": "fixed", "amount_krw": 10000}, 5),
    ({"type": "rate", "rate_pct": 10, "cap_krw": 5000}, 5),   # 상한 있는 확정 할인은 추첨 아님
    ({"type": "min", "amount_krw": 1000}, 4),
    ({"type": "max", "amount_krw": 10000}, 3),
    ({"type": "lottery", "amount_krw": 10000, "odds_disclosed": True}, 2),
    ({"type": "lottery", "amount_krw": 10000}, 1),
])
def test_s07_certainty(benefit, level):
    assert el_grade("benefit_certainty", kind="benefit", benefit=benefit) == level


@pytest.mark.parametrize("extra, level", [
    ({"reveal_via": "after_submit"}, 1), ({"reveal_via": "next_page"}, 2), ({"phase": "funnel", "bbox": [0, 0, 10, 10]}, 2),
    ({"reveal_via": "expand", "bbox": [0, 100, 10, 10]}, 3), ({"bbox": [0, 2000, 10, 10]}, 4), ({"bbox": [0, 100, 10, 10]}, 5),
])
def test_s08_disclosure(extra, level):
    assert el_grade("benefit_disclosure", kind="notice", material=True, **extra) == level


def test_s08_needs_material_condition():
    assert el_grade("benefit_disclosure", kind="notice", bbox=[0, 100, 10, 10]) is None


@pytest.mark.parametrize("hours, level", [(1 + 38 / 60, 5), (23.9, 5), (24, 4), (167, 4), (168, 3), (719, 3), (720, 2),
                                          (0, None), (-5, None)])
def test_s10_time_urgency(hours, level):
    assert el_grade("time_urgency", kind="text", urgency="deadline", urgency_detail={"remaining_hours": hours}) == level


@pytest.mark.parametrize("rem, total, level", [(50, 1000, 5), (51, 1000, 4), (200, 1000, 4), (500, 1000, 3), (501, 1000, 2),
                                               (0, 1000, None), (100, None, None)])
def test_s11_quantity_scarcity(rem, total, level):
    """'100개 남음'만으로는 비율을 모름 → 등급 없음."""
    assert el_grade("quantity_scarcity", kind="text", urgency="limited_qty",
                    urgency_detail={"remaining": rem, "supply_total": total}) == level


@pytest.mark.parametrize("sp, level", [
    ({"type": "qualitative"}, 2), ({"type": "count", "count": 12350}, 3),
    ({"type": "count", "count": 12350, "has_basis": True}, 4), ({"type": "review", "source_link": True}, 5),
])
def test_s12_social_proof(sp, level):
    assert el_grade("social_proof", kind="text", social_proof=sp) == level


@pytest.mark.parametrize("progress, level", [("none", 1), ("text", 2), ("step_partial", 3), ("step", 4), ("percent", 4),
                                             ("percent_remaining", 5)])
def test_s22_progress(progress, level):
    assert el_grade("progress_guide", kind="guide", progress=progress) == level


@pytest.mark.parametrize("hours, level", [(0, 1), (24, 2), (168, 3), (720, 4), (721, 5)])
def test_s24_reward_delay(hours, level):
    """정의서 예: 참여 완료 30일 후 = 4단계."""
    assert el_grade("reward_delay", kind="benefit", benefit={"type": "fixed", "amount_krw": 5000,
                                                             "paid_after_hours": hours}) == level


# ---------- 페이지 슬롯 ----------

@pytest.mark.parametrize("spend, level", [(0, 1), (9999, 2), (20000, 3), (50000, 4), (100000, 5)])
def test_s09_purchase_burden(spend, level):
    """정의서 예: 타임딜 판매가 20,000원 = 3단계."""
    assert page_grade("purchase_burden", min_spend_krw=spend) == level


def test_s09_unknown_spend_no_grade():
    assert page_grade("purchase_burden") is None


def test_s13_funnel_steps_and_partial_capture():
    funnel = [{"kind": "text", "phase": "funnel", "step_no": n} for n in (1, 2, 3)]
    assert page_grade("funnel_steps", funnel) == 3
    assert page_grade("funnel_steps", funnel, capture_status="partial") is None
    assert page_grade("funnel_steps") == 1


def test_s14_required_fields_examples():
    a = [{"kind": "form", "fields": [{"name": "email", "required": True}, {"name": "pw", "required": True}]}]
    assert page_grade("required_fields", a) == 2          # 회원가입 A: 필수 2개
    phone = [{"kind": "form", "fields": [{"name": f"tel{i}", "required": True, "group": "phone"} for i in range(3)]
              + [{"name": "nick", "required": False}]}]
    assert page_grade("required_fields", phone) == 2      # 전화번호 3칸 = 1개
    b = [{"kind": "form", "fields": [{"name": n, "required": True} for n in "abcdefgh"]}]
    assert page_grade("required_fields", b) == 5          # 회원가입 B: 8개
    auth_only = [{"kind": "auth", "fields": [{"name": "id", "required": True}, {"name": "pw", "required": True}]}]
    assert page_grade("required_fields", auth_only) == 1  # 인증 입력은 S15로


@pytest.mark.parametrize("auth, level", [({"type": "none"}, 1), ({"type": "session"}, 2), ({"type": "simple_cert"}, 3),
                                         ({"type": "signup", "count": 1}, 4), ({"type": "login", "count": 2}, 5)])
def test_s15_auth(auth, level):
    assert page_grade("auth_burden", auth=auth) == level


def test_s16_privacy():
    f = lambda *cats: [{"kind": "form", "fields": [{"name": f"f{i}", "required": True, "data_category": c}
                                                   for i, c in enumerate(cats)]}]
    assert page_grade("privacy_burden", f("basic", "contact")) == 4
    assert page_grade("privacy_burden", f("high")) == 5
    assert page_grade("privacy_burden") == 1                       # 입력 칸 없음
    unknown = [{"kind": "form", "fields": [{"name": "x", "required": True}]}]
    assert page_grade("privacy_burden", unknown) is None           # 범주 모르는 필수 항목
    assert page_grade("privacy_burden", unknown + f("high")) == 5  # 이미 최고 등급이면 확정


def test_s17_context_switch():
    assert page_grade("context_switch", [dict(CTA, destination="in_place")]) == 1
    assert page_grade("context_switch", [dict(CTA, destination="external")]) is None
    assert page_grade("context_switch", [dict(CTA, destination="external", context_switch="other_site")]) == 3
    assert page_grade("context_switch", [{"kind": "app_install", "context_switch": "app_install"}]) == 5
    # D18: 어디로 가는지 모르는 참여 요소가 있거나 참여 요소가 없으면 "전환 없음"으로 확정하지 않음
    assert page_grade("context_switch") is None
    assert page_grade("context_switch", [dict(CTA, phase="landing")]) is None
    assert page_grade("context_switch", [dict(CTA, phase="landing", destination="unknown")]) is None
    assert page_grade("context_switch", [dict(CTA, phase="landing", destination="funnel_step_1")]) == 1
    assert page_grade("context_switch", [dict(CTA, phase="landing", context_switch="same_tab")]) == 1
    assert page_grade("context_switch", [dict(CTA, phase="landing", destination="funnel_step_1"),
                                         dict(CTA, phase="funnel", step_no=1)]) == 1       # 뒤 단계는 단계 순서로 넘어감
    assert page_grade("context_switch", [dict(CTA, phase="landing", destination="funnel_step_1"),
                                         dict(CTA, phase="funnel", step_no=1, destination="unknown")]) is None
    assert page_grade("context_switch", [dict(CTA, destination="unknown"),
                                         dict(CTA, destination="external", context_switch="app_install")]) == 5


def test_d18_unmeasured_fields_are_not_confirmed_as_none():
    """D18: 입력 칸이 있는데 필수 여부·개인정보 종류를 못 읽었으면 S14·S16을 1단계로 확정하지 않는다."""
    fld = lambda **x: [{"kind": "form", "fields": [dict({"name": "f"}, **x)]}]
    assert page_grade("required_fields") == 1 and page_grade("privacy_burden") == 1          # 입력 칸이 없음
    assert page_grade("required_fields", fld(required=False)) == 1                           # 쟀고 필수 아님
    assert page_grade("privacy_burden", fld(required=False)) == 1
    assert page_grade("required_fields", fld(required=None)) is None                         # 필수인지 모름
    assert page_grade("privacy_burden", fld(required=None)) is None                          # 종류도 모름
    assert page_grade("privacy_burden", fld(required=None, data_category="high")) is None    # 필수라면 5, 아니면 1
    assert page_grade("privacy_burden", fld(required=None, data_category="none")) == 1       # 필수여도 1
    both = [{"kind": "form", "fields": [{"name": "a", "required": True, "data_category": "contact"},
                                        {"name": "b", "required": None, "data_category": "basic"}]}]
    assert page_grade("privacy_burden", both) == 4                                           # 모르는 칸이 더 높지 않음
    assert page_grade("required_fields", both) == 2                                          # 확인된 필수 칸만 셈


@pytest.mark.parametrize("tasks, level", [
    ({"simple": 5, "short_text": 2, "long_text": 0}, 3),   # 정의서 작업량 시뮬레이션: 9단위 = 3
    ({"simple": 5}, 3),                                    # 설문 A 5문항
    ({"simple": 30}, 5),                                   # 설문 B 30문항
    ({"simple": 1}, 1), ({"long_text": 1}, 2),
])
def test_s18_task_units(tasks, level):
    assert page_grade("task_complexity", tasks=tasks) == level


def test_s19_conditions_deduplicated():
    c = [{"type": "min_purchase", "text": "3만 원 이상"}] * 3 + [{"type": "eligibility", "text": "신규 회원"}]
    assert page_grade("condition_burden", conditions=c) == 2
    assert page_grade("condition_burden", conditions=[]) == 1


def test_s20_modals():
    m = lambda **x: {"kind": "modal", "modal": x}
    assert page_grade("modal_friction") is None                       # D18: 팝업을 확인했다는 표시가 없으면 못 잰 것
    assert page_grade("modal_friction", modal_checked=None) is None
    assert page_grade("modal_friction", modal_checked=True) == 1      # 확인했고 없음
    assert page_grade("modal_friction", [m(blocking=False)], modal_checked=True) == 2
    assert page_grade("modal_friction", [m(blocking=False)]) == 2
    assert page_grade("modal_friction", [m(blocking=True, dismissible=True)]) == 3
    assert page_grade("modal_friction", [m(blocking=True)] * 2) == 4
    assert page_grade("modal_friction", [m(blocking=True, reappears=True)]) == 5


@pytest.mark.parametrize("px, level", [(0, 1), (720, 2), (1440, 3), (2880, 4), (2881, 5)])
def test_s21_horizontal(px, level):
    assert page_grade("horizontal_friction", required_hscroll_px=px) == level


@pytest.mark.parametrize("invite, level", [
    ({"share_required": False, "invite_count": 0}, 1), ({"share_required": True, "invite_count": 0}, 2),
    ({"invite_count": 1}, 3), ({"invite_count": 3}, 4), ({"invite_count": 5, "invitee_action": "signup"}, 5),
])
def test_s23_social_dependency(invite, level):
    assert page_grade("social_dependency", invite=invite) == level


# ---------- 실제 정답지: 새 필드 없이도 돈다 ----------

def test_existing_fixture_grades_without_new_fields():
    d = json.loads((ROOT / "fixtures" / "face_signup_elements.json").read_text(encoding="utf-8"))
    g = grade_slots(d, RULES)
    assert g.elements                                   # 크기·대비·글자·위치 같은 지금 사실로 매겨지는 슬롯이 있음
    assert "purchase_burden" not in g.page              # 사실이 없으면 등급 없음 (숫자로 채우지 않음)
    assert g == grade_slots(d, RULES)                   # 같은 입력 → 같은 결과
