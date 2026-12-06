"""엔진 성질: 재현성, 순수성, 마찰 없는 요소, 공통 난수, V1 상식 검사 (mini_page)."""

from __future__ import annotations

import ast
import copy
import json

from conftest import RULEBOOK, ROOT, synthetic_bots

from pipo.engine import simulate, summarize
from pipo.page import build_page, load_rulebook
from pipo.rng import RngDice

ENGINE_DIR = ROOT / "src" / "pipo" / "engine"
RULES = load_rulebook(RULEBOOK)
BOTS = synthetic_bots(400)


def run(doc: dict, params: dict, seed: int = 42, bots=BOTS):
    return simulate(build_page(doc, RULES), bots, params, RngDice(seed))


def dumps(rows) -> bytes:
    return "\n".join(json.dumps(r, ensure_ascii=False) for r in rows).encode("utf-8")


def rates(res) -> dict:
    return summarize(res.sessions)["all"]


# ---- 재현성 ----
def test_same_seed_same_bytes(mini_doc, params):
    a, b = run(mini_doc, params), run(mini_doc, params)
    assert dumps(a.events) == dumps(b.events)
    assert dumps(a.sessions) == dumps(b.sessions)


def test_other_seed_differs(mini_doc, params):
    assert dumps(run(mini_doc, params, 42).events) != dumps(run(mini_doc, params, 43).events)


def test_bot_order_does_not_matter(mini_doc, params):
    a = run(mini_doc, params)
    b = run(mini_doc, params, bots=list(reversed(BOTS)))
    key = lambda s: s["persona_uuid"]  # noqa: E731
    assert dumps(sorted(a.sessions, key=key)) == dumps(sorted(b.sessions, key=key))


# ---- 순수성 ----
ALLOWED_IMPORTS = {"__future__", "math", "dataclasses", "typing", "collections", "pipo.rng"}


def test_engine_modules_are_pure():
    files = sorted(ENGINE_DIR.glob("*.py"))
    assert files
    for f in files:
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                names = []
            for n in names:
                assert n in ALLOWED_IMPORTS or n.startswith("pipo.engine"), f"{f.name}: import {n}"
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in ("open", "hash", "eval", "exec", "input"), f"{f.name}: {node.func.id}()"
            if isinstance(node, ast.Attribute) and node.attr == "random":
                raise AssertionError(f"{f.name}: .random 사용")


def test_rng_module_uses_only_seeded_generator():
    src = (ROOT / "src" / "pipo" / "rng.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            mods.add(node.module)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id != "hash"
    assert mods <= {"__future__", "hashlib", "typing", "numpy"}
    assert "import random" not in src and "np.random.seed" not in src


# ---- 마찰 없는 요소 ----
def _strip(sessions):
    return [{k: v for k, v in s.items()} for s in sessions]


def test_frictionless_elements_change_nothing(mini_doc, params):
    base = run(mini_doc, params)
    doc = copy.deepcopy(mini_doc)
    doc["elements"] += [
        {"element_id": "deco_a", "order_idx": 2, "phase": "landing", "kind": "image", "bbox": [0, 850, 375, 40]},
        {"element_id": "deco_b", "order_idx": 4, "phase": "landing", "kind": "divider", "bbox": [0, 1590, 375, 4]},
        {"element_id": "deco_c", "order_idx": 10, "phase": "funnel", "step_no": 1, "kind": "image"},
    ]
    more = run(doc, params)
    assert dumps(_strip(base.sessions)) == dumps(_strip(more.sessions))
    for e in more.events:
        if e["element_id"] in ("deco_a", "deco_b", "deco_c"):
            assert e["step"] in ("1_see",) and e["dM"] == 0 and e["dP"] == 0 and e["u"] is None


def test_decoration_change_placebo(mini_doc, params):
    """V1 플라시보: 맨 아래 장식 요소의 모양만 바꾸거나 빼도 결과가 같음."""
    base = run(mini_doc, params)
    doc = copy.deepcopy(mini_doc)
    foot = next(e for e in doc["elements"] if e["element_id"] == "footer_deco")
    foot.update(alt="다른 로고", bbox=[20, 2700, 300, 150], fg="#000000", bg="#FFFFFF")
    assert dumps(base.sessions) == dumps(run(doc, params).sessions)
    doc2 = copy.deepcopy(mini_doc)
    doc2["elements"] = [e for e in doc2["elements"] if e["element_id"] != "footer_deco"]
    assert dumps(base.sessions) == dumps(run(doc2, params).sessions)


# ---- 공통 난수 ----
def test_common_random_numbers(mini_doc, params):
    """요소 하나(혜택 금액)를 바꿔도, 두 실행에 모두 있는 다른 요소 판정의 u는 같음."""
    a = run(mini_doc, params)
    doc = copy.deepcopy(mini_doc)
    next(e for e in doc["elements"] if e["element_id"] == "benefit_main")["benefit"]["amount_krw"] = 20000
    b = run(doc, params)

    def umap(res):
        return {(e["persona_uuid"], e["element_id"], e["step"], e["rule_id"], e["detail"]): e["u"]
                for e in res.events if e["u"] is not None}

    ua, ub = umap(a), umap(b)
    common = [k for k in ua if k in ub and k[1] != "benefit_main"]
    assert len(common) > 500
    assert all(ua[k] == ub[k] for k in common)
    # R2 (축에 묶인 성격 값)도 같음
    assert [v["r2_u"] for v in a.bot_values] == [v["r2_u"] for v in b.bot_values]


# ---- V1 상식 검사 ----
def _with_benefit(doc, amount):
    d = copy.deepcopy(doc)
    next(e for e in d["elements"] if e["element_id"] == "benefit_main")["benefit"]["amount_krw"] = amount
    return d


def test_v1_benefit_grade_up_conversion_not_down(mini_doc, params):
    prev = None
    for amount in (500, 1000, 5000, 20000, 60000):   # 혜택 등급 1 -> 5
        r = rates(run(_with_benefit(mini_doc, amount), params))
        if prev is not None:
            assert r["click_rate"] >= prev["click_rate"]
            assert r["submit_rate"] >= prev["submit_rate"]
        prev = r


def test_v1_more_fields_conversion_not_up(mini_doc, params):
    prev = None
    for k in range(0, 5):
        d = copy.deepcopy(mini_doc)
        form = next(e for e in d["elements"] if e["element_id"] == "step1_form")
        # required를 적어 둠: 결정 D3 이후 required 모름은 선택 항목(부담 0)이라 이 검사가 비게 됨
        form["fields"] = form["fields"] + [{"name": f"extra{i}", "sensitive": i % 2 == 0, "required": True}
                                           for i in range(k)]
        r = rates(run(d, params))
        if prev is not None:
            assert r["submit_rate"] <= prev["submit_rate"]
            assert r["click_rate"] == prev["click_rate"]   # funnel 앞은 그대로
        prev = r


def test_v1_more_funnel_steps_conversion_not_up(mini_doc, params):
    base = rates(run(mini_doc, params))
    d = copy.deepcopy(mini_doc)
    d["elements"].append({"element_id": "step3_auth", "order_idx": 12, "phase": "funnel", "step_no": 3,
                          "kind": "form", "contrast": 4.6, "bbox": [16, 200, 343, 48],
                          "fields": [{"name": "otp", "sensitive": False}]})
    assert rates(run(d, params))["submit_rate"] <= base["submit_rate"]


def test_v1_benefit_moved_up_helps_low_t2_most(mini_doc, params):
    """혜택을 위로 올리면 T2 낮은 봇의 클릭이 가장 많이 오름 (축_정의 4-5).

    CTA를 sticky로 둬서 모든 봇이 CTA를 볼 수 있게 하고, 혜택 위치만 80% -> 30%로 옮김.
    """
    def variant(y):
        d = copy.deepcopy(mini_doc)
        for e in d["elements"]:
            if e["element_id"] == "cta_main":
                e["sticky"] = True
            if e["element_id"] == "benefit_main":
                e["bbox"] = [16, y, 343, 200]
        land = sorted((e for e in d["elements"] if e["phase"] == "landing"),
                      key=lambda e: (0 if e.get("sticky") else 1, e["bbox"][1]))
        for i, e in enumerate(land):
            e["order_idx"] = i
        return d

    low_pos, high_pos = run(variant(2400), params), run(variant(900), params)
    by = {bt.persona_uuid: bt.levels["T2"] for bt in BOTS}

    def click(res, levels):
        ss = [s for s in res.sessions if by[s["persona_uuid"]] in levels]
        return sum(s["clicked"] for s in ss) / len(ss)

    gain_low = click(high_pos, {1, 2}) - click(low_pos, {1, 2})
    gain_high = click(high_pos, {5}) - click(low_pos, {5})
    assert gain_low > 0
    assert gain_low >= gain_high


def test_end_types_cover_known_set(mini_doc, params):
    from pipo.engine import END_TYPES
    res = run(mini_doc, params)
    assert {s["end_type"] for s in res.sessions} <= set(END_TYPES)
    for s in res.sessions:
        if s["end_type"] in ("exit_intent", "exit_patience"):
            assert abs(sum(s["exit_share"].values()) - 1.0) < 1e-9


def test_events_have_required_columns(mini_doc, params):
    res = run(mini_doc, params)
    need = ("step", "element_id", "dM", "dP", "M_after", "P_after", "axis", "u", "p", "rule_id")
    assert all(all(k in e for k in need) for e in res.events)
    # 장부가 맞는지: 봇마다 M_after = M0 + Σ dM
    m0 = {v["persona_uuid"]: v["M0"] for v in res.bot_values}
    acc: dict = {}
    for e in res.events:
        acc[e["persona_uuid"]] = acc.get(e["persona_uuid"], m0[e["persona_uuid"]]) + e["dM"]
        assert abs(acc[e["persona_uuid"]] - e["M_after"]) < 1e-9




def test_same_benefit_counted_once(mini_doc, params):
    """같은 혜택 사실(type·금액·비율·상한)이 두 요소에 있으면 한 봇은 한 번만 의향을 올림 (설계 가정)."""
    doc = copy.deepcopy(mini_doc)
    ben = next(e for e in doc["elements"] if e.get("benefit"))
    dup = copy.deepcopy(ben)
    dup["element_id"] = ben["element_id"] + "_dup"
    dup["order_idx"] = ben["order_idx"]
    doc["elements"].append(dup)
    res = run(doc, params)
    for e in res.events:
        if e["element_id"] == dup["element_id"] and e["step"] == "3_intent":
            assert e["outcome"] == "benefit_repeat" and e["dM"] == 0.0
