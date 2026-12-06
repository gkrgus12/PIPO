"""전체 100만 건에서 한 번 계산해 두는 값을 만들어 mappings/thresholds.json에 저장한다.

- 학력 신호 표준화용 연령대별 평균·표준편차 (T2, T7이 쓴다)
- T1 가점 합 → 연령대 안 순위 기반 정규 점수 표
- T3, T5, T7 합성 점수 표준화용 전체 평균·표준편차
- T6 취업자 소득 구간 → 등급 표
- 5분위 경계 (T1, T2, T3, T5, T7은 원점수, T4는 t_score)

주제 관심도는 고정 기준이라 여기서 계산하는 값이 없다.

mappings/의 다른 파일(이동값, rho, 매핑표, 키워드, 규칙)을 바꾸면 다시 실행해야 한다.

사용:
    python src/fit_thresholds.py --input data/nemotron-personas-dataset-ko_kr_v0.0.1/ko_KR.parquet
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

import profile_cols
import traits
from config import MAPPINGS, Config, load_config
from pipeline import iter_source

# 서로 다른 값이 이 개수 이하이면 가능한 경계 조합을 모두 따져 가장 고른 것을 고른다.
EXACT_SEARCH_LIMIT = 5000


def best_cuts(values: np.ndarray, grades: int) -> list[float]:
    """등급별 비율이 균등(1/grades)에 가장 가까워지는 경계를 고른다.

    경계는 실제 데이터 값이고, 값이 경계 이하이면 아래 등급이다.
    값의 종류가 적으면(동점이 많으면) 모든 조합 중 |비율 - 균등|의 합이 가장 작은 것을,
    값이 사실상 연속이면 n/grades번째마다의 값을 쓴다.
    """
    v = np.sort(np.asarray(values, dtype=float))
    v = v[~np.isnan(v)]
    n = len(v)
    uniq, counts = np.unique(v, return_counts=True)
    if len(uniq) < grades:
        raise ValueError(f"값의 종류({len(uniq)})가 등급 수({grades})보다 적다")
    if len(uniq) > EXACT_SEARCH_LIMIT:
        return [float(v[int(np.ceil(n * k / grades)) - 1]) for k in range(1, grades)]

    target = 1.0 / grades
    cum = np.concatenate([[0.0], np.cumsum(counts) / n])  # cum[j] = 앞의 j개 값이 차지하는 비율
    m = len(uniq)
    cost = np.full((grades + 1, m + 1), np.inf)
    back = np.zeros((grades + 1, m + 1), dtype=int)
    cost[0, 0] = 0.0
    for k in range(1, grades + 1):
        for j in range(k, m + 1):
            cand = cost[k - 1, k - 1:j] + np.abs(cum[j] - cum[k - 1:j] - target)
            i = int(np.argmin(cand))
            cost[k, j] = cand[i]
            back[k, j] = i + k - 1
    starts = []
    j = m
    for k in range(grades, 0, -1):
        j = back[k, j]
        starts.append(j)
    starts = starts[::-1][1:]  # 2등급부터 각 등급이 시작하는 값의 위치
    return [float(uniq[s - 1]) for s in starts]


def normal_score_table(sums: np.ndarray) -> dict[str, float]:
    """가점 합 → 순위 기반 정규 점수. 동점은 평균 순위, 백분위 = (순위 - 0.5) / 인원수.

    동점이 많으면 정규 점수의 평균이 0에서 조금 벗어난다. 그만큼 연령대 원점수 평균이
    이동값에서 벗어나므로, 평균을 빼서 0으로 맞춘다. 표준편차는 건드리지 않는다.
    """
    uniq, counts = np.unique(sums, return_counts=True)
    n = counts.sum()
    below = np.concatenate([[0], np.cumsum(counts)[:-1]])
    avg_rank = below + (counts + 1) / 2
    score = norm.ppf((avg_rank - 0.5) / n)
    score = score - float(np.sum(score * counts) / n)
    return {str(int(u)): float(s) for u, s in zip(uniq, score)}


def income_grades(income: pd.Series, cfg: Config) -> dict[str, int]:
    """취업자의 소득 구간을 등급으로. 소득이 낮을수록 높은 등급."""
    order = cfg.rules["t6"]["income_order_low_to_high"]
    unknown = sorted(set(income.dropna().unique()) - set(order))
    if unknown:
        raise ValueError(f"취업자의 income_bracket에 순서 표에 없는 값이 있다: {unknown}")
    rank = income.map({k: i for i, k in enumerate(order)}).to_numpy(dtype=float)
    cuts = best_cuts(rank, cfg.grades)
    q = traits.quintile(np.arange(len(order), dtype=float), cuts)
    return {k: int(cfg.grades + 1 - g) for k, g in zip(order, q)}


def collect(source: str | Path, cfg: Config) -> pd.DataFrame:
    """전체를 조각 단위로 읽으며 통계에 필요한 숫자만 모은다."""
    parts = []
    st = cfg.rules["status"]
    for rows, df in iter_source(source):
        parts.append(pd.DataFrame({
            "age_group": profile_cols.age_group(df, cfg).to_numpy(),
            "uuid": df["uuid"].to_numpy(dtype=object),
            "employed": (df["economic_activity_status"] == st["employed"]).to_numpy(),
            "income_bracket": df["income_bracket"].to_numpy(dtype=object),
            "bonus_sum": traits.t1_bonus_sum(df, cfg),
            "education_score": traits.education_score(df, cfg),
            "c_t": traits.ocean_t_score(df["conscientiousness"]),
            "t2_ocean": traits.t2_ocean_part(df, cfg),
            "t3_combo": traits.t3_combo(df, cfg),
            "t5_combo": traits.t5_combo(df, cfg),
            "t7_personality": traits.t7_personality(df, cfg),
        }))
        print(f"  {rows[-1] + 1:>9,}번 행까지 읽음", flush=True)
    return pd.concat(parts, ignore_index=True)


def fit(source: str | Path, cfg: Config) -> dict:
    d = collect(source, cfg)
    if d[["bonus_sum", "education_score", "c_t", "t2_ocean", "t3_combo", "t5_combo", "t7_personality"]].isna().any().any():
        raise ValueError("경계 계산에 쓰는 값에 빈값이 있다. 원인을 먼저 확인한다.")
    labels = cfg.age_labels
    grades = cfg.grades

    t2_stats, t1_table = {}, {}
    t1_signal = np.zeros(len(d))
    t2_signal = np.zeros(len(d))
    for g in labels:
        m = (d["age_group"] == g).to_numpy()
        if not m.any():
            raise ValueError(f"연령대 {g}에 해당하는 행이 없다")
        edu = d.loc[m, "education_score"].to_numpy()
        mean, std = float(edu.mean()), float(edu.std())  # 모표준편차
        t2_stats[g] = {"mean": mean, "std": std, "n": int(m.sum())}
        t2_signal[m] = (edu - mean) / std
        table = normal_score_table(d.loc[m, "bonus_sum"].to_numpy())
        t1_table[g] = table
        t1_signal[m] = d.loc[m, "bonus_sum"].map(lambda s: table[str(int(s))]).to_numpy()

    def stat(values: np.ndarray) -> dict:
        return {"mean": float(np.mean(values)), "std": float(np.std(values))}  # 모표준편차

    def shift(column: str) -> np.ndarray:
        return d["age_group"].map(cfg.shift(column)).to_numpy(dtype=float)

    def noise(column: str) -> np.ndarray:
        return traits.personal_noise(d["uuid"].to_numpy(dtype=object), column)

    rho1 = cfg.rho("t1_digital")
    t1_raw = shift("t1_digital") + rho1 * t1_signal + np.sqrt(1 - rho1 ** 2) * noise("t1_digital")
    t2_raw = traits.t2_raw_from(shift("t2_reading"), t2_signal, d["t2_ocean"].to_numpy(), noise("t2_reading"), cfg)

    standardize = {
        "t3_combo": stat(d["t3_combo"].to_numpy()),
        "t5_combo": stat(d["t5_combo"].to_numpy()),
        "t7_personality": stat(d["t7_personality"].to_numpy()),
    }
    t3_raw = traits.t3_raw_from(shift("t3_change"), d["t3_combo"].to_numpy(), standardize["t3_combo"], cfg)
    t5_raw = traits.t5_raw_from(d["t5_combo"].to_numpy(), standardize["t5_combo"], cfg)
    t7_sum = traits.t7_signal_sum(t2_signal, d["t7_personality"].to_numpy(), standardize["t7_personality"], cfg)
    standardize["t7_signal"] = stat(t7_sum)
    t7_raw = traits.t7_raw_from(shift("t7_privacy"), t7_sum, standardize["t7_signal"], noise("t7_privacy"), cfg)

    cuts = {
        "t1_digital": best_cuts(t1_raw, grades),
        "t2_reading": best_cuts(t2_raw, grades),
        "t3_change": best_cuts(t3_raw, grades),
        "t4_burden": best_cuts(d["c_t"].to_numpy(), grades),
        "t5_impulse": best_cuts(t5_raw, grades),
        "t7_privacy": best_cuts(t7_raw, grades),
    }
    return {
        "_설명": "전체 데이터에서 계산한 값. 직접 고치지 않는다. src/fit_thresholds.py로 다시 만든다.",
        "computed_on": date.today().isoformat(),
        "n_rows": int(len(d)),
        "inputs_hash": cfg.inputs_hash,
        "cuts_설명": "값이 경계 이하이면 아래 등급. t4_burden은 성실성 t_score의 경계이고 등급을 뒤집어 쓴다.",
        "cuts": cuts,
        "t2_stats": t2_stats,
        "standardize_설명": "합성 점수의 전체 평균과 표준편차(모표준편차). t3_combo = O + 0.6E, t5_combo = -C + N + E, t7_personality = 2C + A, t7_signal = 학력 신호 + 표준화(t7_personality). 각 점수는 (t_score - 50) / 10.",
        "standardize": standardize,
        "t1_normal_score": t1_table,
        "t6_income_grade": income_grades(d.loc[d["employed"], "income_bracket"], cfg),
    }


def main():
    ap = argparse.ArgumentParser(description="전체 데이터에서 5분위 경계와 표준화용 통계를 계산해 저장한다.")
    ap.add_argument("--input", required=True, help="원본 parquet 파일 또는 폴더")
    ap.add_argument("--output", default=str(MAPPINGS / "thresholds.json"))
    args = ap.parse_args()
    cfg = load_config(with_thresholds=False)
    th = fit(args.input, cfg)
    with open(args.output, "w", encoding="utf-8", newline="\n") as f:
        json.dump(th, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"저장: {args.output} ({th['n_rows']:,}행 기준)")
    for k, v in th["cuts"].items():
        print(f"  {k}: {v}")
    for k, v in th["standardize"].items():
        print(f"  표준화 {k}: 평균 {v['mean']:.6f}, 표준편차 {v['std']:.6f}")
    print(f"  t6_income_grade: {th['t6_income_grade']}")


if __name__ == "__main__":
    main()
