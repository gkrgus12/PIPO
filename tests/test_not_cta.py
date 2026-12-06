"""참여 버튼이 아닌 것을 참여 버튼으로 잡는 문제 (dom-capture-v9에서 넣음). 페이지는 직접 만든 작은 합성 HTML.

1. 하네스: 화면 안에서 내용만 바꾸는 단추는 표준 표시가 있을 때만 참여 버튼에서 뺀다 (캐러셀 묶음 안의 넘기는 단추,
   탭, 접고 펴기). 표시가 없는 "다음" 단추와 양식을 넘기는 "다음"은 그대로 참여 버튼이다. class 이름은 보지 않는다.
2. 사실 확인: 찾은 참여 버튼에 사람이 "참여 버튼이 아님"을 표시하면 패치(not_cta_elements)로 빠진다.
"""
import copy
import json
from pathlib import Path

import pytest
from conftest import RULEBOOK

from pipo.app import fact_questions as Q
from pipo.contracts import PageSource
from pipo.facts_patch import FactsPatchError, apply_patch
from pipo.page import load_rulebook

RULES = load_rulebook(RULEBOOK)
B = 'display:inline-block;width:120px;height:48px;border:0;font-size:16px;background:#0558e1;color:#fff;'


@pytest.fixture(scope='module')
def browser_available():
    pw = pytest.importorskip('playwright.sync_api')
    with pw.sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():
            pytest.skip('Chromium runtime not installed')


def _pages(tmp_path, step_body):
    (tmp_path / '0_landing').mkdir()
    (tmp_path / '1_step').mkdir()
    head = '<!doctype html><meta charset="utf-8"><style>body{margin:0;font-size:16px;color:#222}</style>'
    a = tmp_path / '0_landing' / 'index.html'
    a.write_text(head + f'<h1>겨울 이벤트</h1><p>신청하면 쿠폰을 드립니다.</p><a id="start" href="../1_step/index.html" style="{B}">신청하기</a>', encoding='utf-8')
    b = tmp_path / '1_step' / 'index.html'
    b.write_text(head + '<h1>신청 정보</h1>' + step_body, encoding='utf-8')
    return [a, b]


def _kinds(tmp_path, step_body):
    from pipo.harness import extract_page
    facts = extract_page([PageSource('html', str(p)) for p in _pages(tmp_path, step_body)], (1440, 900))
    assert facts['harness_version'] == 'dom-capture-v12'
    return {e['element_id'].split('p1_')[-1]: e for e in facts['elements'] if e['phase'] == 'funnel'}


SLIDES = ('<div role="group" aria-roledescription="slide" aria-label="1 / 2"><p>혜택 하나</p>'
          f'<button type="button" id="in" style="{B}">다음</button></div>'
          '<div role="group" aria-roledescription="slide" aria-label="2 / 2"><p>혜택 둘</p></div>')
FORM = f'<form action="done.html"><label>이름 <input name="name" required></label><button id="go" style="{B}">다음</button></form>'


def test_marked_in_page_controls_are_not_participation_buttons(tmp_path, browser_available):
    body = (f'<section aria-roledescription="carousel" aria-label="혜택"><button type="button" id="prev" style="{B}">이전</button>'
            f'<button type="button" id="next" style="{B}">다음</button>{SLIDES}</section>'
            f'<div role="tablist"><button role="tab" id="tab" aria-selected="true" style="{B}">혜택 신청 안내</button></div>'
            f'<button type="button" id="fold" aria-expanded="false" style="{B}">신청 조건 확인</button>'
            f'<button type="button" id="ctl" aria-controls="panel" style="{B}">다음</button><div id="panel">내용</div>' + FORM)
    k = _kinds(tmp_path, body)
    assert k['next']['kind'] == 'button' and any('캐러셀을 넘기는 단추' in x for x in k['next']['evidence'])
    assert k['next']['interactive'] is False                   # 버리지 않고 화면 안 조작 버튼으로 남김
    assert k['tab']['kind'] == k['fold']['kind'] == k['ctl']['kind'] == 'button'
    assert k['in']['kind'] == 'cta'                            # 슬라이드 안의 단추는 내용: 건드리지 않음
    assert k['go']['kind'] == 'cta'                            # 양식을 넘기는 "다음"은 그대로


def test_unmarked_next_button_stays(tmp_path, browser_available):
    """표준 표시가 없으면 빼지 않는다. class 이름(next, swiper-button-next 등)으로 판단하지 않는다."""
    body = (f'<div class="swiper carousel"><button type="button" id="prev" class="swiper-button-prev" style="{B}">이전</button>'
            f'<button type="button" id="next" class="swiper-button-next next tabMove" style="{B}">다음</button><ul><li>하나</li><li>둘</li></ul></div>'
            f'<section aria-roledescription="carousel"><button type="button" id="bare" style="{B}">다음</button><p>슬라이드 표시 없음</p></section>' + FORM)
    k = _kinds(tmp_path, body)
    assert k['next']['kind'] == 'cta' and k['bare']['kind'] == 'cta' and k['go']['kind'] == 'cta'


# ---- 사실 확인: 손으로 만든 요소 사실
def _el(eid, kind, text, y, phase='landing', step=None, **kw):
    e = {"element_id": eid, "order_idx": 0, "phase": phase, "step_no": step, "kind": kind, "text": text, "text_chars": len(text),
         "label": text, "bbox": [100, y, 200, 48], "sticky": False, "interactive": kind == 'cta', "interaction": "tap" if kind == 'cta' else "none",
         "font_px": 16, "font_weight": 700, "fg": "#ffffff", "bg": "#0558e1", "contrast": 6.02, "urgency": "none", "benefit": None,
         "fields": None, "source": "dom", "evidence": ["DOM x"], "y_top_pct": 0.1, "destination": "unknown"}
    e.update(kw)
    return e


def doc():
    els = [_el("h", "hero", "겨울 이벤트", 50), _el("start", "cta", "신청하기", 200, destination="funnel_step_1"),
           _el("p1_arrow", "cta", "다음", 300, "funnel", 1), _el("p1_apply", "cta", "카드신청", 700, "funnel", 1)]
    for i, e in enumerate(els):
        e["order_idx"] = i
    return {"schema_version": "v1", "page_id": "syn_not_cta", "harness_version": "manual-v1", "viewport": {"w": 1440, "h": 900, "device": "desktop"},
            "page_height_px": 1500, "sources": [{"index": 0, "kind": "html", "ref": "a.html"}, {"index": 1, "kind": "html", "ref": "b.html"}],
            "elements": els, "warnings": []}


def test_found_buttons_are_listed_and_untouched_by_default():
    d = doc()
    q = Q.cta_check_question(d)
    assert q["label"] == "찾은 참여 버튼 3개" and [it["label"] for it in q["items"]] == ["신청하기", "다음", "카드신청"]
    assert [it["where"] for it in q["items"]] == ["1번째 장, 1번째 화면, 왼쪽", "2번째 장, 1번째 화면, 왼쪽", "2번째 장, 1번째 화면, 왼쪽"]
    assert Q.cta_drops(q, {}) == ()
    qs = Q.all_questions(d, RULES)
    assert qs[0]["kind"] == "cta_check" and Q.cta_question(d) is None
    assert Q.progress(qs, {})[1] == Q.progress(qs[1:], {})[1]                  # 확인 목록은 질문 수에 세지 않음
    patch = Q.build_patch(qs, {}, record=True)
    assert "not_cta_elements" not in patch and not any(r["question"] == "참여 버튼 확인" for r in patch["answers"])


def test_marked_button_leaves_participation_and_its_questions():
    d = doc()
    q = Q.cta_check_question(d)
    answers = {"notcta:p1_arrow": True}
    drops = Q.cta_drops(q, answers)
    assert drops == ("p1_arrow",)
    before = next(x for x in Q.all_questions(d, RULES) if x["kind"] == "context")
    after = next(x for x in Q.all_questions(d, RULES, (), drops) if x["kind"] == "context")
    assert "p1_arrow" in {it["element_id"] for it in before["items"]}
    assert "p1_arrow" not in {it["element_id"] for it in after["items"]}       # 빠진 버튼은 어디로 가는지 묻지 않음
    qs = Q.all_questions(d, RULES, (), drops)
    patch = Q.build_patch(qs, answers, record=True)
    assert patch["not_cta_elements"] == ["p1_arrow"]
    assert {"question": "참여 버튼 확인", "answer": "참여 버튼이 아님 1개: 다음", "answered": True} in patch["answers"]
    n, errors = Q.check_patch(d, patch, qs)
    assert not errors
    out, _ = apply_patch(d, patch)
    by = {e["element_id"]: e for e in out["elements"]}
    assert by["p1_arrow"]["kind"] == "button" and by["p1_arrow"]["interactive"] is False and by["p1_apply"]["kind"] == "cta"
    assert by["p1_arrow"]["bbox"] == [100, 300, 200, 48] and any("사람이 참여 버튼이 아니라고 표시함" in x for x in by["p1_arrow"]["evidence"])
    from pipo.page import build_page
    page = build_page(out, RULES)
    assert not next(e for e in page.elements if e.element_id == "p1_arrow").is_cta
    kept, dropped = Q.match_answers(qs, answers)
    assert kept == answers and dropped == 0
    back, problems, _ = Q.answers_from_patch(qs, patch)
    assert back["notcta:p1_arrow"] is True and not problems


def test_all_marked_is_the_no_button_case():
    from pipo.report.presentation import NO_CTA_TITLE, build_report
    from pipo.app.report_view import render_document
    d = doc()
    q = Q.cta_check_question(d)
    answers = {it["id"]: True for it in q["items"]}
    qs = Q.all_questions(d, RULES, (), Q.cta_drops(q, answers))
    out, _ = apply_patch(d, Q.build_patch(qs, answers, record=True))
    assert not Q.has_landing_cta(out)
    html = render_document(build_report(out, [{"submitted": False, "clicked": False, "end_element_id": None, "end_type": "deferred"}] * 40,
                                        {"n_bots": 40, "age_lo": 25, "age_hi": 34, "topic": "shopping", "seed": 42, "run_id": "r"}))
    assert NO_CTA_TITLE in html and "참여 버튼이 아님 3개" in html


def test_patch_only_points_at_participation_buttons():
    d = doc()
    with pytest.raises(FactsPatchError, match="kind가 cta인 요소뿐"):
        apply_patch(d, {"schema_version": "facts-patch-v1", "not_cta_elements": ["h"]})
    with pytest.raises(FactsPatchError, match="요소 사실에 없음"):
        apply_patch(d, {"schema_version": "facts-patch-v1", "not_cta_elements": ["nope"]})


def test_confirm_screen_shows_open_list(tmp_path):
    from streamlit.testing.v1 import AppTest
    from pipo.app.analysis_input import state_folder
    db = tmp_path / "data" / "pipo.duckdb"
    folder = state_folder(db, "ef" * 32)
    folder.mkdir(parents=True)
    (folder / "facts.json").write_text(json.dumps(doc(), ensure_ascii=False), encoding="utf-8")
    state = {"digest": "ef" * 32, "db": str(db), "topic": "shopping", "age": [25, 34], "seed": 42, "n": 300, "placeholders": True,
             "refs": [str(folder / "page.html")], "facts_path": str(folder / "facts.json"), "raw": [], "answers": {}}

    def app(state):
        from pipo.app import confirm_facts
        confirm_facts._facts.clear()
        confirm_facts._prepared.clear()
        confirm_facts.show(state)

    at = AppTest.from_function(app, args=(state,)).run(timeout=30)
    assert not at.exception
    box = next(e for e in at.expander if e.label == "참여 버튼 확인 (찾은 것 3개, 후보 0개)")
    assert box.proto.expanded is True                                          # 항상 펼친 채 (2026-12-06: 참여 버튼 확인을 놓치지 않게)
    marks = [t for t in at.toggle if t.label == "참여 버튼"]
    assert len(marks) == 3 and all(t.value for t in marks)                     # 찾은 것은 켜진 채
    text = " ".join(m.value for m in at.markdown)
    assert "버튼을 누르면 어디로 가나요?" in text
    n_before = len([c for c in at.checkbox])
    marks[1].set_value(False).run(timeout=30)
    assert not at.exception
    assert next(e for e in at.expander if e.label == "참여 버튼 확인 (찾은 것 3개, 후보 0개)").proto.expanded is True
    assert any("끈 버튼 1개는 누르는 행동을 계산하지 않고" in c.value for c in at.caption)
