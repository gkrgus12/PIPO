"""신상 정보 컬럼(명세서 2절 1~11번, 3절)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from config import Config


class UnknownOccupationError(ValueError):
    """매핑표에 없는 직업 값이 나왔을 때. 조용히 넘어가지 않고 멈춘다(명세서 3.2절)."""


def _strip(s: pd.Series) -> pd.Series:
    """원본 문자열은 앞뒤 공백만 뗀다. 빈값은 그대로 둔다."""
    return s.astype("string").str.strip().astype(object).where(s.notna(), None)


def uuid(df: pd.DataFrame, cfg: Config) -> pd.Series:
    return _strip(df["uuid"])


def age(df: pd.DataFrame, cfg: Config) -> pd.Series:
    return df["age"]


def age_group(df: pd.DataFrame, cfg: Config) -> pd.Series:
    """명세서 3.1절. 범위 밖 나이는 오류."""
    a = df["age"]
    out = pd.Series([None] * len(df), index=df.index, dtype=object)
    for g in cfg.rules["age_groups"]:
        m = a >= g["min"]
        if g["max"] is not None:
            m &= a <= g["max"]
        out[m] = g["label"]
    bad = a.notna() & out.isna()
    if bad.any():
        raise ValueError(f"연령대 범위 밖의 나이가 있다: {sorted(a[bad].unique().tolist())[:10]}")
    return out


def sex(df: pd.DataFrame, cfg: Config) -> pd.Series:
    return _strip(df["sex"])


def occupation(df: pd.DataFrame, cfg: Config) -> pd.Series:
    return _strip(df["occupation"])


def former_occupation(df: pd.DataFrame, cfg: Config) -> pd.Series:
    """실업자의 `전직 ○○, 현재 구직중`에서 ○○을 꺼낸다. 실업자가 아니면 빈값."""
    st = cfg.rules["status"]
    occ = _strip(df["occupation"])
    is_unemp = (df["economic_activity_status"] == st["unemployed"]).to_numpy()
    out = pd.Series([None] * len(df), index=df.index, dtype=object)
    if is_unemp.any():
        ext = occ[is_unemp].astype("string").str.extract(cfg.former_pattern, expand=False)
        bad = ext.isna() & occ[is_unemp].notna()
        if bad.any():
            raise UnknownOccupationError(
                "실업자의 occupation이 `전직 ○○, 현재 구직중` 형식이 아니다: "
                + ", ".join(sorted(set(occ[is_unemp][bad].tolist()))[:10])
            )
        out[is_unemp] = ext.astype(object).where(ext.notna(), None)
    return out


def mapping_key(df: pd.DataFrame, cfg: Config) -> pd.Series:
    """매핑표에서 찾을 직업명. 취업자는 occupation, 실업자는 전직 직업, 비경제활동인구는 빈값."""
    st = cfg.rules["status"]
    status = df["economic_activity_status"]
    known = set(st.values())
    bad = status.notna() & ~status.isin(known)
    if bad.any():
        raise ValueError(f"알 수 없는 economic_activity_status 값: {sorted(status[bad].unique().tolist())}")
    occ = _strip(df["occupation"])
    key = pd.Series([None] * len(df), index=df.index, dtype=object)
    emp = (status == st["employed"]).to_numpy()
    key[emp] = occ[emp]
    unemp = (status == st["unemployed"]).to_numpy()
    key[unemp] = former_occupation(df, cfg)[unemp]
    missing = sorted(set(key.dropna().unique()) - set(cfg.occupation_group))
    if missing:
        raise UnknownOccupationError(
            f"매핑표(mappings/occupation_group.csv)에 없는 직업 값 {len(missing)}개: " + ", ".join(missing[:20])
        )
    return key


def occupation_group(df: pd.DataFrame, cfg: Config) -> pd.Series:
    """명세서 3.2절. 경제활동 상태를 먼저 보고, 취업자만 매핑표로 보낸다."""
    st = cfg.rules["status"]
    status = df["economic_activity_status"]
    key = mapping_key(df, cfg)  # 실업자의 전직 직업도 매핑표에 있는지 여기서 확인된다
    out = pd.Series([None] * len(df), index=df.index, dtype=object)
    emp = (status == st["employed"]).to_numpy()
    out[emp] = key[emp].map(cfg.occupation_group)
    for status_value, group in cfg.rules["occupation_group_non_employed"].items():
        out[(status == status_value).to_numpy()] = group
    return out


def region(df: pd.DataFrame, cfg: Config) -> pd.Series:
    return _strip(df["region"])


def income_bracket(df: pd.DataFrame, cfg: Config) -> pd.Series:
    return _strip(df["income_bracket"])


def family_type(df: pd.DataFrame, cfg: Config) -> pd.Series:
    return _strip(df["family_type"])


def marital_status(df: pd.DataFrame, cfg: Config) -> pd.Series:
    return _strip(df["marital_status"])


def economic_status(df: pd.DataFrame, cfg: Config) -> pd.Series:
    return _strip(df["economic_activity_status"])


PROFILE_FUNCTIONS = {
    "uuid": uuid,
    "age": age,
    "age_group": age_group,
    "sex": sex,
    "occupation": occupation,
    "occupation_group": occupation_group,
    "region": region,
    "income_bracket": income_bracket,
    "family_type": family_type,
    "marital_status": marital_status,
    "economic_status": economic_status,
}
