from pipo.report.presentation import build_report
from pipo.app.report_view import render_document

FACTS = {"page_id": "recorded_page", "harness_version": "manual-v1", "page_height_px": 1200,
         "elements": [{"element_id": "a", "phase": "landing", "order_idx": 0, "kind": "cta",
                       "label": "혜택 받기", "bbox": [0, 100, 200, 50]},
                      {"element_id": "b", "phase": "funnel", "step_no": 1, "order_idx": 1,
                       "kind": "auth"}]}
RUN = {"n_bots": 4, "age_lo": 25, "age_hi": 34, "topic": "beauty", "seed": 7,
       "run_id": "run", "has_placeholder": True, "placeholder_keys": ["click_tau"]}


def test_outcomes_partition_recorded_sessions_and_click_path():
    sessions = [{"clicked": True, "submitted": True, "end_type": "convert_submit", "end_element_id": "b"},
                {"clicked": True, "submitted": False, "end_type": "exit_patience", "end_element_id": "b"},
                {"clicked": False, "submitted": False, "end_type": "unseen", "end_element_id": None},
                {"clicked": False, "submitted": False, "end_type": "deferred", "end_element_id": "a"}]
    m = build_report(FACTS, sessions, RUN)
    assert (m["n"], m["clicked"], m["completed"], m["before_click"], m["after_click"]) == (4, 2, 1, 2, 1)
    assert sum(x["count"] for x in m["outcomes"]) == 4
    assert sum(x["count"] for x in m["locations"]) == 3
    assert any(x["name"] == "참여 버튼 도달 전 이탈" for x in m["locations"])
    assert any(x["name"] == "로그인 및 인증" for x in m["locations"])
    assert m["manual"] and m["placeholder"]


def test_filtered_denominators_use_selected_sessions_not_original_run():
    run = {**RUN, "n_bots": 1000}
    sessions = [{"clicked": True, "submitted": True}] * 40 + [{"clicked": False, "submitted": False}] * 60
    m = build_report(FACTS, sessions, run, "타깃 연령")
    assert m["total"] == 1000 and m["n"] == 100 and m["rate"] == .4
    assert sum(x["count"] for x in m["locations"]) == 60
    assert "100명 / 전체 1,000명" in render_document(m)


def test_document_escapes_source_text_and_no_trackers_or_external_fonts():
    facts = {**FACTS, "elements": [{**FACTS["elements"][0], "label": '<script>alert("x")</script>'}]}
    m = build_report(facts, [{"submitted": False, "end_element_id": "a", "end_type": "deferred"}] * 50, RUN)
    html = render_document(m)
    assert '<script>' not in html and '&lt;script&gt;' in html
    assert "https://" not in html and "onclick=" not in html
    assert "미확정 설정의 임시값 사용" in html
    assert "실제 방문자의 전환율 예측과 구분" in html
    assert "—" not in html


def test_empty_and_small_groups_no_success_placeholder():
    empty = build_report(FACTS, [], RUN)
    assert "기록 없음" in render_document(empty) and empty["rate"] is None
    small = build_report(FACTS, [{"submitted": True, "clicked": True}], RUN)
    html = render_document(small)
    assert "비율 해석 보류" in html and "100.0%" not in html


def test_page_wide_end_is_not_presented_as_missing_element():
    m = build_report(FACTS, [{"submitted": False, "end_element_id": "@page", "end_type": "exit_intent"}], RUN)
    assert m["locations"][0]["name"] == "페이지 첫인상"
    assert m["locations"][0]["position"] == "페이지 전체"


def test_existing_model_remains_renderable_during_module_reload():
    m = build_report(FACTS, [{"submitted": True, "clicked": True}], RUN)
    m.pop("title")
    assert "대상 페이지: 입력 페이지" in render_document(m)
