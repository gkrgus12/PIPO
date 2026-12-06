"""계약 3종 검사: 요소 사실 스키마 v1, 봇 집단 형식 문서, RunRequest 입력 검증."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

jsonschema = pytest.importorskip("jsonschema")

from pipo.contracts import PageSource, RunRequest  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "schemas" / "page_facts_v1.json"


def _validator():
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator(schema)


def test_face_signup_fixture_matches_schema_v1():
    doc = json.loads((ROOT / "fixtures" / "face_signup_elements.json").read_text(encoding="utf-8"))
    errors = [f"{list(e.path)}: {e.message}" for e in _validator().iter_errors(doc)]
    assert errors == []


def test_schema_rejects_scores_and_unknown_fields():
    v = _validator()
    base = {"schema_version": "v1", "page_id": "p", "viewport": {"w": 375, "h": 812}, "page_height_px": 1000,
            "elements": [{"element_id": "a", "order_idx": 0, "phase": "landing", "kind": "cta"}]}
    assert list(v.iter_errors(base)) == []
    scored = json.loads(json.dumps(base))
    scored["elements"][0]["score"] = 4          # 하네스는 점수를 내지 않음
    assert list(v.iter_errors(scored))
    ext = json.loads(json.dumps(base))
    ext["elements"][0]["x_new_fact"] = 1        # 합의 전 새 사실은 x_ 접두어로 허용
    assert list(v.iter_errors(ext)) == []


def test_bot_pool_doc_lists_required_columns():
    text = (ROOT / "schemas" / "bot_pool_v1.md").read_text(encoding="utf-8")
    for col in ("persona_uuid", "age", "sex", "province", "T1_status", "INT_status", "parquet_sha256"):
        assert f"`{col}`" in text or f'"{col}"' in text


def test_run_request_validation():
    page = (PageSource("folder", "testpage_face_signup"),)
    RunRequest(pages=page, age_range=(25, 34), topic="finance")
    with pytest.raises(ValueError):
        RunRequest(pages=page, age_range=(25, 34), topic=" ")
    with pytest.raises(ValueError):
        RunRequest(pages=page, age_range=(40, 30), topic="finance")
    with pytest.raises(ValueError):
        RunRequest(pages=(), age_range=(25, 34), topic="finance")
    with pytest.raises(ValueError):
        PageSource("screenshot", "x.png")
