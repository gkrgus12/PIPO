"""파라미터 TBD 거부, 요소 규칙표, 봇 추출(중첩 표본), CLI 실행 재현성."""

from __future__ import annotations

import json
import math

import pytest
import yaml
from conftest import LEGACY_RULEBOOK, MINI, PARAMS, ROOT, RULEBOOK, SAMPLING

from pipo.cli import main
from pipo.page import load_page
from pipo.params import ParamsTBDError, load_engine_params, load_sampling, tbd_keys
from pipo.sample import age_weight, sample_bots

# 슬롯 세기 20개 (엔진_패치노트.md D12·D14): 전부 근거 없는 임시값이라 TBD
SLOT_TBD = {"k05", "k07", "a07", "k09", "k12", "k13", "k14", "k15", "k16", "k17", "k18", "k19", "k20", "k21", "k22",
            "k23", "w23", "k24", "b24", "k_urg"}
EXPECTED_TBD = {"op_difficulty_mult", "op_fail_patience_cost", "t2_reach_depth_screens", "m_cap", "click_tau",
                "urgency_drop", "delta_rejudge", "benefit_base_gain"} | SLOT_TBD


# ---- 파라미터 ----
def test_tbd_refused_without_placeholders():
    with pytest.raises(ParamsTBDError) as ei:
        load_engine_params(PARAMS, placeholders=False)
    assert set(ei.value.keys) == EXPECTED_TBD
    assert "benefit_base_gain" in str(ei.value)


def test_placeholders_flagged():
    lp = load_engine_params(PARAMS, placeholders=True)
    assert lp.has_placeholder
    assert set(lp.placeholder_keys) == EXPECTED_TBD                    # depth_unit = screens (D8): 화면 수 표를 씀
    assert lp.values["depth_unit"] == "screens" and lp.status["depth_unit"] == "assumed"
    assert all(lp.status[k] == "TBD" for k in SLOT_TBD)                # 새 숫자는 전부 TBD
    assert lp.values["benefit_base_gain"] == 0.1 and lp.values["click_tau"] == 0.1 and lp.values["m_cap"] == 1.0
    assert lp.values["t1_fail_prob"] == {1: 0.4, 3: 0.15, 5: 0.02}
    assert set(tbd_keys(PARAMS)) == EXPECTED_TBD


def test_filled_params_have_no_placeholder(tmp_path):
    raw = yaml.safe_load(PARAMS.read_text(encoding="utf-8"))
    for v in raw.values():
        if isinstance(v, dict) and v.get("value") is None:
            v["value"], v["status"] = v["placeholder"], "assumed"
    p = tmp_path / "filled.yaml"
    p.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    lp = load_engine_params(p, placeholders=False)
    assert not lp.has_placeholder and lp.placeholder_keys == []


def test_screens_unit_uses_page_end(tmp_path):
    from pipo.engine import AXES, Bot, simulate
    from pipo.rng import FixedDice
    lp = load_engine_params(PARAMS, placeholders=True)
    vals = dict(lp.values)
    vals["depth_unit"] = "screens"
    vals["t2_reach_depth_screens"] = {1: 1.5, 3: 3.0, 5: "end"}
    page = load_page(MINI, RULEBOOK)
    b = Bot("s", {ax: 5 for ax in AXES}, {ax: True for ax in AXES}, None)
    res = simulate(page, [b], vals, FixedDice({("T2", 2): 1.0}, default=0.99))
    assert res.sessions[0]["depth"] == pytest.approx(3000 / 812)


def test_depth_unit_screens_reads_screens_table(tmp_path):
    raw = yaml.safe_load(PARAMS.read_text(encoding="utf-8"))
    raw["depth_unit"]["value"] = "screens"
    p = tmp_path / "screens.yaml"
    p.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ParamsTBDError) as ei:
        load_engine_params(p, placeholders=False)
    assert "t2_reach_depth_screens" in ei.value.keys and "depth_unit" not in ei.value.keys
    lp = load_engine_params(p, placeholders=True)
    assert lp.values["depth_unit"] == "screens" and "t2_reach_depth_pct" not in lp.values
    assert "t2_reach_depth_screens" in lp.placeholder_keys
    raw["depth_unit"]["value"] = "meters"
    p.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ValueError, match="depth_unit"):
        load_engine_params(p, placeholders=True)


def test_decision_d1_d4_params_are_assumed():
    """결정 D1·D2·D3 (2026-11-29) 파라미터 값과 status. TBD가 아니므로 --placeholders 없이도 읽힘."""
    lp = load_engine_params(PARAMS, placeholders=True)
    assert lp.values["m0_unscored"] == 0.5 and lp.values["m0_unscored"] == lp.values["m0_by_interest"][3]
    assert lp.values["cta_unknown_destination_as"] == "participation"
    for k in ("m0_unscored", "cta_unknown_destination_as"):
        assert lp.status[k] == "assumed" and k not in lp.placeholder_keys


# ---- 요소 규칙표 ----
def test_mini_page_grades():
    page = load_page(MINI, RULEBOOK)
    g = {e.element_id: {k: (v.level, v.rule_id) for k, v in e.grades.items()} for e in page.elements}
    assert g["hero_title"] == {} and g["hero_image"] == {} and g["footer_deco"] == {}
    assert g["benefit_main"] == {"benefit_value": (3, "S06-3A"), "benefit_certainty": (5, "S07-5")}
    assert g["cta_main"] == {"cta_size": (4, "S01-4"), "cta_contrast": (4, "S02-4"), "cta_access": (3, "S04-3")}
    assert g["step2_app"] == {"cta_size": (4, "S01-4"), "cta_contrast": (4, "S02-4"), "cta_access": (5, "S04-5")}
    assert g["step1_form"] == {}                       # 입력 폼은 S01~S05 대상이 아님 (cta·auth·app_install만)
    assert {k: (v.level, v.rule_id) for k, v in page.grades.items()} == {
        "funnel_steps": (2, "S13-2"), "required_fields": (2, "S14-2")}
    # 평가 대상인데 못 잰 슬롯: 등급을 지어내지 않고 목록으로 남김.
    # D18: 첫 장 CTA의 목적지·전환 정보가 없으면 S17, 팝업을 확인했다는 표시(modal_checked)가 없으면 S20도 미확인
    assert page.unconfirmed_slots == ("S03", "S05", "S09", "S10", "S15", "S16", "S17", "S18", "S19", "S20", "S21",
                                      "S23", "S24")
    assert page.status == "ok" and page.path_complete is True
    form = next(e for e in page.elements if e.element_id == "step1_form")
    assert [(f.name, f.sensitive) for f in form.fields] == [("name", False), ("phone", True)]
    notice = next(e for e in page.elements if e.element_id == "notice_long")
    assert notice.is_text and notice.text_chars == 420


def test_benefit_type_adjust_and_unknown_fields(tmp_path):
    doc = json.loads(MINI.read_text(encoding="utf-8"))
    for e in doc["elements"]:
        if e["element_id"] == "benefit_main":
            e["benefit"] = {"type": "lottery", "amount_krw": 1000000, "rate_pct": None}
            e["harness_confidence"] = 0.7          # 모르는 필드
            e["screenshot_crop"] = {"x": 1}
    doc["unknown_top"] = [1, 2]
    p = tmp_path / "p.json"
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    page = load_page(p, RULEBOOK)
    b = next(e for e in page.elements if e.element_id == "benefit_main")
    # 규모(S06)와 확정성(S07)은 따로 매김. 추첨이라고 규모 등급을 깎지 않는다 (엔진이 곱해서 반영)
    assert (b.grades["benefit_value"].level, b.grades["benefit_value"].rule_id) == (5, "S06-5A")
    assert (b.grades["benefit_certainty"].level, b.grades["benefit_certainty"].rule_id) == (1, "S07-1")


def test_slot_rulebook_covers_24_slots():
    import csv

    from pipo.engine import SLOTS
    with open(RULEBOOK, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert list(rows[0]) == ["rule_id", "grade_id", "pattern", "grade", "rationale"]
    assert {r["grade_id"] for r in rows} == {sid for _, sid, _ in SLOTS} and len(SLOTS) == 24


def test_rulebook_rationale_is_design_assumption():
    """옛 6종 규칙표 (엔진 미사용, 파일은 남겨 둠)."""
    import csv
    with open(LEGACY_RULEBOOK, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert rows and list(rows[0]) == ["rule_id", "grade_id", "pattern", "grade", "rationale"]
    assert all(r["rationale"].startswith("설계 가정") for r in rows)
    assert {r["grade_id"] for r in rows} == {"cta_ident", "benefit", "unfamiliar", "urgency", "readability", "defects"}


# ---- 봇 추출 ----
def _personas(n=800):
    out = []
    for i in range(n):
        out.append({"persona_uuid": f"p{i:04d}", "age": 20 + (i * 7) % 31, "sex": "여자", "region": "서울",
                    "row_idx": i, "levels": {}, "trait_status": {}, "interest_level": None})
    return out


def test_nested_sample_and_spill_cap():
    sampling = load_sampling(SAMPLING).values
    ps = _personas()
    s50, _ = sample_bots(ps, (30, 39), 50, 42, sampling)
    s100, info = sample_bots(ps, (30, 39), 100, 42, sampling)
    ids50 = [b["persona_uuid"] for b in s50]
    ids100 = [b["persona_uuid"] for b in s100]
    assert len(ids50) == 50 and len(ids100) == 100 and len(set(ids100)) == 100
    assert set(ids50) <= set(ids100)
    assert ids100[:50] == ids50 or set(ids50) <= set(ids100)
    out = sum(not b["in_target"] for b in s100)
    assert 0 < out <= math.floor(0.2 * 100)
    assert info["n_out_target"] == out
    for b in s100:
        assert b["sample_weight"] == pytest.approx(age_weight(b["age"], 30, 39, 5)[0])
        assert 30 - 15 <= b["age"] <= 39 + 15
    s100b, _ = sample_bots(ps, (30, 39), 100, 42, sampling)
    assert [b["persona_uuid"] for b in s100b] == ids100
    s100c, _ = sample_bots(ps, (30, 39), 100, 43, sampling)
    assert [b["persona_uuid"] for b in s100c] != ids100


def test_age_weight():
    assert age_weight(35, 30, 39, 5) == (1.0, True)
    w, inside = age_weight(25, 30, 39, 5)
    assert not inside and w == pytest.approx(math.exp(-25 / 50))


# ---- CLI ----
def _cli(out, tr, pq, extra=()):
    return main(["run", "--page", str(MINI), "--age", "30-39", "--n", "60", "--seed", "42", "--out", str(out),
                 "--traits", str(tr), "--personas", str(pq), "--params", str(PARAMS), "--sampling", str(SAMPLING),
                 "--rulebook", str(RULEBOOK), *extra])


def test_cli_run_twice_bytes_identical(tmp_path, tiny_data):
    tr, pq = tiny_data
    assert _cli(tmp_path / "a", tr, pq, ["--placeholders"]) == 0
    assert _cli(tmp_path / "b", tr, pq, ["--placeholders"]) == 0
    for name in ("events.jsonl", "sessions.jsonl", "bots.jsonl", "summary.json"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes(), name
    cfg = json.loads((tmp_path / "a" / "run_config.json").read_text(encoding="utf-8"))
    assert cfg["engine_version"] == "v1.3" and cfg["has_placeholder"] is True
    info = cfg["engine_info"]
    assert info["rulebook"] == "slot_rulebook_v1.csv" and info["depth_unit"] == "screens"
    assert info["page_status"] == "ok" and "S09" in info["unconfirmed_slots"]
    assert "benefit_base_gain" in cfg["placeholder_keys"]
    assert cfg["unscored_axes"] == ["T7"]
    assert len(cfg["inputs"]["page"]["sha256"]) == 64
    summ = json.loads((tmp_path / "a" / "summary.json").read_text(encoding="utf-8"))
    assert summ["all"]["n"] == 60 and abs(sum(summ["all"]["end_rates"].values()) - 1) < 1e-9
    bots = [json.loads(x) for x in (tmp_path / "a" / "bots.jsonl").read_text(encoding="utf-8").splitlines()]
    assert all(b["trait_status"]["T7"] == "unscored" and b["levels"]["T7"] == 3 for b in bots)
    assert all(b["M0"] == 0.5 for b in bots)   # 결정 D2 개정 (2026-12-01): INT 미채점 = INT 3단계 시작값


def test_cli_run_prints_submit_first(tmp_path, tiny_data, capsys):
    """결정 D4: 첫 줄 = 제출 전환(기본 지표), 둘째 줄 = 참여 CTA 클릭(보조). summary에도 기본 지표 키."""
    tr, pq = tiny_data
    capsys.readouterr()
    assert _cli(tmp_path / "a", tr, pq, ["--placeholders"]) == 0
    lines = capsys.readouterr().out.splitlines()
    summ = json.loads((tmp_path / "a" / "summary.json").read_text(encoding="utf-8"))["all"]
    assert lines[0].startswith("임시값 ") and f"제출 전환(기본 지표) {summ['submit_rate']:.3f}" in lines[0]
    assert lines[1].startswith(f"보조: 참여 CTA 클릭 {summ['participation_click_rate']:.3f}")
    assert summ["primary_metric"] == "submit" and summ["primary_rate"] == summ["submit_rate"]
    assert summ["participation_click_rate"] == summ["click_rate"]


def test_cli_refuses_tbd_and_existing_dir(tmp_path, tiny_data, capsys):
    tr, pq = tiny_data
    assert _cli(tmp_path / "x", tr, pq) == 1
    assert "benefit_base_gain" in capsys.readouterr().err
    assert not (tmp_path / "x").exists()
    assert _cli(tmp_path / "y", tr, pq, ["--placeholders"]) == 0
    before = (tmp_path / "y" / "events.jsonl").read_bytes()
    assert _cli(tmp_path / "y", tr, pq, ["--placeholders"]) == 1
    assert (tmp_path / "y" / "events.jsonl").read_bytes() == before


REAL_TRAITS = ROOT / "data" / "segment" / "trait_score_v2_T1_T2_T3_T4_T5_T6.jsonl"
REAL_PERSONAS = ROOT / "data" / "segment" / "sample_ext_2500.parquet"


@pytest.mark.skipif(not (REAL_TRAITS.exists() and REAL_PERSONAS.exists()), reason="표본 데이터 없음 (git 제외)")
def test_cli_real_sample_bytes_identical(tmp_path):
    args = ["run", "--page", str(MINI), "--age", "30-39", "--n", "100", "--seed", "42", "--placeholders",
            "--traits", str(REAL_TRAITS), "--personas", str(REAL_PERSONAS)]
    assert main([*args, "--out", str(tmp_path / "a")]) == 0
    assert main([*args, "--out", str(tmp_path / "b")]) == 0
    assert (tmp_path / "a" / "events.jsonl").read_bytes() == (tmp_path / "b" / "events.jsonl").read_bytes()
