"""봇 추출 R1 (미팅3_반영 2-1, 설계_빈칸과_엔진계산.md 6-4).

- 타깃 연령 [lo, hi] 안: 가중치 1. 밖: exp(-d^2 / 2σ^2), d = 가까운 경계까지 나이 차
- 후보는 [lo - kσ, hi + kσ] (k = candidate_range_sigma)
- 가중 비복원 추출: 키 k = u^(1/w) 큰 순 (u = rng.sample_u(seed, uuid)).
  비교는 log k = log(u) / w 로 함 (같은 순서, 언더플로 없음). 키가 같으면 persona_uuid 순
- 범위 밖 비중 상한: 키 순서대로 담되, 범위 밖 봇이 floor(cap × N)을 넘으면 건너뜀
  -> N을 늘려도 앞 N명이 그대로 포함되는 중첩 표본
- 성별·시도 층화는 v0에서 하지 않음

2026-11-30 속도 개선 (사용자 승인, 같은 seed라도 이전과 뽑히는 봇이 다름):
- 주사위를 default_rng 후보마다 생성 -> sha256 기반 sample_u_array로 한꺼번에 (rng.py 설명)
- 후보 거르기·가중치·키·정렬·상한 적용을 numpy 배열로 처리. 100만 행 집단, 연령만 조건
  (후보 68만 명) 1000명 추출 약 12초 -> 검증/적재시험_100만행_2026-11-30/README.md
- 가중치는 나이(정수)별로 math.exp를 한 번씩 구해 나눠 씀 -> age_weight()와 비트 단위로 같음
- log도 math.log (이전과 같은 함수). 결과는 순수 Python 참조 구현(tests/test_sample_r1.py)과
  선택 순서까지 같아야 함
"""

from __future__ import annotations

import math
from typing import Callable

import numpy as np

from pipo.rng import DECISION_CODE, sample_u_array


def age_weight(age: int, lo: int, hi: int, sigma: float) -> tuple[float, bool]:
    if lo <= age <= hi:
        return 1.0, True
    d = (lo - age) if age < lo else (age - hi)
    return math.exp(-(d * d) / (2.0 * sigma * sigma)), False


def parse_age_range(text: str) -> tuple[int, int]:
    a, b = text.split("-")
    lo, hi = int(a), int(b)
    if lo > hi:
        raise ValueError(f"연령 범위가 거꾸로: {text}")
    return lo, hi


def _log_key(u: float, w: float) -> float:
    return math.log(u) / w if u > 0 else -math.inf


def sample_bots(personas: list[dict], age_range: tuple[int, int], n: int, seed: int, sampling: dict,
                dice: Callable[[int, str, str, int], float] | None = None) -> tuple[list[dict], dict]:
    """dice: 테스트용. 주면 후보마다 dice(seed, uuid, "sample", SAMPLE)로 u를 받음 (없으면 sample_u_array)."""
    lo, hi = age_range
    sigma = float(sampling["age_sigma"])
    cap = float(sampling["spill_cap"])
    k = float(sampling["candidate_range_sigma"])

    ages = np.fromiter((p["age"] for p in personas), dtype=np.float64, count=len(personas))
    idx = np.flatnonzero((ages >= lo - k * sigma) & (ages <= hi + k * sigma))
    cages = ages[idx]
    uids = [personas[i]["persona_uuid"] for i in idx.tolist()]

    inside = (cages >= lo) & (cages <= hi)
    w = np.ones(len(idx), dtype=np.float64)
    out_ages = np.unique(cages[~inside])
    if out_ages.size:
        table = {a: age_weight(a, lo, hi, sigma)[0] for a in out_ages.tolist()}
        w[~inside] = np.fromiter((table[a] for a in cages[~inside].tolist()), dtype=np.float64,
                                 count=int((~inside).sum()))

    if dice is None:
        u = sample_u_array(seed, uids)
    else:
        code = DECISION_CODE["SAMPLE"]
        u = np.fromiter((dice(seed, uid, "sample", code) for uid in uids), dtype=np.float64, count=len(uids))
    logk = np.fromiter((_log_key(a, b) for a, b in zip(u.tolist(), w.tolist())), dtype=np.float64,
                       count=len(uids))

    # 정렬: log k 큰 순, 같으면 persona_uuid 순 (uuid 순으로 먼저 놓고 안정 정렬)
    by_uid = np.array(sorted(range(len(uids)), key=uids.__getitem__), dtype=np.int64)
    order = by_uid[np.argsort(-logk[by_uid], kind="stable")]

    max_out = math.floor(cap * n)
    is_out = ~inside[order]
    keep = ~is_out | (np.cumsum(is_out) <= max_out)
    ranks = np.flatnonzero(keep)[:max(n, 0)]

    chosen = []
    for rank in ranks.tolist():
        j = int(order[rank])
        bot = dict(personas[int(idx[j])])
        bot.update(in_target=bool(inside[j]), sample_weight=float(w[j]), sample_u=float(u[j]),
                   sample_logkey=float(logk[j]), sample_rank=int(rank))
        chosen.append(bot)
    n_out = sum(1 for b in chosen if not b["in_target"])
    info = {
        "age_range": [lo, hi],
        "n_requested": n,
        "n_selected": len(chosen),
        "n_candidates": len(uids),
        "n_candidates_in_target": int(inside.sum()),
        "n_out_target": n_out,
        "max_out_target": max_out,
        "short": len(chosen) < n,
    }
    return chosen, info
