"""민감도 측정 공통: 설정·봇 읽기, 엔진 실행 한 번, 실행마다 기록할 것 (엔진_패치노트.md 8-3, 8-9).

엔진을 직접 부른다 (`pipo.engine.simulate`). 엔진 안에 측정용 분기는 없다.
숫자를 바꿀 때는 설정 파일을 고치지 않고 읽어 온 값(dict)을 복사해 덮어쓴다.
"""

from __future__ import annotations

import copy
import csv
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

from pipo.engine import AXES, Bot, simulate, summarize
from pipo.engine.ledger import END_ORDER
from pipo.engine.model import UNIT_INTERVAL_KEYS
from pipo.params import load_engine_params, load_sampling
from pipo.paths import config_path, default_db_path
from pipo.personas import to_bot
from pipo.rng import RngDice
from pipo.sample import sample_bots
from pipo.store import open_store

TOPIC = "shopping"
AGE_RANGE = (19, 99)                 # 봇 집단의 나이 전 범위 (모든 후보가 타깃 안)
BASE_SEED = 42
NOISE_SEEDS = (42, 43, 44, 45, 46)
AXIS_KEYS = (*AXES, "INT")
LEVELS = (1, 2, 3, 4, 5)
EXIT_GAUGE = {"exit_intent": "dM", "exit_patience": "dP"}
NO_EXIT = "없음"
_SLOT_RULE = re.compile(r"-(S\d\d)$")
# 0~1로 자르는 숫자 (8-9): 확률 표, 시작 의향, 엔진이 0~1을 요구하는 세기
CLAMP_01 = frozenset({"t1_fail_prob", "t2_read_prob", "t3_retry_prob", "m0_by_interest", "m0_unscored",
                      *UNIT_INTERVAL_KEYS})


def base_params() -> dict:
    """설정 파일의 값 + placeholder (임시값을 쓰는 실행)."""
    return load_engine_params(config_path("config/engine_params_v1.yaml"), placeholders=True).values


def sampling_values() -> dict:
    return load_sampling(config_path("config/sampling_v1.yaml")).values


class Pool:
    """로컬 DB의 봇 집단 하나. 후보는 한 번만 읽고, 추출은 저장소의 sample_bots를 그대로 쓴다."""

    def __init__(self, pool_version: str, db: str | None = None) -> None:
        self.version = pool_version
        sv = sampling_values()
        self._sv = sv
        with open_store(db or default_db_path().as_posix()) as repo:
            self._cands = repo.candidates(AGE_RANGE, sigma=float(sv["age_sigma"]),
                                          k=float(sv["candidate_range_sigma"]), pool_version=pool_version,
                                          topic=TOPIC)
        self._cache: dict[tuple[int, int], list[dict]] = {}

    def chosen(self, seed: int, n: int) -> list[dict]:
        key = (seed, n)
        if key not in self._cache:
            picked, info = sample_bots(self._cands, AGE_RANGE, n, seed, self._sv)
            if info["short"] or info["n_out_target"]:
                raise RuntimeError(f"봇 추출이 기대와 다름: {info}")
            self._cache[key] = picked
        return self._cache[key]


def numeric_params(params: dict) -> list[str]:
    """E1 대상: 엔진이 읽는 숫자. 문자열 선택값은 뺀다 (설정 파일에 적힌 순서)."""
    out = []
    for k, v in params.items():
        if isinstance(v, bool) or isinstance(v, str):
            continue
        if isinstance(v, (int, float)) or (isinstance(v, dict) and any(_is_num(x) for x in v.values())):
            out.append(k)
    return out


def _is_num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def scaled(params: dict, key: str, factor: float) -> tuple[dict, str]:
    """params[key]에 factor를 곱한 사본과 메모. 표는 숫자 칸 전부에 같은 배수 ("end" 같은 글자는 그대로)."""
    out = copy.deepcopy(params)
    notes = []

    def one(x):
        if not _is_num(x):
            notes.append(f"글자 값 {x!r}는 그대로")
            return x
        y = float(x) * factor
        if key in CLAMP_01 and not 0.0 <= y <= 1.0:
            notes.append(f"{y:.6g} -> 0~1로 자름")
            y = min(1.0, max(0.0, y))
        return y

    v = params[key]
    out[key] = {k: one(x) for k, x in v.items()} if isinstance(v, dict) else one(v)
    if key == "t4_allowed_steps":
        notes.append("정수 표지만 엔진이 실수를 받아 그대로 씀")
    return out, "; ".join(dict.fromkeys(notes))


def exit_reasons(res, only: set | None = None) -> tuple[list[tuple[str, float]], int]:
    """이탈 사유의 슬롯별 비율 (큰 순), 이탈한 봇 수.

    엔진의 exit_share와 같은 식을 요소가 아니라 슬롯으로 묶는다 (8-9): 이탈한 봇마다 0을 넘긴 계기판을
    깎은 이벤트의 감소량을 슬롯 번호별로 나눠 합이 1이 되게 하고, 이탈한 봇 전체에서 평균한다.
    only를 주면 그 봇들만 (축 단계별로 볼 때).
    """
    gauge = {s["persona_uuid"]: EXIT_GAUGE[s["end_type"]] for s in res.sessions if s["end_type"] in EXIT_GAUGE
             and (only is None or s["persona_uuid"] in only)}
    if not gauge:
        return [], 0
    per_bot: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for e in res.events:
        key = gauge.get(e["persona_uuid"])
        if key is None:
            continue
        d = e[key]
        if d < 0:
            m = _SLOT_RULE.search(e["rule_id"] or "")
            label = m.group(1) if m else ("OPFAIL" if e["rule_id"] == "E2-FAILCOST" else str(e["rule_id"]))
            per_bot[e["persona_uuid"]][label] += -d
    total: dict[str, float] = defaultdict(float)
    for uid in gauge:
        parts = per_bot.get(uid) or {}
        s = sum(parts.values())
        if s > 0:
            for label, v in parts.items():
                total[label] += v / s
    n = len(gauge)
    ranked = sorted(((label, v / n) for label, v in total.items()), key=lambda t: (-t[1], t[0]))
    return ranked, n


def top1(reasons: list[tuple[str, float]]) -> str:
    return reasons[0][0] if reasons else NO_EXIT


def top3(reasons: list[tuple[str, float]]) -> str:
    return ">".join(label for label, _ in reasons[:3]) or NO_EXIT


def run_once(page, chosen: list[dict], params: dict, seed: int, *, fix_axis: str | None = None) -> dict:
    """엔진 실행 한 번 -> 기록 (8-3). fix_axis를 주면 모든 봇의 그 축 단계를 3으로 (INT는 관심 단계)."""
    bots = [to_bot(b) for b in chosen]
    if fix_axis == "INT":
        bots = [Bot(b.persona_uuid, b.levels, b.scored, 3) for b in bots]
    elif fix_axis is not None:
        bots = [Bot(b.persona_uuid, {**b.levels, fix_axis: 3}, b.scored, b.interest_level) for b in bots]
    res = simulate(page, bots, params, RngDice(seed))
    if res.status != "ok":
        raise RuntimeError(f"실행되지 않음: {res.status}")
    block = summarize(res.sessions)["all"]
    reasons, n_exit = exit_reasons(res)
    # 축 단계는 원래 봇의 단계로 나눈다 (3으로 고정한 실행도 같은 사람끼리 비교되게)
    level_of = {b["persona_uuid"]: {**b["levels"], "INT": b.get("interest_level")} for b in chosen}
    by_axis = {ax: {lv: [0, 0] for lv in LEVELS} for ax in AXIS_KEYS}
    by_axis_end = {ax: {lv: Counter() for lv in LEVELS} for ax in AXIS_KEYS}
    for s in res.sessions:
        lv = level_of[s["persona_uuid"]]
        for ax in AXIS_KEYS:
            if lv[ax] in by_axis[ax]:
                cell = by_axis[ax][lv[ax]]
                cell[0] += 1
                cell[1] += bool(s["submitted"])
                by_axis_end[ax][lv[ax]][s["end_type"]] += 1
    return {
        "n": block["n"],
        "end_counts": dict(block["end_counts"]),
        "end_rates": dict(block["end_rates"]),
        "submit_rate": block["submit_rate"],
        "click_rate": block["click_rate"],
        "n_exit": n_exit,
        "exit_reasons": [[label, share] for label, share in reasons],
        "top1": top1(reasons),
        "top3": top3(reasons),
        "axis_levels": {ax: {str(lv): {"n": c[0], "submitted": c[1],
                                       "ends": {k: by_axis_end[ax][lv].get(k, 0) for k in END_ORDER}}
                             for lv, c in by_axis[ax].items()} for ax in AXIS_KEYS},
        "_res": res,     # 호출한 쪽에서 더 쪼개 볼 때만 씀. 저장하지 않음
    }


def stdev(xs: list[float]) -> float:
    """표본 표준편차 (n - 1)."""
    n = len(xs)
    if n < 2:
        return 0.0
    m = sum(xs) / n
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))


def noise_ratio(delta_pp: float, noise_pp: float) -> float:
    if noise_pp > 0:
        return abs(delta_pp) / noise_pp
    return 0.0 if delta_pp == 0 else math.inf


def classify(rows: list[dict]) -> str:
    """분류 기준 (8-5). rows: 페이지별 {delta_pp, ratio, top_changed}. 결과를 본 뒤 바꾸지 않는다."""
    if any(abs(r["delta_pp"]) >= 5.0 or r["top_changed"] for r in rows):
        return "지배적"
    if any(r["ratio"] >= 2.0 for r in rows):
        return "민감"
    return "둔감"


# ---------------------------------------------------------------- 파일 쓰기 (같은 입력이면 바이트 동일)

def fnum(x, nd: int = 4) -> str:
    if x is None:
        return ""
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, float):
        if math.isinf(x):
            return "inf"
        return f"{x:.{nd}f}"
    return str(x)


def write_csv(path: Path, rows: list[dict], columns: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(columns)
        for r in rows:
            w.writerow([fnum(r.get(c)) for c in columns])


def read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, sort_keys=True, allow_nan=False)
        f.write("\n")


def public(record: dict) -> dict:
    """원자료로 저장할 기록 (엔진 결과 객체는 뺌)."""
    return {k: v for k, v in record.items() if not k.startswith("_")}
