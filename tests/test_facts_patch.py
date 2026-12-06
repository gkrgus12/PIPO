"""사람이 확인한 사실 덧붙이기 (pipo.facts_patch, schemas/facts_patch_v1.json)."""
import json
from pathlib import Path

import pytest

from pipo import harness_adapter
from pipo import slots as S
from pipo.contracts import PageSource
from pipo.facts_patch import FactsPatchError, apply_patch, load_patch, validate_patch
from pipo.paths import config_path
from pipo.pipeline import stored_page_id

ROOT = Path(__file__).resolve().parents[1]
MINI = ROOT / "tests" / "fixtures" / "mini_page.json"
P1 = ROOT / "fixtures" / "synthetic" / "p1_coupon.json"          # 스키마 v1 fixture (어댑터는 v1만 받음)
RULES = S.load_slot_rulebook(config_path("config/slot_rulebook_v1.csv"))


def _doc():
    return json.loads(MINI.read_text(encoding="utf-8"))


def _levels(doc):
    sg = S.grade_slots(doc, RULES)
    return {S.SLOT_NO[k]: g.level for k, g in sg.page.items()}, S.unconfirmed_slots(doc, sg)


PATCH = {
    "schema_version": "facts-patch-v1",
    "note": "합성 시험용",
    "page": {"min_spend_krw": 300000, "auth": {"type": "identity", "count": 1}, "modal_checked": True,
             "conditions": [{"type": "min_purchase", "text": "월 30만원 이상 이용"}], "required_hscroll_px": 0,
             "invite": {"share_required": False, "invite_count": 0, "invitee_action": None}},
    "elements": {"cta_main": {"context_switch": "same_tab"},
                 "step1_form": {"fields": [{"name": "phone", "required": True, "data_category": "contact"},
                                           {"name": "name", "data_category": "basic"}]}},
}


def test_patch_adds_facts_and_counts_them():
    doc = _doc()
    before, unconfirmed = _levels(doc)
    assert {"S09", "S15", "S16", "S17", "S20"} <= set(unconfirmed)
    out, n = apply_patch(doc, PATCH)
    assert n == 6 + 1 + 3                                   # 최상위 6 + cta 1 + 입력 칸 키 3
    assert doc == _doc()                                    # 원본은 그대로
    after, unconfirmed = _levels(out)
    assert (after["S09"], after["S15"], after["S16"], after["S17"], after["S20"], after["S21"], after["S23"]) == (5, 4, 4, 1, 1, 1, 1)
    assert not {"S09", "S15", "S16", "S17", "S20"} & set(unconfirmed)
    assert out["warnings"][-1].startswith("사람이 입력한 사실 10개")
    cta = next(e for e in out["elements"] if e["element_id"] == "cta_main")
    assert cta["evidence"][-1] == "사람이 입력한 사실: context_switch"
    assert apply_patch(doc, PATCH) == (out, n)              # 같은 입력이면 같은 결과


def test_patch_changes_page_id_even_when_only_top_level_facts_change():
    doc = _doc()
    out, _ = apply_patch(doc, {"schema_version": "facts-patch-v1", "page": {"min_spend_krw": 50000}})
    assert stored_page_id(out) != stored_page_id(doc)
    assert stored_page_id({**doc, "min_spend_krw": None}) == stored_page_id(doc)      # 값이 없으면 id는 그대로


@pytest.mark.parametrize("bad", [
    {"page": {"min_spend_krw": 1}},                                           # schema_version 없음
    {"schema_version": "facts-patch-v1", "page": {"page_id": "x"}},           # 허용하지 않는 최상위 키
    {"schema_version": "facts-patch-v1", "page": {"elements": []}},
    {"schema_version": "facts-patch-v1", "elements": {"cta_main": {"kind": "button"}}},   # 구조 필드는 못 바꿈
    {"schema_version": "facts-patch-v1", "elements": {"cta_main": {}}},
    {"schema_version": "facts-patch-v1", "grades": {"S09": 5}},               # 등급은 적지 않음
])
def test_patch_format_errors(bad):
    with pytest.raises(FactsPatchError):
        validate_patch(bad)


def test_patch_must_match_existing_elements_and_fields():
    with pytest.raises(FactsPatchError, match="element_id"):
        apply_patch(_doc(), {"schema_version": "facts-patch-v1", "elements": {"no_such": {"progress": "step"}}})
    with pytest.raises(FactsPatchError, match="입력 칸 이름"):
        apply_patch(_doc(), {"schema_version": "facts-patch-v1",
                             "elements": {"step1_form": {"fields": [{"name": "ssn", "data_category": "high"}]}}})


def test_adapter_applies_patch_file_and_rejects_bad_values(tmp_path):
    p = tmp_path / "patch.json"
    first = json.loads(P1.read_text(encoding="utf-8"))["elements"][0]["element_id"]
    patch = {"schema_version": "facts-patch-v1", "page": {"min_spend_krw": 300000, "auth": {"type": "none", "count": 0}},
             "elements": {first: {"progress": "none"}}}
    p.write_text(json.dumps(patch, ensure_ascii=False), encoding="utf-8")
    assert load_patch(p) == patch
    src = (PageSource("folder", str(P1), str(P1)),)
    out = harness_adapter.extract(src, (375, 812), facts_patch=str(p))      # 덧붙인 결과도 스키마 v1 검증을 통과
    assert out["min_spend_krw"] == 300000 and any("사람이 입력한 사실 3개" in w for w in out["warnings"])
    assert harness_adapter.extract(src, (375, 812)).get("min_spend_krw") is None
    p.write_text(json.dumps({"schema_version": "facts-patch-v1", "page": {"auth": {"type": "retina"}}}), encoding="utf-8")
    with pytest.raises(harness_adapter.FactsValidationError):                # 값은 page_facts_v1 스키마가 거름
        harness_adapter.extract(src, (375, 812), facts_patch=str(p))
    with pytest.raises(FileNotFoundError):
        harness_adapter.extract(src, (375, 812), facts_patch=str(tmp_path / "none.json"))


def test_cli_passes_facts_patch():
    import argparse
    from pipo.cli import _request, register_simulate
    ap = argparse.ArgumentParser(); register_simulate(ap.add_subparsers())
    args = ap.parse_args(["simulate", "--facts", str(MINI), "--age", "25-34", "--topic", "t", "--facts-patch", "p.json"])
    assert _request(args).facts_patch == "p.json"
