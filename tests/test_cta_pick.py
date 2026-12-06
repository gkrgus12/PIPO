"""참여 버튼을 못 찾은 페이지: 후보 중에 사람이 고르기 -> 사실 덧붙이기 -> 계산, "이 중에 없음"일 때의 리포트 문구.

요소 사실은 손으로 만든 작은 합성 문서다 (하네스가 참여 버튼을 0개로 읽고 후보 3개를 남긴 꼴). 실제 페이지는 쓰지 않는다.
버튼 글자("지금 만나보기" 등)는 참여 낱말 목록에 없는 말이고, 목록에 더하지 않는다.
"""
import copy
import json

import pytest
from conftest import RULEBOOK, synthetic_bots

from pipo.app import fact_questions as Q
from pipo.engine import simulate
from pipo.facts_patch import FactsPatchError, apply_patch, validate_patch
from pipo.page import build_page, load_rulebook
from pipo.rng import RngDice

RULES = load_rulebook(RULEBOOK)


def _el(eid, kind, text, y, **kw):
    base = {"element_id": eid, "order_idx": 0, "phase": "landing", "step_no": None, "kind": kind, "text": text, "text_chars": len(text),
            "bbox": [384, y, 335, 56], "sticky": False, "interactive": False, "interaction": "none", "font_px": 18, "font_weight": 700,
            "fg": "#ffffff", "bg": "#163a69", "contrast": 11.2, "urgency": "none", "benefit": None, "fields": None,
            "source": "dom", "evidence": ["DOM x"], "y_top_pct": y / 1500}
    base.update(kw)
    if kind in ("button", "link"):
        base.setdefault("label", text)
    return base


def no_cta_doc():
    els = [_el("h", "hero", "푸른결 겨울 새 컬렉션", 120),
           _el("go", "link", "지금 만나보기", 290, destination="external"),
           _el("stores", "link", "매장 안내", 585, destination="external", bbox=[384, 585, 65, 22]),
           _el("bar", "button", "새 컬렉션 둘러보기", 840, destination="unknown", sticky=True, bbox=[552, 840, 335, 48])]
    for i, e in enumerate(els):
        e["order_idx"] = i
    cands = [{"element_id": "bar", "label": "새 컬렉션 둘러보기", "kind": "button", "page_index": 0, "bbox": [552, 840, 335, 48], "sticky": True, "destination": "unknown"},
             {"element_id": "go", "label": "지금 만나보기", "kind": "link", "page_index": 0, "bbox": [384, 290, 335, 56], "sticky": False, "destination": "external"},
             {"element_id": "stores", "label": "매장 안내", "kind": "link", "page_index": 0, "bbox": [384, 585, 65, 22], "sticky": False, "destination": "external"}]
    return {"schema_version": "v1", "page_id": "syn_no_cta", "harness_version": "manual-v1", "viewport": {"w": 1440, "h": 900, "device": "desktop"},
            "page_height_px": 1500, "sources": [{"index": 0, "kind": "html", "ref": "index.html"}], "elements": els, "warnings": [],
            "x_cta_candidates": cands}


def test_question_lists_candidates_without_choosing_one():
    doc = no_cta_doc()
    assert not Q.has_landing_cta(doc)
    q = Q.cta_question(doc)
    assert q["label"] == "참여 버튼을 찾지 못했습니다. 아래에 참여 버튼이 있으면 골라 주세요."
    assert [(it["label"], it["where"]) for it in q["items"]] == [            # 하네스가 낸 순서 그대로: 글자, 몇 번째 장, 위치
        ("새 컬렉션 둘러보기", "1번째 장, 화면에 고정, 화면 아래쪽, 가운데"),
        ("지금 만나보기", "1번째 장, 1번째 화면, 가운데"),
        ("매장 안내", "1번째 장, 1번째 화면, 왼쪽")]
    assert Q.cta_picks(q, {}) == ()                                          # 아무것도 자동으로 고르지 않음
    qs = Q.all_questions(doc, RULES)
    assert qs[0]["kind"] == "cta_pick"                                       # 다른 질문보다 먼저
    assert not any(x["kind"] == "context" for x in qs)                       # 고르기 전에는 버튼에 대한 질문이 없음
    found = copy.deepcopy(doc)
    found["elements"][1]["kind"] = "cta"
    fq = Q.cta_question(found)                                               # 찾은 페이지에서도 후보는 남는다 (꺼진 채, 질문 수에 세지 않음)
    assert fq["found"] is True and fq["label"] == "참여 버튼 후보 2개" and "go" not in {it["element_id"] for it in fq["items"]}
    fqs = Q.all_questions(found, RULES)
    assert [x["kind"] for x in fqs[:2]] == ["cta_check", "cta_pick"] and Q.cta_title(fqs[0], fqs[1]) == "참여 버튼 확인 (찾은 것 1개, 후보 2개)"
    assert Q.progress(fqs, {})[1] == Q.progress(fqs[2:], {})[1]
    assert not any(r["question"] == "참여 버튼" for r in Q.summary(fqs, {}))    # 그대로 둔 후보는 답이 아님
    bare = copy.deepcopy(found)
    bare["x_cta_candidates"] = []
    assert Q.cta_question(bare) is None                                      # 찾았고 후보도 없으면 묻지 않음


def test_pick_becomes_patch_and_participation_button():
    doc = no_cta_doc()
    q = Q.cta_question(doc)
    answers = {"cta:go": True, "cta:bar": True, "cta:stores": False}
    picks = Q.cta_picks(q, answers)
    assert picks == ("bar", "go")
    qs = Q.all_questions(doc, RULES, picks)
    ctx = next(x for x in qs if x["kind"] == "context")                      # 고른 뒤: 그 버튼을 누르면 어디로 가는지 묻는 질문이 이어짐
    assert {it["element_id"] for it in ctx["items"]} == {"bar", "go"}
    answers["ctx:go"] = "other_site"
    patch = Q.build_patch(qs, answers, record=True)
    assert patch["cta_elements"] == ["bar", "go"] and patch["elements"]["go"] == {"context_switch": "other_site"}
    assert {"question": "참여 버튼", "answer": "직접 고름 2개: 새 컬렉션 둘러보기, 지금 만나보기", "answered": True} in patch["answers"]
    n, errors = Q.check_patch(doc, patch, qs)
    assert not errors and n >= 3
    out, _ = apply_patch(doc, patch)
    by = {e["element_id"]: e for e in out["elements"]}
    assert by["go"]["kind"] == by["bar"]["kind"] == "cta" and by["go"]["interactive"] is True and by["stores"]["kind"] == "link"
    assert by["go"]["destination"] == "unknown" and by["go"]["x_harness_destination"] == "external"   # 엔진이 external을 참여 아님으로 읽지 않게
    assert by["go"]["bbox"] == [384, 290, 335, 56] and by["go"]["contrast"] == 11.2                    # 잰 값은 그대로
    assert any("사람이 참여 버튼으로 고름" in x for x in by["go"]["evidence"])
    assert Q.has_landing_cta(out)
    # 저장한 답은 같은 페이지를 다시 올리면 그대로 맞춰짐, 답 파일로도 되돌아옴
    kept, dropped = Q.match_answers(qs, answers)
    assert kept == answers and dropped == 0
    back, problems, _ = Q.answers_from_patch(qs, patch)
    assert back["cta:go"] is True and back["cta:bar"] is True and back["ctx:go"] == "other_site" and not problems


def test_picked_button_enters_the_calculation(params):
    doc = no_cta_doc()
    bots = synthetic_bots(200)
    before = simulate(build_page(doc, RULES), bots, params, RngDice(42))
    assert not any(s.get("clicked") for s in before.sessions)                # 참여 버튼이 없으면 누를 것이 없음
    picked, _ = apply_patch(doc, {"schema_version": "facts-patch-v1", "cta_elements": ["go"]})
    page = build_page(picked, RULES)
    go = next(e for e in page.elements if e.element_id == "go")
    assert go.is_cta and {"cta_size", "cta_contrast", "cta_font_size"} <= set(go.grades)   # 등급은 규칙표가 잰 값으로 매김
    after = simulate(page, bots, params, RngDice(42))
    assert any(s.get("clicked") for s in after.sessions)
    assert any(s.get("end_type") == "convert_click" for s in after.sessions)   # 참여 버튼 클릭 전환으로 집계됨


def test_patch_cannot_point_at_other_kinds():
    doc = no_cta_doc()
    with pytest.raises(FactsPatchError, match="button·link"):
        apply_patch(doc, {"schema_version": "facts-patch-v1", "cta_elements": ["h"]})
    with pytest.raises(FactsPatchError, match="요소 사실에 없음"):
        apply_patch(doc, {"schema_version": "facts-patch-v1", "cta_elements": ["nope"]})
    with pytest.raises(FactsPatchError):                                     # 요소의 종류를 바꾸는 길은 cta_elements 하나뿐
        validate_patch({"schema_version": "facts-patch-v1", "elements": {"go": {"kind": "cta"}}})


def test_none_of_these_is_recorded_and_report_says_so():
    from pipo.app.report_view import render_document
    from pipo.report.presentation import NO_CTA_TITLE, build_report
    doc = no_cta_doc()
    q = Q.cta_question(doc)
    answers = {"cta:go": True, Q.CTA_NONE: True}                             # "이 중에 없음"이 먼저
    assert Q.cta_picks(q, answers) == ()
    qs = Q.all_questions(doc, RULES)
    assert Q.progress(qs, answers)[0] >= 1
    patch = Q.build_patch(qs, answers, record=True)
    assert "cta_elements" not in patch
    assert {"question": "참여 버튼", "answer": "이 중에 없음", "answered": True} in patch["answers"]
    facts, _ = apply_patch(doc, patch)
    run = {"n_bots": 50, "age_lo": 25, "age_hi": 34, "topic": "shopping", "seed": 42, "run_id": "r"}
    sessions = [{"submitted": False, "clicked": False, "end_element_id": None, "end_type": "deferred"}] * 50
    html = render_document(build_report(facts, sessions, run))
    assert NO_CTA_TITLE == "참여 버튼을 찾지 못해 참여 완료를 계산할 수 없습니다" and NO_CTA_TITLE in html
    assert html.index(NO_CTA_TITLE) < html.index("전체 결과")                 # 리포트 맨 위
    assert "전원이 이탈했다는 뜻이 아닙니다" in html and html.count("계산할 수 없음") >= 2
    assert "0.0%" not in html.split("r-summary r-results")[1].split("</section>")[0]      # 완료 0%·이탈 100%를 내지 않음
    assert "이 중에 없음" in html                                              # "직접 확인한 사실" 표
    # 참여 버튼이 있는 페이지의 리포트에는 나오지 않음
    picked, _ = apply_patch(doc, {"schema_version": "facts-patch-v1", "cta_elements": ["go"]})
    assert NO_CTA_TITLE not in render_document(build_report(picked, sessions, run))


def test_no_candidates_still_explains(tmp_path):
    doc = no_cta_doc()
    doc["x_cta_candidates"] = []
    q = Q.cta_question(doc)
    assert q["items"] == [] and "후보도 찾지 못했습니다" in q["label"]
    qs = Q.all_questions(doc, RULES)
    assert Q.progress(qs, {})[1] == Q.progress(qs[1:], {})[1]                # 답할 것이 없는 질문은 세지 않음
    assert json.dumps(Q.summary(qs, {}), ensure_ascii=False).count("참여 버튼") == 0


def test_confirm_screen_asks_cta_first_and_follows_up(tmp_path):
    """사실 확인 화면: 참여 버튼 고르기가 맨 위에 나오고, 고르면 그 버튼의 질문이 이어진다."""
    from streamlit.testing.v1 import AppTest
    from pipo.app.analysis_input import state_folder
    db = tmp_path / "data" / "pipo.duckdb"
    folder = state_folder(db, "cd" * 32)
    folder.mkdir(parents=True)
    (folder / "facts.json").write_text(json.dumps(no_cta_doc(), ensure_ascii=False), encoding="utf-8")
    state = {"digest": "cd" * 32, "db": str(db), "topic": "shopping", "age": [25, 34], "seed": 42, "n": 300, "placeholders": True,
             "refs": [str(folder / "page.html")], "facts_path": str(folder / "facts.json"), "raw": [], "answers": {}}

    def app(state):
        from pipo.app import confirm_facts
        confirm_facts._facts.clear()
        confirm_facts._prepared.clear()
        confirm_facts.show(state)

    at = AppTest.from_function(app, args=(state,)).run(timeout=30)
    assert not at.exception
    box = next(e for e in at.expander if e.label == "참여 버튼 확인 (찾은 것 0개, 후보 3개)")
    assert box.proto.expanded is True                                        # 참여 버튼을 못 찾은 페이지: 펼쳐서 맨 위에
    assert [t.key for t in at.toggle] == ["cf:on:bar", "cf:on:go", "cf:on:stores"] and not any(t.value for t in at.toggle)   # 후보는 꺼진 채
    assert [c.label for c in at.checkbox][0] == "이 중에 없음"
    text = " ".join(m.value for m in at.markdown)
    assert "참여 버튼을 찾지 못했습니다. 아래에 참여 버튼이 있으면 골라 주세요." in text and "버튼을 누르면 어디로 가나요?" not in text
    assert all(x in text for x in ("새 컬렉션 둘러보기", "지금 만나보기", "매장 안내"))
    next(t for t in at.toggle if t.key == "cf:on:go").set_value(True).run(timeout=30)
    assert not at.exception
    assert "버튼을 누르면 어디로 가나요?" in " ".join(m.value for m in at.markdown)   # 켠 버튼에 대한 질문이 이어짐
    next(c for c in at.checkbox if c.label == "이 중에 없음").check().run(timeout=30)
    assert "버튼을 누르면 어디로 가나요?" not in " ".join(m.value for m in at.markdown)
    assert next(t for t in at.toggle if t.key == "cf:on:go").disabled
