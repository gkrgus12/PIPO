"""주제 관심도 INT(명세서 4.9절).

주제마다 따로 계산한다. 상대 순위(5분위)가 아니라 고정 기준이다.
    원점수 = 중심값 + 난수 크기 * 개인 난수
    등급 = 원점수를 반올림해 1~5로 자른 값(경계 1.5, 2.5, 3.5, 4.5)

- 중심값: 그 주제의 키워드가 든 취미 항목 수(0, 1, 2 이상)에 따라 정해진다.
  "취미에 있으면 관심 있음, 없으면 모름"으로 다룬다.
- 개인 난수: T1, T2와 같은 방식. uuid와 열 이름(int_<주제>)으로 정해진다.
- 중심값, 난수 크기, 경계는 mappings/rules.json에 있다. 전체 통계(thresholds.json)는 쓰지 않는다.
- 연령 이동값은 넣지 않는다. 성별은 재료로 쓰지 않는다.
"""
from __future__ import annotations

import ast

import numpy as np
import pandas as pd

import traits
from config import Config


def item_topics(item: str, cfg: Config) -> tuple[int, ...]:
    """취미 항목 하나가 해당하는 주제의 위치(주제 목록에서의 순서)."""
    cache = cfg.item_topic_cache
    hit = cache.get(item)
    if hit is None:
        hit = tuple(i for i, t in enumerate(cfg.interest_topics) if t.matches(item))
        cache[item] = hit
    return hit


def count_items(series: pd.Series, cfg: Config) -> np.ndarray:
    """사람 × 주제 표. 그 주제의 키워드가 든 취미 항목 수(상한까지). 취미 목록이 비면 NaN."""
    cap = cfg.rules["interest"]["max_count"]
    out = np.zeros((len(series), len(cfg.interest_topics)), dtype=float)
    for r, s in enumerate(series.to_numpy(dtype=object)):
        if s is None or s is pd.NA or (isinstance(s, float) and np.isnan(s)):
            out[r, :] = np.nan
            continue
        items = ast.literal_eval(s)
        if not isinstance(items, list):
            raise ValueError(f"hobbies_and_interests_list가 리스트 표기가 아니다: {s[:80]}")
        for it in items:
            for i in item_topics(it.strip(), cfg):
                out[r, i] += 1
    return np.minimum(out, cap)


def center(counts: np.ndarray, cfg: Config) -> np.ndarray:
    """항목 수 → 중심값."""
    table = cfg.rules["interest"]["center"]
    out = np.full(len(counts), np.nan)
    for value, c in table.items():
        out[counts == float(value)] = c
    return out


def raw_scores(df: pd.DataFrame, cfg: Config) -> dict[str, np.ndarray]:
    """주제별 원점수. 열 이름 -> 배열."""
    scale = cfg.rules["interest"]["noise_scale"]
    counts = count_items(df["hobbies_and_interests_list"], cfg)
    uuids = df["uuid"].to_numpy(dtype=object)
    return {
        col: center(counts[:, i], cfg) + scale * traits.personal_noise(uuids, col)
        for i, col in enumerate(cfg.interest_columns)
    }


def grades(df: pd.DataFrame, cfg: Config) -> dict[str, pd.array]:
    """주제별 1~5 등급. 열 이름 -> 배열."""
    cuts = cfg.rules["interest"]["cuts"]
    raw = raw_scores(df, cfg)
    return {col: traits.to_grade_array(traits.quintile(raw[col], cuts)) for col in cfg.interest_columns}
