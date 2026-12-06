"""참여 버튼 확인의 가장자리: 목록의 작은 캡처(둘레 포함, 요소에 테두리), 한 단계의 참여 버튼을 전부 "아님"으로 표시한 경우.

엔진은 고치지 않는다. 아래 엔진 테스트는 지금 동작(버튼이 하나도 안 남은 단계도 멈추지 않고 지나감)을 적어 둔 것이고,
사실 확인 화면이 그 경우를 알리기만 하고 분석을 막지 않는 근거다.
"""
import base64
import io
import json

from conftest import ROOT, RULEBOOK, HashDice, sanity_bots
from test_not_cta import doc

from pipo.app import context_shot as C
from pipo.app import fact_questions as Q
from pipo.facts_patch import apply_patch
from pipo.page import build_page, load_rulebook

RULES = load_rulebook(RULEBOOK)


def _png(image):
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def test_list_capture_shows_surroundings_and_marks_the_element():
    from PIL import Image
    page = Image.new("RGB", (1440, 2000), (255, 255, 255))
    facts = {"x_capture": {"pages": [{"page_index": 0, "image": _png(page), "width": 1440, "height": 2000}]},
             "elements": [{"element_id": "arrow", "bbox": [1380, 820, 50, 50], "x_capture": {"page_index": 0, "bbox": [1380, 820, 50, 50]}},
                          {"element_id": "corner", "bbox": [0, 0, 60, 40], "x_capture": {"page_index": 0, "bbox": [0, 0, 60, 40]}},
                          {"element_id": "below", "bbox": [0, 2500, 60, 40], "x_capture": {"page_index": 0, "bbox": [0, 2500, 60, 40]}},
                          {"element_id": "nopage", "bbox": [0, 10, 60, 40], "x_capture": {"page_index": 3, "bbox": [0, 10, 60, 40]}}]}
    shots = C.context_shots(facts, ["arrow", "corner", "below", "nopage"])
    assert set(shots) == {"arrow", "corner"}                    # 캡처 밖의 요소, 캡처가 없는 장: 만들지 않음 (요소만 오린 그림을 씀)
    arrow = Image.open(io.BytesIO(shots["arrow"])).convert("RGB")
    assert arrow.size == (C.MARGIN_X + 50 + 1440 - 1430, 2 * C.MARGIN_Y + 50)   # 둘레 여백만큼 넓고, 오른쪽은 캡처 끝에서 멈춤
    x, y = C.MARGIN_X, C.MARGIN_Y                               # 요소의 왼쪽 위 (줄이지 않은 크기)
    assert arrow.getpixel((x - 1, y + 20)) == C.BORDER_INNER and arrow.getpixel((x - 3, y + 20)) == C.BORDER_OUTER
    assert arrow.getpixel((x + 25, y + 25)) == (255, 255, 255)  # 요소 자체는 가리지 않음
    assert C.context_box([0, 0, 60, 40], 1440, 2000)[:2] == (0, 0)             # 화면 밖으로 나가지 않음
    assert Image.open(io.BytesIO(shots["corner"])).size == (60 + C.MARGIN_X, 40 + C.MARGIN_Y)
    assert shots == C.context_shots(facts, ["arrow", "corner"])                # 같은 입력이면 같은 그림


def test_step_left_without_buttons_is_named():
    d = doc()
    q = Q.cta_check_question(d)
    assert Q.emptied_steps(q, {}) == [] and Q.emptied_steps(q, {"notcta:p1_arrow": True}) == []
    both = {"notcta:p1_arrow": True, "notcta:p1_apply": True}
    assert Q.emptied_steps(q, both) == [1]
    assert Q.emptied_steps(q, {"notcta:start": True}) == []     # 첫 페이지는 따로 안내 (참여 버튼 없는 페이지)
    d["elements"].append({**d["elements"][2], "element_id": "p1_login", "kind": "auth", "order_idx": 9})
    assert Q.emptied_steps(Q.cta_check_question(d), both) == [] # 이 목록에 없는 참여 버튼(로그인)이 그 단계에 남음


def test_engine_walks_through_a_step_left_without_buttons(params):
    """확인해 둔 엔진 동작: 버튼이 없는 단계에서 멈추지 않는다. 단계 수·단계 진입 비용은 같고 그 버튼의 조작 판정만 빠진다."""
    from pipo.engine import simulate
    base = json.loads((ROOT / "fixtures" / "synthetic" / "s4_privacy_late.json").read_text(encoding="utf-8"))
    cut, _ = apply_patch(base, {"schema_version": "facts-patch-v1", "not_cta_elements": ["s2_next"]})
    bots = sanity_bots(300)
    a, b = (simulate(build_page(x, RULES), bots, params, HashDice(42)) for x in (base, cut))

    def reached(res, eid):
        return sum(1 for e in res.events if e["element_id"] == eid and e["step"] == "1_see")

    assert reached(a, "s2_next") == reached(b, "s2_next") > 0 and reached(b, "s3_identity") > 0     # 다음 단계로 넘어감
    entry = [[(e["persona_uuid"], e["element_id"], e["detail"], e["dP"]) for e in r.events if e["rule_id"] == "E4-S13"] for r in (a, b)]
    assert entry[0] == entry[1] and entry[0]                                                         # 단계 진입 비용은 그대로
    assert not [e for e in b.events if e["element_id"] == "s2_next" and e["step"] == "2_op"]
    assert sum(s["submitted"] for s in b.sessions) > 0
    assert {s["end_type"] for s in b.sessions} <= {s["end_type"] for s in a.sessions}                # 새 결말이 생기지 않음


def test_confirm_screen_warns_but_does_not_block(tmp_path):
    from streamlit.testing.v1 import AppTest
    from pipo.app.analysis_input import state_folder
    db = tmp_path / "data" / "pipo.duckdb"
    folder = state_folder(db, "ab" * 32)
    folder.mkdir(parents=True)
    (folder / "facts.json").write_text(json.dumps(doc(), ensure_ascii=False), encoding="utf-8")
    state = {"digest": "ab" * 32, "db": str(db), "topic": "shopping", "age": [25, 34], "seed": 42, "n": 300, "placeholders": True,
             "refs": [str(folder / "page.html")], "facts_path": str(folder / "facts.json"), "raw": [],
             "answers": {"notcta:p1_arrow": True, "notcta:p1_apply": True}}

    def app(state):
        from pipo.app import confirm_facts
        for cached in (confirm_facts._facts, confirm_facts._prepared, confirm_facts._shots):
            cached.clear()
        confirm_facts.show(state)

    at = AppTest.from_function(app, args=(state,)).run(timeout=30)
    assert not at.exception
    assert [w.value for w in at.warning if "참여 버튼이 하나도 남지 않습니다" in w.value][0].startswith("1단계에 참여 버튼이 하나도 남지 않습니다")
    assert not next(b for b in at.button if b.key == "confirm_go").disabled


def test_very_tall_element_shows_only_its_top():
    """반복 묶음처럼 아주 긴 요소: 목록의 그림은 윗부분만 (아래쪽 테두리 없이). 그림 크기는 다른 줄과 같은 한도 안."""
    from PIL import Image
    page = Image.new("RGB", (1440, 12000), (255, 255, 255))
    el = {"element_id": "g", "bbox": [0, 500, 1440, 9000], "x_capture": {"page_index": 0, "bbox": [0, 500, 1440, 9000]}}
    shot = Image.open(io.BytesIO(C.context_png(page, el))).convert("RGB")
    assert shot.width <= C.MAX_SIZE[0] and shot.height <= C.MAX_SIZE[1]
    assert C.context_box((0, 500, 1440, C.TALL_LIMIT), 1440, 12000) == (0, 390, 1440, 1510)
    bottom = [shot.getpixel((x, shot.height - 1)) for x in range(20, shot.width - 20)]
    assert C.BORDER_OUTER not in bottom and C.BORDER_INNER not in bottom       # 잘린 아래쪽에는 테두리를 그리지 않음
    top = {shot.getpixel((shot.width // 2, y)) for y in range(shot.height // 3)}
    assert C.BORDER_OUTER in top
