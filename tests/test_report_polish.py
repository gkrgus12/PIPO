"""리포트 다듬기: 요소 이름 줄이기, 참여 버튼이 없는 리포트의 문구, 답 기록이 실행에 남는지, 절차 안 버튼 표기, 스크롤을 멈춘 구간.

요소 사실과 세션·이벤트는 손으로 만든 작은 합성 기록이다.
"""
from pipo.app.report_view import render_document
from pipo.report import presentation as P
from pipo.report import visuals as V

RUN = {"n_bots": 40, "age_lo": 25, "age_hi": 34, "topic": "none", "seed": 42, "run_id": "r"}


def test_names_drop_immediate_repeats_and_keep_elements_apart():
    long = "카드정보선택 카드정보선택 브랜드 MASTER 연회비 20,000원 국내전용 연회비 30,000원 해외겸용 가족카드 신청 안내"
    assert P.squeeze("카드정보선택 카드정보선택 브랜드") == "카드정보선택 브랜드"
    assert P.squeeze("연회비 20,000원 국내전용 연회비 30,000원") == "연회비 20,000원 국내전용 연회비 30,000원"   # 떨어져 다시 나오는 말은 둠
    name = P.element_name({"text": long})
    assert name.startswith("카드정보선택 브랜드 MASTER") and name.endswith("…") and len(name) == P.NAME_LIMIT + 1
    assert P.full_text({"text": "  " + long + " "}) == long                    # 마우스를 올리면 보이는 원래 글
    assert P.element_name({"text": "혜택 받기"}) == "혜택 받기"
    # 줄인 이름이 같아지는 두 요소는 더 길게 보여 구분됨
    a = "참여 조건 안내 " + "가" * 50 + " 첫째"
    b = "참여 조건 안내 " + "가" * 50 + " 둘째"
    facts = {"viewport": {"w": 1440, "h": 900}, "page_height_px": 2000, "elements": [
        {"element_id": "a", "kind": "text", "phase": "landing", "order_idx": 0, "text": a},
        {"element_id": "b", "kind": "text", "phase": "landing", "order_idx": 1, "text": b},
        {"element_id": "go", "kind": "cta", "phase": "landing", "order_idx": 2, "label": "신청"}]}
    rows = V.collect(facts, [], [], {})["elements"]
    assert rows[0]["name"] != rows[1]["name"] and rows[0]["full"] == a
    html = V.render_map({**V.collect(facts, [], [], {}), "n": 0}, "a")
    assert f'title="{a}"' in html


def test_no_button_report_says_one_thing_top_to_bottom():
    facts = {"viewport": {"w": 1440, "h": 900}, "page_height_px": 1500, "elements": [
        {"element_id": "h", "kind": "hero", "phase": "landing", "order_idx": 0, "text": "겨울 새 컬렉션"},
        {"element_id": "b", "kind": "link", "phase": "landing", "order_idx": 1, "text": "지금 만나보기"}]}
    sessions = [{"persona_uuid": f"u{i}", "submitted": False, "clicked": False, "end_element_id": None, "end_type": "deferred"} for i in range(40)]
    events = [{"persona_uuid": f"u{i}", "element_id": "h", "seq": 0, "step": "1_see", "outcome": "seen"} for i in range(40)]
    events += [{"persona_uuid": f"u{i}", "element_id": "h", "seq": 1, "step": "1_read", "outcome": "read"} for i in range(30)]
    model = P.build_report(facts, sessions, RUN)
    plain = render_document(model)
    assert P.NO_CTA_TITLE in plain and plain.count(P.NO_CTA_SPLIT) >= 2
    assert "참여 보류" not in plain and "페이지 방문" in plain             # 방문 인원은 그대로, 종료 상태는 나누지 않음
    visuals = V.collect(facts, sessions, events, {})
    assert visuals["no_cta"] and visuals["exit_reasons"] == []
    doc = V.document(model, visuals)
    assert "참여 보류" not in doc and "전체 이탈 이유" not in doc
    assert P.NO_CTA_SPLIT in doc and "40<small>명 도달</small>" in doc and "읽음 30명" in doc   # 도달·읽음은 그대로
    assert "집단별 전환을 나누지 않았습니다" in doc and "위치를 확인할 수 없는 이탈" not in doc


def test_answers_follow_the_run_not_the_page():
    """같은 내용의 페이지는 처음 저장본이 남는다. 답 기록은 실행에 붙어 그 실행의 리포트에 나온다."""
    facts = {"elements": [{"element_id": "b", "kind": "link", "phase": "landing", "order_idx": 0, "text": "지금 만나보기"}],
             "x_confirmed_answers": [{"question": "참여 조건의 수", "answer": "7개", "answered": True}]}   # 먼저 돌린 실행이 남긴 페이지 기록
    sessions = [{"submitted": False, "clicked": False, "end_element_id": None, "end_type": "deferred"}] * 40
    mine = [{"question": "참여 버튼", "answer": "이 중에 없음", "answered": True}]
    html = render_document(P.build_report(facts, sessions, {**RUN, "config": {"confirmed_answers": mine}}))
    assert "이 중에 없음" in html and "7개" not in html
    none = render_document(P.build_report(facts, sessions, {**RUN, "config": {"confirmed_answers": None}}))
    assert "7개" not in none and "직접 확인한 사실" not in none.split("계산 조건 및 기록")[0]      # 답 없이 돌린 실행에는 표가 없음
    old = render_document(P.build_report(facts, sessions, RUN))                # 옛 실행(실행에 기록 없음)은 페이지의 기록
    assert "7개" in old


def test_pipeline_saves_answers_on_the_run(tmp_path):
    import json
    from test_pipeline import FACE_SIGNUP, _make_pool_files, _req
    from pipo import pool
    from pipo.contracts import PageSource
    from pipo.pipeline import run_simulation
    from pipo.store import open_store
    repo = open_store(":memory:")
    pool.install(repo, _make_pool_files(tmp_path))
    first = run_simulation(_req(), repo)                                       # 답 없이 먼저
    patch = tmp_path / "patch.json"
    record = [{"question": "참여 버튼", "answer": "이 중에 없음", "answered": True}]
    patch.write_text(json.dumps({"schema_version": "facts-patch-v1", "answers": record}, ensure_ascii=False), encoding="utf-8")
    second = run_simulation(_req(facts_patch=str(patch)), repo)
    assert first.page_id == second.page_id                                     # 요소 사실이 같아 같은 페이지
    assert repo.get_run(second.run_id)["config"]["confirmed_answers"] == record
    assert repo.get_run(first.run_id)["config"]["confirmed_answers"] is None
    repo.close()


def _funnel():
    facts = {"viewport": {"w": 1440, "h": 900}, "page_height_px": 1800, "elements": [
        {"element_id": "go", "kind": "cta", "phase": "landing", "order_idx": 0, "label": "신청하기", "bbox": [100, 1300, 200, 50]},
        {"element_id": "next", "kind": "cta", "phase": "funnel", "step_no": 1, "order_idx": 1, "label": "다음으로"}]}
    sessions, events = [], []
    for i in range(10):
        uid = f"u{i}"
        events += [{"persona_uuid": uid, "element_id": "go", "seq": 0, "step": "1_see", "outcome": "seen"},
                   {"persona_uuid": uid, "element_id": "go", "seq": 1, "step": "5_decide", "outcome": "click"},
                   {"persona_uuid": uid, "element_id": "next", "seq": 2, "step": "1_see", "outcome": "seen"}]
        stop = i < 4
        sessions.append({"persona_uuid": uid, "clicked": True, "submitted": not stop, "end_type": "exit_patience" if stop else "convert_submit",
                         "end_element_id": "next" if stop else "done"})
    return facts, sessions, events


def test_step_button_reads_as_reached_passed_stopped():
    facts, sessions, events = _funnel()
    v = V.collect(facts, sessions, events, {})
    row = next(r for r in v["elements"] if r["id"] == "next")
    assert (row["seen"], row["passed"], row["ended"], row["clicks"]) == (10, 6, 4, 0)
    html = V.render_map(v, "next", show_overview=False)
    block = html.split("참여 절차의 버튼")[1].split("</div></div>")[0]
    assert "<b>10명</b><span>여기까지 온 사람</span>" in block and "<b>6명</b><span>다음으로 넘어간 사람</span>" in block
    assert "<b>4명</b><span>여기서 그만둔 사람</span>" in block
    assert "버튼 클릭 0명" not in html and "클릭 후 이탈" not in html
    first = V.render_map(v, "go", show_overview=False)
    assert "<span>버튼 클릭</span>" in first                                   # 첫 페이지의 참여 버튼 표기는 그대로


def test_scroll_stops_come_from_saved_depth():
    facts, _, _ = _funnel()
    depths = [300, 850, 950, 1000, 1700, None]
    sessions = [{"persona_uuid": f"s{i}", "clicked": False, "submitted": False, "end_type": "unseen", "end_element_id": None,
                 **({"depth_px": d} if d is not None else {})} for i, d in enumerate(depths)]
    sessions.append({"persona_uuid": "c", "clicked": True, "submitted": False, "end_type": "convert_click", "end_element_id": "go", "depth_px": 1500})
    sc = V.scroll_stops(facts, sessions)
    assert (sc["total"], sc["missing"]) == (6, 1)
    assert [(b["first"], b["stopped"], b["reached"], b["target"]) for b in sc["bands"]] == [(1, 2, 5, False), (2, 3, 3, True)]
    html = V.render_scroll({"scroll": sc})
    assert "스크롤을 멈춘 구간" in html and "<b>2명 (40.0%)</b>여기까지 내려온 사람 5명" in html and "참여 버튼 위치" in html
    assert "기록이 없는 1명은 뺐습니다" in html
    assert V.render_scroll({"scroll": V.scroll_stops(facts, sessions[-1:])}) == ""       # 해당하는 사람이 없으면 구역을 두지 않음
    assert "스크롤을 멈춘 구간" in V.document(P.build_report(facts, sessions, RUN), V.collect(facts, sessions, [], {}))
