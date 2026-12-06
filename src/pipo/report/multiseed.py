"""여러 seed로 돌린 실행 모으기 (순수 함수). 화면은 여기서 나온 숫자를 그대로 보여 준다.

- 입력: 실행마다 저장된 요약(get_run의 summary.all 블록 = 엔진 장부 summarize 결과)과 요소 사실
- 출력: dict 목록. pandas·Streamlit·DB를 import하지 않는다
- 확률·등급은 새로 계산하지 않는다. 엔진이 seed마다 낸 숫자를 평균·최솟값·최댓값으로 묶기만 한다
- 범위는 "seed에 따른 흔들림"이다. 실제 전환율의 신뢰구간이 아니다

seed 고르기
- 자동: 실행 버튼을 누를 때마다 [0, 2**31) 에서 서로 다른 k개를 새로 뽑는다 (secrets.randbelow)
- 직접 입력: 입력값부터 연속 k개 (start, start+1, ..., start+k-1)
- 원본 vs 변형 비교는 seed마다 두 페이지가 같은 seed를 쓴다 (pipeline.run_simulation 한 번이 둘 다 돌림)
"""

from __future__ import annotations

import secrets
from typing import Any, Callable, Mapping, Sequence

from pipo.report.tables import EXIT_TYPES, element_diff, element_rows, position_label

SEED_MAX = 2**31 - 1          # 화면 입력 상한 (포함)
REPEAT_CHOICES = (1, 3, 5, 10)


# ---------------------------------------------------------------- seed 목록

def draw_seeds(k: int, randbelow: Callable[[int], int] = secrets.randbelow) -> list[int]:
    """자동 seed k개 (서로 다름). randbelow는 테스트에서 바꿔 끼울 수 있게 인자로 둔다."""
    if k < 1:
        raise ValueError(f"반복 횟수는 1 이상: {k}")
    out: list[int] = []
    seen: set[int] = set()
    while len(out) < k:
        s = int(randbelow(SEED_MAX + 1))
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out


def consecutive_seeds(start: int, k: int) -> list[int]:
    """직접 입력 seed: start부터 연속 k개. 상한을 넘으면 거부 (몰래 되돌리지 않음)."""
    if k < 1:
        raise ValueError(f"반복 횟수는 1 이상: {k}")
    if start < 0 or start + k - 1 > SEED_MAX:
        raise ValueError(f"seed {start}부터 {k}개는 0~{SEED_MAX} 범위를 벗어남")
    return list(range(start, start + k))


def pick_seeds(mode: str, k: int, start: int | None = None,
               randbelow: Callable[[int], int] = secrets.randbelow) -> list[int]:
    """mode: 'auto' | 'manual'."""
    if mode == "auto":
        return draw_seeds(k, randbelow)
    if mode == "manual":
        if start is None:
            raise ValueError("직접 입력 seed가 없음")
        return consecutive_seeds(int(start), k)
    raise ValueError(f"모르는 seed 방식: {mode}")


# ---------------------------------------------------------------- 범위

def value_range(values: Sequence[float | None]) -> dict[str, Any]:
    """숫자 목록 -> 평균·최솟값·최댓값·개수. None(계산 안 됨)은 빼고 센다."""
    xs = [float(v) for v in values if v is not None]
    if not xs:
        return {"mean": None, "min": None, "max": None, "n": 0, "spread": None}
    lo, hi = min(xs), max(xs)
    return {"mean": sum(xs) / len(xs), "min": lo, "max": hi, "n": len(xs), "spread": hi - lo}


def crosses_zero(r: Mapping[str, Any]) -> bool:
    """범위가 0을 걸침 = 어떤 seed에서는 +, 어떤 seed에서는 − (차이가 seed에 따라 뒤집힘)."""
    return r.get("min") is not None and r["min"] < 0 < r["max"]


def has_funnel(facts: Mapping[str, Any]) -> bool:
    return any(e.get("phase") == "funnel" for e in facts.get("elements") or [])


def primary_label(facts: Mapping[str, Any]) -> str:
    """기본 지표 이름. funnel이 없으면 submit_rate가 참여 CTA 클릭 전환이라 이름만 바꾼다."""
    return "제출 전환" if has_funnel(facts) else "클릭 전환 (funnel 없음)"


# ---------------------------------------------------------------- 단일 페이지 여러 seed

def _block(summary: Mapping[str, Any]) -> Mapping[str, Any]:
    """저장된 summary(all/in_target/out_target) 또는 all 블록 하나를 받아 all 블록으로."""
    return summary.get("all", summary) if "n" not in summary else summary


def seed_table(runs: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """runs: [{'seed', 'run_id', 'summary'}] -> seed별 한 줄 (기본 지표·보조 지표·봇 수)."""
    rows = []
    for r in runs:
        b = _block(r["summary"])
        n = b.get("n") or 0
        sr = b.get("submit_rate")
        cr = b.get("participation_click_rate", b.get("click_rate"))
        rows.append({"seed": r["seed"], "run_id": r.get("run_id"), "n": n,
                     "submit_rate": sr, "submit_count": round(sr * n) if sr is not None else 0,
                     "click_rate": cr})
    return rows


def aggregate(runs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """여러 seed 실행 -> 기본 지표·보조 지표 범위, 봇 수 범위, seed별 표."""
    rows = seed_table(runs)
    return {
        "n_seeds": len(rows),
        "seeds": [r["seed"] for r in rows],
        "submit": value_range([r["submit_rate"] for r in rows]),
        "click": value_range([r["click_rate"] for r in rows]),
        "n_bots": value_range([r["n"] for r in rows]),
        "min_n": min((r["n"] for r in rows), default=0),
        "per_seed": rows,
    }


def mean_element_rows(facts: Mapping[str, Any], summaries: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """요소 목록(위→아래)에 seed별 그 자리에서 끝난 봇 수를 평균·범위로. 요소 사실은 seed마다 같다."""
    per_seed = [element_rows(facts, _block(s)) for s in summaries]
    if not per_seed:
        return []
    out = []
    for i, ref in enumerate(per_seed[0]):
        col = [rows[i] for rows in per_seed]
        row = {k: ref[k] for k in ("order_idx", "element_id", "phase", "step_no", "kind", "sticky",
                                   "destination", "y_px", "height_px", "screen")}
        row["position"] = position_label(ref)
        for k in (*EXIT_TYPES, "ended_here"):
            row[k] = value_range([c[k] for c in col])
        row["per_seed_ended"] = [c["ended_here"] for c in col]
        axes: dict[str, int] = {}
        for c in col:
            for ax, v in c["exit_axes"].items():
                axes[ax] = axes.get(ax, 0) + int(v)
        row["exit_axes_mean"] = {ax: v / len(col) for ax, v in axes.items()}
        row["exit_axes_text"] = " · ".join(
            f"{ax} {v:.1f}" for ax, v in sorted(row["exit_axes_mean"].items(), key=lambda kv: (-kv[1], kv[0])))
        out.append(row)
    return out


# ---------------------------------------------------------------- 원본 vs 변형 여러 seed

def compare_seeds(pairs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """pairs: [{'seed', 'base_summary', 'variant_summary'}] (seed마다 원본·변형이 같은 seed).

    seed마다 Δ = 변형 − 원본 (기본 지표), 그다음 Δ의 평균·범위. 범위가 0을 걸치면 flips=True.
    """
    rows = []
    for p in pairs:
        b, v = _block(p["base_summary"]), _block(p["variant_summary"])
        sb, sv = b.get("submit_rate"), v.get("submit_rate")
        rows.append({"seed": p["seed"], "n": b.get("n") or 0, "base": sb, "variant": sv,
                     "delta": (sv - sb) if sb is not None and sv is not None else None})
    d = value_range([r["delta"] for r in rows])
    return {
        "n_seeds": len(rows),
        "base": value_range([r["base"] for r in rows]),
        "variant": value_range([r["variant"] for r in rows]),
        "delta": d,
        "flips": crosses_zero(d),
        "all_zero": d["n"] > 0 and d["min"] == 0 and d["max"] == 0,
        "per_seed": rows,
    }


def element_delta_seeds(base_facts: Mapping[str, Any], var_facts: Mapping[str, Any],
                        pairs: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """요소별 그 자리에서 끝난 봇 수 Δ(변형 − 원본)를 seed마다 내고 평균·범위로. 원본 순서, 변형에만 있는 요소는 뒤."""
    per_seed = [element_diff(base_facts, _block(p["base_summary"]), var_facts, _block(p["variant_summary"]))
                for p in pairs]
    if not per_seed:
        return []
    out = []
    for i, ref in enumerate(per_seed[0]):
        col = [rows[i] for rows in per_seed]
        d = value_range([c["delta"] for c in col])
        out.append({
            "element_id": ref["element_id"], "phase": ref["phase"], "kind": ref["kind"],
            "position_base": ref["position_base"], "position_variant": ref["position_variant"],
            "only_in": ref["only_in"],
            "ended_base": value_range([c["ended_base"] for c in col]),
            "ended_variant": value_range([c["ended_variant"] for c in col]),
            "delta": d, "flips": crosses_zero(d),
            "per_seed_delta": [c["delta"] for c in col],
        })
    return out
