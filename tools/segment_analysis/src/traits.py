"""성향 축 T1~T7(명세서 4절).

축마다 `t?_*` 함수가 1~5 등급을 돌려준다. 필요한 원본 값이 비어 있으면 그 행은 빈값이다.
전체 100만 건에서 계산한 값(5분위 경계, 표준화용 통계)은 cfg.thresholds에서 읽는다.
"""
from __future__ import annotations

import ast
import hashlib
import json

import numpy as np
import pandas as pd
from scipy.stats import norm

import profile_cols
from config import Config


# ---------------------------------------------------------------- 공통 도구

def to_grade_array(values: np.ndarray) -> pd.array:
    """실수 배열(빈값은 NaN)을 빈값을 허용하는 정수 배열로 바꾼다."""
    return pd.array(values, dtype="Float64").astype("Int8")


def quintile(values: np.ndarray, cuts: list[float]) -> np.ndarray:
    """경계로 잘라 1~5를 준다. 값이 경계 이하이면 아래 등급. NaN은 NaN."""
    v = np.asarray(values, dtype=float)
    out = np.searchsorted(np.asarray(cuts, dtype=float), v, side="left").astype(float) + 1
    out[np.isnan(v)] = np.nan
    return out


def age_shift_values(df: pd.DataFrame, cfg: Config, column: str) -> np.ndarray:
    """행마다 연령대 이동값."""
    return profile_cols.age_group(df, cfg).map(cfg.shift(column)).astype(float).to_numpy()


def personal_noise(uuids, column: str) -> np.ndarray:
    """개인 난수(명세서 4.1절). uuid와 컬럼명으로 정해지는 표준정규 난수.

    1. `"{uuid}|{컬럼명}"`의 SHA-256 해시
    2. 앞 8바이트를 빅엔디언 정수 n으로 읽어 u = (n + 0.5) / 2^64
    3. 표준정규분포의 역누적분포함수(u)
    """
    n = len(uuids)
    u = np.empty(n, dtype=float)
    scale = 2.0 ** 64
    for i, x in enumerate(uuids):
        if x is None or (isinstance(x, float) and np.isnan(x)) or x is pd.NA:
            u[i] = np.nan
            continue
        h = hashlib.sha256(f"{x}|{column}".encode("utf-8")).digest()
        u[i] = (int.from_bytes(h[:8], "big") + 0.5) / scale
    # n이 2^64에 아주 가까우면 부동소수점에서 u가 1.0이 될 수 있다. 무한대를 막는다.
    u = np.clip(u, np.nextafter(0.0, 1.0), np.nextafter(1.0, 0.0))
    return norm.ppf(u)


def ocean_t_score(series: pd.Series) -> np.ndarray:
    """OCEAN 컬럼(JSON 문자열)에서 t_score만 꺼낸다."""
    cache = {}
    for s in series.dropna().unique():
        cache[s] = float(json.loads(s)["t_score"])
    return series.map(cache).astype(float).to_numpy()


def ocean_standardized(series: pd.Series, cfg: Config) -> np.ndarray:
    o = cfg.rules["ocean"]
    return (ocean_t_score(series) - o["center"]) / o["scale"]


def ocean_combo(df: pd.DataFrame, cfg: Config, weights: dict[str, float]) -> np.ndarray:
    """OCEAN 점수의 가중합. 각 점수는 (t_score - 50) / 10으로 바꿔서 더한다.

    t_score가 정수라 가중합도 띄엄띄엄한 값이다. 계산 순서에 따른 부동소수점 오차로
    같은 값이 갈리지 않도록 정해진 자리에서 반올림한다.
    """
    total = np.zeros(len(df))
    for column, w in weights.items():
        total = total + float(w) * ocean_standardized(df[column], cfg)
    return np.round(total, cfg.rules["ocean"]["raw_decimals"])


def standardize(values: np.ndarray, stat: dict) -> np.ndarray:
    """(값 - 평균) / 표준편차. 평균과 표준편차는 전체 100만 건에서 구해 둔 값이다."""
    return (np.asarray(values, dtype=float) - stat["mean"]) / stat["std"]


# ---------------------------------------------------------------- T1 재료

def count_skill_items(series: pd.Series, cfg: Config) -> np.ndarray:
    """스킬 목록에서 IT 키워드가 든 항목 수. 항목 하나에 키워드가 여러 개 들어도 한 번만 센다."""
    pat = cfg.keyword_pattern
    out = np.empty(len(series), dtype=float)
    for i, s in enumerate(series.to_numpy(dtype=object)):
        if s is None or s is pd.NA or (isinstance(s, float) and np.isnan(s)):
            out[i] = np.nan
            continue
        if not pat.search(s):  # 목록 전체에 키워드가 없으면 파싱할 필요가 없다
            out[i] = 0
            continue
        items = ast.literal_eval(s)
        if not isinstance(items, list):
            raise ValueError(f"skills_and_expertise_list가 리스트 표기가 아니다: {s[:80]}")
        out[i] = sum(1 for it in items if pat.search(it))
    return out


def skill_bonus(series: pd.Series, cfg: Config) -> np.ndarray:
    n = count_skill_items(series, cfg)
    bonus = np.zeros(len(n))
    for step in sorted(cfg.rules["t1"]["skill_bonus_steps"], key=lambda x: x["min_items"]):
        bonus[n >= step["min_items"]] = step["bonus"]
    bonus[np.isnan(n)] = np.nan
    return bonus


def job_bonus(df: pd.DataFrame, cfg: Config) -> np.ndarray:
    """매핑표의 t1_bonus. 실업자는 전직 직업의 값, 비경제활동인구는 0."""
    st = cfg.rules["status"]
    status = df["economic_activity_status"]
    key = profile_cols.mapping_key(df, cfg)
    out = np.array(key.map(cfg.occupation_bonus), dtype=float)
    out[(status == st["inactive"]).to_numpy()] = cfg.rules["t1"]["inactive_job_bonus"]
    return out


def major_bonus(df: pd.DataFrame, cfg: Config) -> np.ndarray:
    field = df["bachelors_field"]
    out = np.array(field.map(cfg.rules["t1"]["major_bonus"]).astype(float).fillna(0), dtype=float)
    out[field.isna().to_numpy()] = np.nan
    return out


def t1_bonus_sum(df: pd.DataFrame, cfg: Config) -> np.ndarray:
    return job_bonus(df, cfg) + major_bonus(df, cfg) + skill_bonus(df["skills_and_expertise_list"], cfg)


def t1_signal(df: pd.DataFrame, cfg: Config) -> np.ndarray:
    """가점 합을 연령대 안 순위 기반 정규 점수로 바꾼 값. 표는 전체 100만 건에서 만든 것을 쓴다."""
    table = cfg.require_thresholds()["t1_normal_score"]
    groups = profile_cols.age_group(df, cfg).to_numpy(dtype=object)
    sums = t1_bonus_sum(df, cfg)
    out = np.full(len(df), np.nan)
    for i, (g, s) in enumerate(zip(groups, sums)):
        if g is None or np.isnan(s):
            continue
        try:
            out[i] = table[g][str(int(s))]
        except KeyError:
            raise KeyError(f"thresholds.json의 정규 점수 표에 없는 조합: 연령대 {g}, 가점 합 {int(s)}") from None
    return out


# ---------------------------------------------------------------- T2 재료

def education_score(df: pd.DataFrame, cfg: Config) -> np.ndarray:
    table = cfg.rules["t2"]["education_score"]
    edu = df["education_level"]
    bad = edu.notna() & ~edu.isin(table)
    if bad.any():
        raise ValueError(f"학력 점수 표에 없는 education_level 값: {sorted(edu[bad].unique().tolist())}")
    return edu.map(table).astype(float).to_numpy()


def t2_signal(df: pd.DataFrame, cfg: Config) -> np.ndarray:
    """학력 점수를 연령대 안에서 표준화한 값. 평균·표준편차는 전체 100만 건의 값을 쓴다."""
    stats = cfg.require_thresholds()["t2_stats"]
    groups = profile_cols.age_group(df, cfg)
    mean = groups.map({k: v["mean"] for k, v in stats.items()}).astype(float).to_numpy()
    std = groups.map({k: v["std"] for k, v in stats.items()}).astype(float).to_numpy()
    return (education_score(df, cfg) - mean) / std


# ---------------------------------------------------------------- 원점수
#
# `*_from` 함수는 배열만 받아 식을 계산한다. 전체 통계를 구하는 fit_thresholds.py와
# 행을 가공하는 쪽이 같은 함수를 써서 식이 어긋나지 않게 한다.

def _raw_with_noise(df: pd.DataFrame, cfg: Config, column: str, signal: np.ndarray) -> np.ndarray:
    """원점수 = 연령대 이동값 + rho * 관측 신호 + sqrt(1 - rho^2) * 개인 난수"""
    rho = cfg.rho(column)
    noise = personal_noise(df["uuid"].to_numpy(dtype=object), column)
    return age_shift_values(df, cfg, column) + rho * signal + np.sqrt(1 - rho ** 2) * noise


def t1_raw(df: pd.DataFrame, cfg: Config) -> np.ndarray:
    return _raw_with_noise(df, cfg, "t1_digital", t1_signal(df, cfg))


def _stat(cfg: Config, name: str) -> dict:
    return cfg.require_thresholds()["standardize"][name]


# T2: 연령대 이동값 + rho × 학력 신호 + (O, C 가중합) + noise_weight × 개인 난수

def t2_ocean_part(df: pd.DataFrame, cfg: Config) -> np.ndarray:
    return ocean_combo(df, cfg, cfg.rules["t2"]["ocean_weights"])


def t2_raw_from(shift, edu_signal, ocean_part, noise, cfg: Config) -> np.ndarray:
    return shift + cfg.rho("t2_reading") * edu_signal + ocean_part + cfg.rules["t2"]["noise_weight"] * noise


def t2_raw(df: pd.DataFrame, cfg: Config) -> np.ndarray:
    noise = personal_noise(df["uuid"].to_numpy(dtype=object), "t2_reading")
    return t2_raw_from(age_shift_values(df, cfg, "t2_reading"), t2_signal(df, cfg), t2_ocean_part(df, cfg), noise, cfg)


# T3: 표준화(O, E 가중합) + 연령대 이동값

def t3_combo(df: pd.DataFrame, cfg: Config) -> np.ndarray:
    return ocean_combo(df, cfg, cfg.rules["t3"]["ocean_weights"])


def t3_raw_from(shift, combo, stat: dict, cfg: Config) -> np.ndarray:
    return np.round(standardize(combo, stat) + shift, cfg.rules["ocean"]["raw_decimals"])


def t3_raw(df: pd.DataFrame, cfg: Config) -> np.ndarray:
    return t3_raw_from(age_shift_values(df, cfg, "t3_change"), t3_combo(df, cfg), _stat(cfg, "t3_combo"), cfg)


# T5: 표준화(C, N, E 가중합). 연령대 이동값 없음

def t5_combo(df: pd.DataFrame, cfg: Config) -> np.ndarray:
    return ocean_combo(df, cfg, cfg.rules["t5"]["ocean_weights"])


def t5_raw_from(combo, stat: dict, cfg: Config) -> np.ndarray:
    return np.round(standardize(combo, stat), cfg.rules["ocean"]["raw_decimals"])


def t5_raw(df: pd.DataFrame, cfg: Config) -> np.ndarray:
    return t5_raw_from(t5_combo(df, cfg), _stat(cfg, "t5_combo"), cfg)


# T7: 연령대 이동값 + rho × 신호 + sqrt(1 - rho^2) × 개인 난수
#     신호 = 표준화(학력 신호 + 표준화(C, A 가중합))

def t7_personality(df: pd.DataFrame, cfg: Config) -> np.ndarray:
    return ocean_combo(df, cfg, cfg.rules["t7"]["personality_weights"])


def t7_signal_sum(edu_signal, personality, stat_personality: dict, cfg: Config) -> np.ndarray:
    """마지막 표준화를 하기 전의 신호 합."""
    w = cfg.rules["t7"]["signal_weights"]
    return w["education"] * edu_signal + w["personality"] * standardize(personality, stat_personality)


def t7_raw_from(shift, signal_sum, stat_signal: dict, noise, cfg: Config) -> np.ndarray:
    rho = cfg.rho("t7_privacy")
    return shift + rho * standardize(signal_sum, stat_signal) + np.sqrt(1 - rho ** 2) * noise


def t7_signal(df: pd.DataFrame, cfg: Config) -> np.ndarray:
    s = t7_signal_sum(t2_signal(df, cfg), t7_personality(df, cfg), _stat(cfg, "t7_personality"), cfg)
    return standardize(s, _stat(cfg, "t7_signal"))


def t7_raw(df: pd.DataFrame, cfg: Config) -> np.ndarray:
    s = t7_signal_sum(t2_signal(df, cfg), t7_personality(df, cfg), _stat(cfg, "t7_personality"), cfg)
    noise = personal_noise(df["uuid"].to_numpy(dtype=object), "t7_privacy")
    return t7_raw_from(age_shift_values(df, cfg, "t7_privacy"), s, _stat(cfg, "t7_signal"), noise, cfg)


RAW_FUNCTIONS = {
    "t1_digital": t1_raw, "t2_reading": t2_raw, "t3_change": t3_raw, "t5_impulse": t5_raw, "t7_privacy": t7_raw,
}


# ---------------------------------------------------------------- 등급

def _cuts(cfg: Config, column: str) -> list[float]:
    return cfg.require_thresholds()["cuts"][column]


def t1_digital(df: pd.DataFrame, cfg: Config) -> pd.array:
    """T1 디지털 숙련도(4.2절)."""
    return to_grade_array(quintile(t1_raw(df, cfg), _cuts(cfg, "t1_digital")))


def t2_reading(df: pd.DataFrame, cfg: Config) -> pd.array:
    """T2 정보 처리 깊이(4.3절). 학력 신호, O, C, 개인 난수."""
    return to_grade_array(quintile(t2_raw(df, cfg), _cuts(cfg, "t2_reading")))


def t3_change(df: pd.DataFrame, cfg: Config) -> pd.array:
    """T3 변화 수용도(4.4절). 표준화(O + 0.6E) + 연령대 이동값."""
    return to_grade_array(quintile(t3_raw(df, cfg), _cuts(cfg, "t3_change")))


def t4_burden(df: pd.DataFrame, cfg: Config) -> pd.array:
    """T4 절차 부담 민감도(4.5절). C의 t_score를 뒤집어서 5분위(C가 가장 낮은 쪽이 5단계)."""
    q = quintile(ocean_t_score(df["conscientiousness"]), _cuts(cfg, "t4_burden"))
    return to_grade_array(cfg.grades + 1 - q)


def t5_impulse(df: pd.DataFrame, cfg: Config) -> pd.array:
    """T5 충동성(4.6절). 표준화(-C + N + E)의 5분위."""
    return to_grade_array(quintile(t5_raw(df, cfg), _cuts(cfg, "t5_impulse")))


def t6_benefit(df: pd.DataFrame, cfg: Config) -> pd.array:
    """T6 혜택 민감도 v1(4.7절).

    취업자: 취업자 안 income_bracket 5분위(소득이 낮을수록 높은 등급).
    비취업자: 기본값에 housing_tenure로 조정.
    """
    st = cfg.rules["status"]
    r6 = cfg.rules["t6"]
    income_grade = cfg.require_thresholds()["t6_income_grade"]
    status = df["economic_activity_status"]
    emp = (status == st["employed"]).to_numpy()
    non = status.isin([st["unemployed"], st["inactive"]]).to_numpy()
    out = np.full(len(df), np.nan)

    income = df["income_bracket"]
    bad = emp & income.notna().to_numpy() & ~income.isin(income_grade).to_numpy()
    if bad.any():
        raise ValueError(f"취업자의 income_bracket 값이 소득 등급 표에 없다: {sorted(income[bad].unique().tolist())}")
    out[emp] = income[emp].map(income_grade).astype(float).to_numpy()

    tenure = df["housing_tenure"]
    adjust = r6["housing_tenure_adjust"]
    bad = non & tenure.notna().to_numpy() & ~tenure.isin(adjust).to_numpy()
    if bad.any():
        raise ValueError(f"비취업자의 housing_tenure 값이 조정 표에 없다: {sorted(tenure[bad].unique().tolist())}")
    out[non] = r6["non_employed_base"] + tenure[non].map(adjust).astype(float).to_numpy()

    return to_grade_array(np.clip(out, 1, cfg.grades))


def t7_privacy(df: pd.DataFrame, cfg: Config) -> pd.array:
    """T7 개인정보 우려 성향(4.8절)."""
    return to_grade_array(quintile(t7_raw(df, cfg), _cuts(cfg, "t7_privacy")))


TRAIT_FUNCTIONS = {
    "t1_digital": t1_digital,
    "t2_reading": t2_reading,
    "t3_change": t3_change,
    "t4_burden": t4_burden,
    "t5_impulse": t5_impulse,
    "t6_benefit": t6_benefit,
    "t7_privacy": t7_privacy,
}
