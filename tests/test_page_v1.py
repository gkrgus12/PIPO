"""요소 사실 v1 읽기 (page.py), 입력 항목 모름(null) 처리, 스크린샷 없는 실행 경로."""

from __future__ import annotations

import copy
import json
import shutil

import pytest
from conftest import PARAMS, ROOT, RULEBOOK, SAMPLING, synthetic_bots

from pipo.engine import AXES, Bot, Element, InputField, Page, simulate
from pipo.page import ElementRule, build_page, load_page, load_rulebook, page_meta
from pipo.rng import DECISION_CODE as C
from pipo.rng import FixedDice, RngDice

FACE_SIGNUP = ROOT / "fixtures" / "face_signup_elements.json"
SCHEMA = ROOT / "schemas" / "page_facts_v1.json"
RULES = load_rulebook(RULEBOOK)
TOL = 1e-9


def v1_doc() -> dict:
    """스키마 v1의 새 필드를 모두 쓰는 작은 페이지."""
    return {
        "schema_version": "v1", "page_id": "v1_mini", "harness_version": "fixture-0", "captured_at": None,
        "mock_state": "guest",
        "sources": [{"index": 0, "kind": "folder", "ref": "testpage", "sha256": None},
                    {"index": 1, "kind": "url", "ref": "https://example.invalid/step1", "sha256": None}],
        "warnings": ["외부 글꼴 실패"],
        "viewport": {"w": 375, "h": 812, "device": "mobile"},
        "page_height_px": 2000,
        "x_harness_note": {"a": 1},
        "elements": [
            {"element_id": "ben", "order_idx": 0, "phase": "landing", "kind": "benefit", "bbox": [16, 100, 343, 200],
             "benefit": {"type": "max", "amount_krw": None, "rate_pct": 10, "cap_krw": 50000, "text": "최대 5만원"},
             "x_confidence": 0.4},
            {"element_id": "cta", "order_idx": 1, "phase": "landing", "kind": "cta", "bbox": [16, 400, 343, 52],
             "interactive": True, "contrast": 4.9, "label": "참여", "destination": "funnel_step_1",
             "urgency": "deadline",
             "urgency_detail": {"deadline_text": "11.30까지", "deadline_at": "2026-11-30", "remaining": None}},
            {"element_id": "nopos", "order_idx": 2, "phase": "landing", "kind": "decor", "bbox": None},
            {"element_id": "step1", "order_idx": 3, "phase": "funnel", "step_no": 1, "kind": "form", "bbox": None,
             "source": "manual_from_page_text", "evidence": ["얼굴 등록 후 카드 등록"],
             "fields": [{"name": "face", "type": "face", "sensitive": True, "required": True},
                        {"name": "card", "type": "payment_card", "sensitive": True, "required": None},
                        {"name": "nick", "type": "text", "sensitive": None, "required": False},
                        {"name": "memo"}]},
            {"element_id": "step2", "order_idx": 4, "phase": "funnel", "step_no": 2, "kind": "auth", "bbox": None,
             "fields": None},
        ],
    }


# ---- 스키마 v1 읽기 ----
def test_v1_doc_is_schema_valid():
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    errors = [f"{list(e.path)}: {e.message}" for e in jsonschema.Draft202012Validator(schema).iter_errors(v1_doc())]
    assert errors == []


def test_v1_fields_read_into_element():
    page = build_page(v1_doc(), RULES)
    el = {e.element_id: e for e in page.elements}
    assert page.viewport_h == 812 and page.page_height_px == 2000
    assert el["nopos"].y_top_px is None and el["step1"].y_top_px is None
    assert el["cta"].destination == "funnel_step_1" and el["ben"].destination is None
    assert el["ben"].benefit_key == "max|None|10|50000"
    assert el["ben"].grades["benefit_value"].rule_id == "S06-2R"            # 10% -> 규모 2
    assert el["ben"].grades["benefit_certainty"].rule_id == "S07-3"         # "최대" -> 확정성 3 (규모와 따로)
    # 마감 문구는 있는데 남은 시간을 못 쟀음 -> 등급 없음 + 미확인 슬롯 (3단계로 가정하지 않음)
    assert "time_urgency" not in el["cta"].grades and "S10" in page.unconfirmed_slots
    assert el["step2"].fields == () and el["step2"].interactive       # fields null = 항목 0개, auth = 조작 요소
    assert [(f.name, f.required, f.sensitive) for f in el["step1"].fields] == [
        ("face", True, True), ("card", None, True), ("nick", False, None), ("memo", None, None)]


def test_page_meta_keeps_sources_and_warnings():
    meta = page_meta(v1_doc())
    assert meta["schema_version"] == "v1" and meta["warnings"] == ["외부 글꼴 실패"]
    assert [s["index"] for s in meta["sources"]] == [0, 1]
    assert page_meta({"elements": []})["sources"] == [] and page_meta({})["warnings"] == []


def test_x_prefixed_facts_ignored_by_rules():
    rules = [ElementRule("X-1", "unfamiliar", "x_flag=true", "5", "설계 가정: 테스트"),
             ElementRule("X-2", "unfamiliar", "kind=quiz", "3", "설계 가정: 테스트")]
    doc = v1_doc()
    doc["elements"][2]["x_flag"] = True
    doc["elements"][2]["x_kind"] = "quiz"
    page = build_page(doc, rules)
    assert next(e for e in page.elements if e.element_id == "nopos").grades == {}


def test_bad_tristate_and_schema_version_rejected():
    doc = v1_doc()
    doc["elements"][3]["fields"][0]["required"] = "yes"
    with pytest.raises(ValueError, match="required"):
        build_page(doc, RULES)
    doc = v1_doc()
    doc["schema_version"] = "v9"
    with pytest.raises(ValueError, match="schema_version"):
        build_page(doc, RULES)


def test_face_signup_fixture_loads_with_unknowns_kept():
    doc = json.loads(FACE_SIGNUP.read_text(encoding="utf-8"))
    page = load_page(FACE_SIGNUP, RULEBOOK)
    raw = {e["element_id"]: e for e in doc["elements"]}
    for e in page.elements:
        r = raw[e.element_id]
        if r.get("bbox") is None:
            assert e.y_top_px is None
        for f, rf in zip(e.fields, r.get("fields") or []):
            assert f.required == rf.get("required") and f.sensitive == rf.get("sensitive")
    res = simulate(page, synthetic_bots(50), _params(), RngDice(42))
    assert len(res.sessions) == 50


# ---- 입력 항목 모름(null) ----
def _params(**over) -> dict:
    from pipo.params import load_engine_params
    p = dict(load_engine_params(PARAMS, placeholders=True).values)
    p.update(over)
    return p


def _bot() -> Bot:
    return Bot("b0", {ax: 3 for ax in AXES}, {ax: True for ax in AXES}, None)


def _field_page(*fields: InputField) -> Page:
    return Page("f", 1000, 812, (
        Element("cta", 0, "landing", "cta", y_top_px=0, is_cta=True),
        Element("form", 1, "funnel", "form", step_no=1, fields=fields),
    ))


def _dice() -> FixedDice:
    d = {(ax, C["R2"]): 0.5 for ax in AXES}
    d[("cta", C["CLICK"])] = 0.0
    return FixedDice(d)


def test_unknown_required_field_is_kept_unknown_and_not_counted():
    """required 모름(null)은 None으로 넘기고, 필수 입력 수(S14)에는 required = true만 센다 (지어내지 않음)."""
    res = simulate(_field_page(InputField("card", sensitive=True, required=None)), [_bot()], _params(), _dice())
    assert res.sessions[0]["end_type"] == "convert_submit"
    assert res.sessions[0]["M_final"] == 0.5 and res.sessions[0]["P_final"] == 1.0     # 등급 없는 입력 칸은 효과 없음
    page = build_page(v1_doc(), RULES)
    assert page.grades["required_fields"].rule_id == "S14-2"          # face만 필수 (card는 모름, nick은 선택)


# ---- 마찰 없음 / 기록용 사실 ----
def test_record_only_facts_change_nothing():
    """x_ 필드, evidence, sources·warnings를 더해도 결과 바이트가 같음.

    destination은 결정 D1 이후 CTA 참여 여부를 정하므로 기록용이 아님. 여기서는 "unknown"만 넣어
    키가 없을 때(None)와 같게 동작하는지(둘 다 cta_unknown_destination_as)를 본다.
    """
    params = _params()
    bots = synthetic_bots(200)
    base_doc = json.loads((ROOT / "tests" / "fixtures" / "mini_page.json").read_text(encoding="utf-8"))
    doc = copy.deepcopy(base_doc)
    doc.update(schema_version="v1", sources=[{"index": 0, "kind": "folder", "ref": "x"}], warnings=["w"],
               x_top=1)
    for e in doc["elements"]:
        # urgency_detail은 24슬롯(S10·S11)이 읽는 사실이 되어 기록용이 아님 -> 여기서 뺌
        e.update(x_note="메모", evidence=["근거"], source="manual", destination="unknown")

    def dump(d):
        r = simulate(build_page(d, RULES), bots, params, RngDice(42))
        return json.dumps([r.events, r.sessions], ensure_ascii=False).encode("utf-8")

    assert dump(base_doc) == dump(doc)


# ---- 스크린샷 없이 실행 ----
def test_cli_runs_v1_page_without_screenshot(tmp_path, tiny_data):
    from pipo.cli import main
    tr, pq = tiny_data
    page_dir = tmp_path / "page_only"
    page_dir.mkdir()
    page = page_dir / "face_signup_elements.json"
    shutil.copyfile(FACE_SIGNUP, page)
    assert not list(page_dir.glob("*.png"))

    def run(out):
        return main(["run", "--page", str(page), "--age", "25-34", "--n", "40", "--seed", "42", "--placeholders",
                     "--out", str(out), "--traits", str(tr), "--personas", str(pq), "--params", str(PARAMS),
                     "--sampling", str(SAMPLING), "--rulebook", str(RULEBOOK)])

    assert run(tmp_path / "a") == 0 and run(tmp_path / "b") == 0
    for name in ("events.jsonl", "sessions.jsonl", "bots.jsonl", "summary.json", "elements.json"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes(), name
    els = json.loads((tmp_path / "a" / "elements.json").read_text(encoding="utf-8"))
    assert all("destination" in e for e in els)


def test_run_path_modules_do_not_use_screenshot():
    """run 경로(cli·page·engine)는 스크린샷·그림 라이브러리·report를 쓰지 않음."""
    files = [ROOT / "src/pipo/cli.py", ROOT / "src/pipo/page.py", *sorted((ROOT / "src/pipo/engine").glob("*.py"))]
    for f in files:
        src = f.read_text(encoding="utf-8")
        for word in ("screenshot", "from PIL", "import PIL", "matplotlib", "pipo.report", ".png"):
            assert word not in src, (f.name, word)
