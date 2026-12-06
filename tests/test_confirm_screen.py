"""사실 확인 화면(묶음 선택, 답함 수, 지난번 답 불러오기)과 리포트의 "직접 확인한 사실" 표.

페이지는 저장소의 합성 fixture(s1)에서 사람이 답할 수 있는 사실을 '못 읽음'으로 되돌린 것. 실제 페이지는 쓰지 않는다.
"""
import json
from pathlib import Path

import pytest

from pipo.app import fact_questions as Q
from pipo.page import load_rulebook

ROOT = Path(__file__).parents[1]
RULES = load_rulebook(ROOT / "config/slot_rulebook_v1.csv")
DIGEST = "ab" * 32


def unread_doc():
    d = json.loads((ROOT / "fixtures/synthetic/s1_slots_base.json").read_text(encoding="utf-8"))
    for key in ("min_spend_krw", "auth", "tasks", "conditions", "invite", "modal_checked"):
        d[key] = None
    for e in d["elements"]:
        for f in e.get("fields") or []:
            f["required"] = None
        if e.get("kind") in ("cta", "auth", "app_install"):
            e["context_switch"], e["destination"] = None, "unknown"
    d["elements"] = [e for e in d["elements"] if e.get("kind") != "modal"]
    d["x_condition_candidates"] = [{"element_id": "x", "page_index": 0, "text": "1인 1회 참여"}]
    return d


@pytest.fixture()
def state(tmp_path):
    from pipo.app.analysis_input import state_folder
    db = tmp_path / "data" / "pipo.duckdb"
    folder = state_folder(db, DIGEST)
    folder.mkdir(parents=True)
    facts_path = folder / "facts.json"
    facts_path.write_text(json.dumps(unread_doc(), ensure_ascii=False), encoding="utf-8")
    return {"digest": DIGEST, "db": str(db), "topic": "shopping", "age": [25, 34], "seed": 42, "n": 100, "placeholders": True,
            "refs": [str(folder / "page.html")], "facts_path": str(facts_path), "raw": [], "answers": {}}


def _screen(state):
    from streamlit.testing.v1 import AppTest

    def app(state):
        from pipo.app import confirm_facts
        confirm_facts._facts.clear()
        confirm_facts._prepared.clear()
        confirm_facts.show(state)

    at = AppTest.from_function(app, args=(state,)).run(timeout=30)
    assert not at.exception
    return at


def test_screen_groups_fields_by_step_and_counts_answers(state):
    at = _screen(state)
    qs = Q.questions(unread_doc(), RULES)
    total = Q.progress(qs, {})[1]
    assert any(f"질문 {total}개 중 0개 답함" in m.value for m in at.markdown)
    radios = {r.label: r for r in at.radio}
    assert "이 단계의 칸" in radios                                  # 묶음 선택은 보이고
    fields = [it for g in next(q for q in qs if q["id"] == "fields")["groups"] for it in g["items"]]
    assert not any(r.label.startswith(fields[0]["label"]) for r in at.radio)     # 칸별 선택은 접혀 있음
    assert any(c.label.startswith("아래 버튼") and "전부 같은 화면" in c.label for c in at.checkbox)
    # 묶음에서 "하나씩 고르기"를 고르면 그 묶음의 칸별 선택이 펼쳐진다
    group = next(r for r in at.radio if r.label == "이 단계의 칸")
    group.set_value("each").run(timeout=30)
    assert not at.exception
    assert any(r.label.startswith(fields[0]["label"]) for r in at.radio)
    # 한 번에 고르면 답한 수가 올라가고, 답은 디스크의 진행 상태에 남는다
    next(r for r in at.radio if r.label == "이 단계의 칸").set_value("all_required").run(timeout=30)
    assert any(f"질문 {total}개 중 1개 답함" in m.value for m in at.markdown)
    from pipo.app.analysis_input import load_pending
    saved = load_pending(state["db"], DIGEST)["answers"]
    assert "all_required" in saved.values()


def test_saved_answers_prefill_the_same_page_and_can_be_cleared(state):
    from pipo.app.analysis_input import load_answers, save_answers
    qs = Q.questions(unread_doc(), RULES)
    g = next(q for q in qs if q["id"] == "fields")["groups"][0]
    answers = {g["id"]: "all_required", "min_spend": "amount", "min_spend_amount": 300000,
               "conditions": "confirmed", "conditions_extra": 13, "field:gone:옛 칸": "required"}
    save_answers(state["db"], DIGEST, answers, unread_doc())
    stored = (Path(state["facts_path"]).parent / "answers.json").read_text(encoding="utf-8")
    assert "1인 1회 참여" not in stored and "적립금" not in stored          # 요소 id와 답만. 페이지 본문은 넣지 않음
    loaded, when = load_answers(state["db"], DIGEST)
    assert loaded == answers and when
    state.update(answers=loaded, restored_at=when)                          # read_upload가 하는 일
    at = _screen(state)
    info = " ".join(i.value for i in at.info)
    assert "지난번에 답한 내용을 불러왔습니다" in info and when in info
    assert "답 1개는 불러오지 못했습니다" in info                           # 없어진 칸의 답
    assert next(r for r in at.radio if r.label == "이 단계의 칸").value == "all_required"
    assert next(n for n in at.number_input if n.label == "조건 수").value == 13
    assert next(n for n in at.number_input if n.label.startswith("최소 지출 금액")).value == 300000
    next(b for b in at.button if b.label == "처음부터 다시 답하기").click().run(timeout=30)
    assert not at.exception
    assert all(r.value == Q.UNKNOWN for r in at.radio)
    assert not any("지난번에 답한 내용" in i.value for i in at.info)


def test_report_shows_what_was_answered_also_in_the_downloaded_html():
    from pipo.app.report_view import render_document
    from pipo.facts_patch import apply_patch
    from pipo.report.presentation import build_report
    doc = unread_doc()
    qs = Q.questions(doc, RULES)
    g = next(q for q in qs if q["id"] == "fields")["groups"][0]
    answers = {g["id"]: "all_required", "min_spend": "amount", "min_spend_amount": 300000, "conditions": "confirmed", "conditions_extra": 13}
    facts, n = apply_patch(doc, Q.build_patch(qs, answers, record=True))
    sessions = [{"persona_uuid": f"u{i}", "end_type": "exit_patience", "clicked": False} for i in range(40)]
    run = {"n_bots": 40, "config": {"warnings": facts["warnings"]}}
    html = render_document(build_report(facts, sessions, run))
    assert f'<details class="r-confirmed" id="confirmed-facts"><summary>직접 확인한 사실 {n}개' in html     # 기본은 접힘
    assert '<th scope="row">최소 지출</th><td>300,000원</td>' in html
    assert '<th scope="row">참여 조건의 수</th><td>13개</td>' in html
    assert "꼭 채워야 하는 칸" in html and g["items"][0]["name"] in html
    assert "모르겠어요로 둔 질문" in html and "로그인·본인확인" in html
    # 답 기록이 없는 옛 실행: 개수만 있고 무엇을 답했는지는 기록 없음
    old = {k: v for k, v in facts.items() if k != "x_confirmed_answers"}
    html = render_document(build_report(old, sessions, run))
    assert "r-confirmed" not in html.split("</style>")[1] and "무엇을 답했는지는 기록 없음" in html and "(답 기록 없음)" in html


def test_old_checked_sentences_are_moved_and_image_notice_is_shown(state):
    """옛 답(체크한 조건 문장)을 불러오면 조건 수로 옮기고 알린다. 이미지가 여러 장이면 맨 위에 읽지 않는다고 알린다."""
    facts = unread_doc()
    facts["image_stats"] = {"min_px": 100, "pages": [{"page_index": 0, "count": 9, "with_alt": 9, "area_ratio": 0.13, "background_count": 0}]}
    Path(state["facts_path"]).write_text(json.dumps(facts, ensure_ascii=False), encoding="utf-8")
    state["answers"] = {"conditions": "confirmed", "conditions_extra": 11, "cond:aaaa": True, "cond:bbbb": True}
    at = _screen(state)
    info = " ".join(i.value for i in at.info)
    assert "이 페이지에는 이미지가 9장 있습니다. 이미지 안에 적힌 글은 읽지 않습니다. 조건이나 혜택이 이미지 안에 있으면 직접 답해 주세요." in info
    assert "조건 문장 2개는 조건 수에 더해 옮겼습니다" in info
    assert next(n for n in at.number_input if n.label == "조건 수").value == 13
    assert not [c for c in at.checkbox if "1인 1회 참여" in c.label]           # 후보 문장은 체크가 아니라 읽기만
    from pipo.app.analysis_input import load_pending
    saved = load_pending(state["db"], DIGEST)["answers"]
    assert saved["conditions_extra"] == 13 and not [k for k in saved if k.startswith("cond:")]
    patch = Q.build_patch(Q.questions(facts, RULES), saved, record=True)
    assert "1인 1회 참여" not in json.dumps(patch, ensure_ascii=False)
    from pipo.app.report_view import render_document
    from pipo.facts_patch import apply_patch
    from pipo.report.presentation import build_report
    merged, _ = apply_patch(facts, patch)
    sessions = [{"persona_uuid": f"u{i}", "end_type": "exit_patience", "clicked": False} for i in range(40)]
    html = render_document(build_report(merged, sessions, {"n_bots": 40, "config": {"warnings": merged["warnings"]}}))
    assert "이 페이지에는 이미지가 9장 있습니다. 이미지 안에 적힌 글은 읽지 않습니다." in html
    assert '<th scope="row">참여 조건의 수</th><td>13개</td>' in html and "1인 1회 참여" not in html
