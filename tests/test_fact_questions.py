"""사실 확인 화면: 질문별 답이 올바른 facts_patch_v1 JSON이 되는지. 화면(Streamlit)은 띄우지 않음."""
import copy
import json
from pathlib import Path

import pytest

from pipo.app import fact_questions as Q
from pipo.facts_patch import apply_patch, validate_patch
from pipo.harness_adapter import schema_errors
from pipo.page import load_rulebook

ROOT = Path(__file__).parents[1]
RULES = load_rulebook(ROOT / "config/slot_rulebook_v1.csv")


@pytest.fixture()
def doc():
    """합성 페이지 s1에서 사람이 답할 수 있는 사실을 전부 '못 읽음'으로 되돌린 문서."""
    d = json.loads((ROOT / "fixtures/synthetic/s1_slots_base.json").read_text(encoding="utf-8"))
    for key in ("min_spend_krw", "auth", "tasks", "conditions", "invite", "modal_checked"):
        d[key] = None
    for e in d["elements"]:
        for f in e.get("fields") or []:
            f["required"] = None
        if e.get("kind") in ("cta", "auth", "app_install"):
            e["context_switch"], e["destination"] = None, "unknown"
        if isinstance(e.get("benefit"), dict):
            e["benefit"]["paid_after_hours"] = None
    d["elements"] = [e for e in d["elements"] if e.get("kind") != "modal"]
    d["x_condition_candidates"] = [{"element_id": "x", "page_index": 0, "text": "1인 1회 참여"},
                                   {"element_id": "y", "page_index": 0, "text": "5만원 이상 구매 시"}]
    return d


def patch_for(doc, answers):
    qs = Q.questions(doc, RULES)
    patch = Q.build_patch(qs, answers)
    if patch is not None:
        validate_patch(patch)
        merged, _ = apply_patch(doc, patch)
        assert schema_errors(merged) == []
        assert Q.check_patch(doc, patch, qs)[1] == []
    return qs, patch


def q_of(qs, qid):
    return next(q for q in qs if q["id"] == qid)


def test_every_question_defaults_to_unknown_and_adds_nothing(doc):
    qs, patch = patch_for(doc, {})
    assert {q["id"] for q in qs} == {"min_spend", "auth", "fields", "context", "tasks", "conditions", "modal", "invite", "payout"}
    assert patch is None                      # 모두 "모르겠어요" = 덧붙일 사실 없음
    explicit = {q["id"]: Q.UNKNOWN for q in qs}
    assert Q.build_patch(qs, explicit) is None


def test_confirmed_slots_are_not_asked():
    full = json.loads((ROOT / "fixtures/synthetic/s1_slots_base.json").read_text(encoding="utf-8"))
    missing = set(Q.unconfirmed(full, RULES))
    assert all(set(q["slots"]) & missing for q in Q.questions(full, RULES))


def test_min_spend(doc):
    assert patch_for(doc, {"min_spend": "none"})[1]["page"] == {"min_spend_krw": 0}
    assert patch_for(doc, {"min_spend": "amount", "min_spend_amount": 300000})[1]["page"] == {"min_spend_krw": 300000}
    with pytest.raises(Q.AnswerError) as err:
        patch_for(doc, {"min_spend": "amount", "min_spend_amount": 0})
    assert "최소 얼마" in str(err.value)       # 어느 질문의 답이 문제인지 알려 줌


def test_auth(doc):
    assert patch_for(doc, {"auth": "identity"})[1]["page"] == {"auth": {"type": "identity", "count": None}}
    assert patch_for(doc, {"auth": "none"})[1]["page"] == {"auth": {"type": "none", "count": 0}}


def test_fields_required(doc):
    qs = Q.questions(doc, RULES)
    items = q_of(qs, "fields")["items"]
    assert len(items) >= 2
    a, b = items[0], items[1]
    patch = patch_for(doc, {a["id"]: "required", b["id"]: "optional"})[1]
    got = {(eid, f["name"]): f["required"] for eid, add in patch["elements"].items() for f in add["fields"]}
    assert got == {(a["element_id"], a["name"]): True, (b["element_id"], b["name"]): False}
    assert "page" not in patch


def test_context_switch(doc):
    qs = Q.questions(doc, RULES)
    item = q_of(qs, "context")["items"][0]
    patch = patch_for(doc, {item["id"]: "new_tab"})[1]
    assert patch["elements"] == {item["element_id"]: {"context_switch": "new_tab"}}


def test_tasks(doc):
    assert patch_for(doc, {"tasks": "none"})[1]["page"] == {"tasks": {"simple": 0, "short_text": 0, "long_text": 0}}
    patch = patch_for(doc, {"tasks": "some", "tasks_simple": 2, "tasks_long_text": 1})[1]
    assert patch["page"] == {"tasks": {"simple": 2, "short_text": 0, "long_text": 1}}
    with pytest.raises(Q.AnswerError):
        patch_for(doc, {"tasks": "some"})


def test_conditions(doc):
    assert patch_for(doc, {"conditions": "none"})[1]["page"] == {"conditions": []}
    patch = patch_for(doc, {"conditions": "confirmed", "conditions_extra": 3})[1]
    texts = [c["text"] for c in patch["page"]["conditions"]]
    assert len(texts) == 3 and len(set(texts)) == 3 and all("원문 없음" in x for x in texts)
    assert all(c["type"] is None for c in patch["page"]["conditions"])
    with pytest.raises(Q.AnswerError):
        patch_for(doc, {"conditions": "confirmed"})


def test_modal(doc):
    assert patch_for(doc, {"modal": "none"})[1]["page"] == {"modal_checked": True}


def test_invite(doc):
    assert patch_for(doc, {"invite": "none"})[1]["page"]["invite"] == {"share_required": False, "invite_count": 0, "invitee_action": None}
    assert patch_for(doc, {"invite": "share"})[1]["page"]["invite"] == {"share_required": True, "invite_count": 0, "invitee_action": None}
    assert patch_for(doc, {"invite": "invite", "invite_count": 3})[1]["page"]["invite"] == {"share_required": None, "invite_count": 3, "invitee_action": None}


def test_payout(doc):
    qs = Q.questions(doc, RULES)
    ids = q_of(qs, "payout")["element_ids"]
    patch = patch_for(doc, {"payout": "168"})[1]
    assert patch["elements"] == {eid: {"benefit": {"paid_after_hours": 168}} for eid in ids}


def test_answers_confirm_slots_and_never_grade(doc):
    """답한 슬롯은 미확인에서 빠지고, 답에는 등급이 들어가지 않는다. 원본 문서는 바뀌지 않는다."""
    before = copy.deepcopy(doc)
    qs, patch = patch_for(doc, {"min_spend": "none", "auth": "login", "tasks": "none", "conditions": "none",
                                "modal": "none", "invite": "none", "payout": "0"})
    assert doc == before
    merged, n = apply_patch(doc, patch)
    left = set(Q.unconfirmed(merged, RULES))
    assert not left & {"S09", "S15", "S18", "S19", "S20", "S23", "S24"}
    assert "grade" not in json.dumps(patch) and "level" not in json.dumps(patch)
    assert n == Q.check_patch(doc, patch, qs)[0] > 0
    names = Q.unaskable(doc, RULES, qs)
    assert all(not name.startswith("S") for name in names)      # 화면에는 슬롯 번호가 아니라 쉬운 이름


# ---------------------------------------------------------------- 묶음 선택, 숫자만 넣은 조건, 저장한 답, 답 파일 (2026-12-04)

def test_questions_are_ordered_by_weight(doc):
    order = [q["id"] for q in Q.questions(doc, RULES)]
    assert order[:5] == ["fields", "min_spend", "conditions", "auth", "context"]
    assert Q.progress(Q.questions(doc, RULES), {})[0] == 0


def test_group_choice_expands_to_every_field_in_the_step(doc):
    qs = Q.questions(doc, RULES)
    fq = q_of(qs, "fields")
    g = max(fq["groups"], key=lambda x: len(x["items"]))
    assert len(g["items"]) >= 2 and g["id"].startswith("fgroup:")
    patch = patch_for(doc, {g["id"]: "all_required"})[1]
    got = [f for add in patch["elements"].values() for f in add["fields"]]
    assert [f["name"] for f in got] == [it["name"] for it in g["items"]] and all(f["required"] is True for f in got)
    patch = patch_for(doc, {g["id"]: "all_optional", g["items"][0]["id"]: "required"})[1]      # 한 번에 고른 답이 칸의 옛 답보다 먼저
    assert all(f["required"] is False for add in patch["elements"].values() for f in add["fields"])
    first = g["items"][0]
    patch = patch_for(doc, {g["id"]: "each", first["id"]: "required"})[1]                      # 하나씩 고르기: 답한 칸만
    assert patch["elements"] == {first["element_id"]: {"fields": [{"name": first["name"], "required": True}]}}
    assert patch_for(doc, {g["id"]: "each"})[1] is None


def test_all_buttons_same_screen_and_one_override(doc):
    qs = Q.questions(doc, RULES)
    items = q_of(qs, "context")["items"]
    patch = patch_for(doc, {Q.CONTEXT_ALL: "same_tab", items[0]["id"]: "new_tab"})[1]
    got = {eid: add["context_switch"] for eid, add in patch["elements"].items()}
    assert got[items[0]["element_id"]] == "new_tab"
    assert all(got[it["element_id"]] == "same_tab" for it in items[1:]) and len(got) == len(items)


def test_condition_count_can_be_a_number_alone(doc):
    patch = patch_for(doc, {"conditions": "confirmed", "conditions_extra": 13})[1]
    assert len(patch["page"]["conditions"]) == 13
    merged, _ = apply_patch(doc, patch)
    from pipo import slots as S
    assert S.page_slot_facts(merged)["condition_count"] == 13
    row = next(r for r in Q.summary(Q.questions(doc, RULES), {"conditions": "confirmed", "conditions_extra": 13})
               if r["question"] == "참여 조건의 수")
    assert row == {"question": "참여 조건의 수", "answer": "13개", "answered": True}


def test_saved_answers_come_back_only_for_matching_questions(doc):
    qs = Q.questions(doc, RULES)
    g = max(q_of(qs, "fields")["groups"], key=lambda x: len(x["items"]))
    ctx = q_of(qs, "context")["items"][0]
    answers = {g["id"]: "all_required", "min_spend": "amount", "min_spend_amount": 300000, ctx["id"]: "new_tab",
               "conditions": "confirmed", "conditions_extra": 13, "auth": Q.UNKNOWN}
    kept, dropped = Q.match_answers(qs, answers)
    assert kept == answers and dropped == 0                       # 같은 페이지: 전부 다시 채워짐
    assert Q.build_patch(qs, kept) == Q.build_patch(qs, answers)
    # 질문 목록이 달라진 경우 (하네스 버전이 바뀜): 칸 이름과 버튼 id가 바뀌고 최소 지출은 자동으로 읽힘
    changed = copy.deepcopy(doc)
    changed["min_spend_krw"] = 0
    for e in changed["elements"]:
        if e["element_id"] == ctx["element_id"]:
            e["element_id"] = "renamed_button"
    old = {**answers, "field:gone:옛 칸": "required"}
    kept, dropped = Q.match_answers(Q.questions(changed, RULES), old)
    assert kept == {g["id"]: "all_required", "conditions": "confirmed", "conditions_extra": 13, "auth": Q.UNKNOWN}
    assert dropped == 3                                           # 최소 지출, 버튼 하나, 없어진 칸 (금액 칸은 딸린 값)


def test_answer_file_round_trip_and_mismatch_report(doc):
    qs = Q.questions(doc, RULES)
    g = max(q_of(qs, "fields")["groups"], key=lambda x: len(x["items"]))
    ctx = q_of(qs, "context")["items"]
    answers = {g["id"]: "all_required", "min_spend": "amount", "min_spend_amount": 300000, Q.CONTEXT_ALL: "same_tab",
               ctx[0]["id"]: "new_tab", "conditions": "confirmed", "conditions_extra": 13,
               "modal": "none", "invite": "none"}
    patch = Q.build_patch(qs, answers)
    assert "answers" not in patch                                 # 내려받는 답 파일: 사실만
    back, problems, notes = Q.answers_from_patch(qs, json.loads(json.dumps(patch)))
    assert problems == [] and notes == [] and Q.build_patch(qs, back) == patch
    assert back[g["id"]] == "all_required" and back["conditions_extra"] == 13
    # 다른 페이지의 답 파일: 없는 요소·칸, 묻지 않는 항목을 말해 주고 그 답은 넣지 않음
    other = {"schema_version": "facts-patch-v1", "page": {"min_spend_krw": 0, "required_hscroll_px": 0},
             "elements": {"nope": {"context_switch": "new_tab", "fields": [{"name": "없는 칸", "required": True}]}}}
    confirmed = copy.deepcopy(doc)
    confirmed["min_spend_krw"] = 50000
    back, problems, _ = Q.answers_from_patch(Q.questions(confirmed, RULES), other)
    assert back == {} and len(problems) == 4
    assert any("최소 지출" in x for x in problems) and any("없는 칸" in x for x in problems) and any("nope" in x for x in problems)


def test_answer_record_goes_into_the_facts_and_does_not_change_grades(doc):
    """record=True: 무엇을 답했는지가 x_confirmed_answers로 남는다. 답이 전부 모르겠어요여도 기록은 남고 사실은 그대로."""
    qs = Q.questions(doc, RULES)
    plain = Q.build_patch(qs, {"min_spend": "amount", "min_spend_amount": 300000})
    rec = Q.build_patch(qs, {"min_spend": "amount", "min_spend_amount": 300000}, record=True)
    validate_patch(rec)
    a, na = apply_patch(doc, plain)
    b, nb = apply_patch(doc, rec)
    assert na == nb == 1 and schema_errors(b) == []
    rows = b.pop("x_confirmed_answers")
    assert a == b
    assert {"question": "최소 지출", "answer": "300,000원", "answered": True} in rows
    assert sum(not r["answered"] for r in rows) == len(rows) - 1
    empty = Q.build_patch(qs, {}, record=True)
    merged, n = apply_patch(doc, empty)
    assert n == 0 and merged["warnings"] == (doc.get("warnings") or []) and not any(r["answered"] for r in merged["x_confirmed_answers"])
    assert Q.unconfirmed(merged, RULES) == Q.unconfirmed(doc, RULES)


# ---------------------------------------------------------------- 조건 수는 숫자만 (2026-12-05)

def test_condition_sentences_never_reach_the_answers(doc):
    """후보 문장은 화면에서 읽기만 한다: 패치, 답 기록, 내려받는 답 파일 어디에도 원문이 없다."""
    qs = Q.questions(doc, RULES)
    assert q_of(qs, "conditions")["candidates"] == ["1인 1회 참여", "5만원 이상 구매 시"]
    answers = {"conditions": "confirmed", "conditions_extra": 2}
    for patch in (Q.build_patch(qs, answers), Q.build_patch(qs, answers, record=True)):
        text = json.dumps(patch, ensure_ascii=False)
        assert "1인 1회 참여" not in text and "5만원 이상 구매 시" not in text
        assert len(patch["page"]["conditions"]) == 2


def test_old_checked_sentences_become_a_number(doc):
    """옛 답(문장 체크 + 넣은 수): 조건 수 = 넣은 수 + 체크한 수로 옮긴다. 옛 답 파일의 문장도 수로만."""
    old = {"conditions": "confirmed", "conditions_extra": 11, "cond:3f2a": True, "cond:9b1c": True, "cond:0000": False, "min_spend": "none"}
    new, moved = Q.migrate_answers(old)
    assert moved == 2 and new == {"conditions": "confirmed", "conditions_extra": 13, "min_spend": "none"}
    assert Q.migrate_answers(new) == (new, 0)
    qs = Q.questions(doc, RULES)
    assert Q.match_answers(qs, new) == (new, 0)
    assert len(Q.build_patch(qs, new)["page"]["conditions"]) == 13
    old_file = {"schema_version": "facts-patch-v1", "page": {"conditions": [
        {"type": None, "text": "1인 1회 참여"}, {"type": None, "text": "다른 페이지의 문장"}, {"type": None, "text": "직접 확인한 조건 1 (원문 없음)"}]}}
    back, problems, notes = Q.answers_from_patch(qs, old_file)
    assert back == {"conditions": "confirmed", "conditions_extra": 3} and problems == []
    assert len(notes) == 1 and "조건 문장 2개" in notes[0] and "3개" in notes[0]
    assert "1인 1회 참여" not in json.dumps(Q.build_patch(qs, back, record=True), ensure_ascii=False)
