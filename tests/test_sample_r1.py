"""R1 봇 추출 (2026-11-30 sha256 주사위 + numpy 추출).

- sample_u: 공식대로인지 (hashlib로 직접 다시 계산), 범위 (0,1), 배열판과 비트 단위로 같음
- sample_bots: 순수 Python 참조 구현과 선택 순서·값까지 같음
- 성질: 같은 seed 같은 결과, 범위 밖 ≤ spill_cap, 봇 추가 시 기존 봇 u 불변, 가중치 방향
- 숫자 고정: 2026-11-30 새 방식의 기댓값
"""

from __future__ import annotations

import hashlib
import math

import numpy as np
import pytest

from pipo.rng import DECISION_CODE, FixedDice, dice, sample_u, sample_u_array
from pipo.sample import age_weight, sample_bots

CFG = {"age_sigma": 5, "spill_cap": 0.2, "candidate_range_sigma": 3}


def _pool(n: int, start: int = 0) -> list[dict]:
    return [{"persona_uuid": f"p{i:04d}", "age": 20 + (i * 7) % 31, "row_idx": i} for i in range(start, start + n)]


def _reference(personas, age_range, n, seed, sampling, u_of=None):
    """옛 sample_bots의 반복문 그대로 + 새 주사위. numpy 판과 비교용."""
    u_of = u_of or (lambda uid: sample_u(seed, uid))
    lo, hi = age_range
    sigma, cap, k = float(sampling["age_sigma"]), float(sampling["spill_cap"]), float(sampling["candidate_range_sigma"])
    cand = []
    for p in personas:
        if not (lo - k * sigma <= p["age"] <= hi + k * sigma):
            continue
        w, inside = age_weight(p["age"], lo, hi, sigma)
        u = u_of(p["persona_uuid"])
        logk = math.log(u) / w if u > 0 else -math.inf
        cand.append((logk, p["persona_uuid"], p, w, inside, u))
    cand.sort(key=lambda c: (-c[0], c[1]))
    max_out = math.floor(cap * n)
    chosen, n_out = [], 0
    for rank, (logk, uid, p, w, inside, u) in enumerate(cand):
        if len(chosen) >= n:
            break
        if not inside:
            if n_out >= max_out:
                continue
            n_out += 1
        bot = dict(p)
        bot.update(in_target=inside, sample_weight=w, sample_u=u, sample_logkey=logk, sample_rank=rank)
        chosen.append(bot)
    info = {"age_range": [lo, hi], "n_requested": n, "n_selected": len(chosen), "n_candidates": len(cand),
            "n_candidates_in_target": sum(1 for c in cand if c[4]), "n_out_target": n_out,
            "max_out_target": max_out, "short": len(chosen) < n}
    return chosen, info


# ---- 주사위 ----
def test_sample_u_formula_and_pinned_values() -> None:
    for seed, uid in [(42, "p0000"), (7, "가나다-uuid"), (-3, "")]:
        x = int.from_bytes(hashlib.sha256(f"{seed}|{uid}|sample|1".encode("utf-8")).digest()[:8], "big") >> 12
        assert sample_u(seed, uid) == (x + 0.5) / 2**52
    assert sample_u(42, "p0000") == 0.8051714150402537
    assert sample_u(42, "p0001") == 0.08234402986210554
    assert sample_u(43, "p0000") == 0.994783862094185
    assert sample_u(0, "00000000-0000-0000-0000-000000000000") == 0.46580902622083353
    assert DECISION_CODE["SAMPLE"] == 1


def test_sample_u_range_edges() -> None:
    # 52비트 x가 0이어도, 최댓값이어도 u는 (0, 1) 안
    assert 0.0 < (0 + 0.5) / 2**52 < 1.0
    assert 0.0 < ((2**52 - 1) + 0.5) / 2**52 < 1.0
    us = sample_u_array(42, [f"p{i}" for i in range(20000)])
    assert us.dtype == np.float64 and us.shape == (20000,)
    assert float(us.min()) > 0.0 and float(us.max()) < 1.0
    assert 0.45 < float(us.mean()) < 0.55          # 대략 균등


def test_sample_u_array_bitwise_equals_scalar() -> None:
    uids = [f"u{i}" for i in range(500)] + ["", "한글", "a|b"]
    arr = sample_u_array(99, uids)
    assert arr.tobytes() == np.array([sample_u(99, x) for x in uids], dtype=np.float64).tobytes()
    assert sample_u_array(99, []).shape == (0,)


def test_sample_u_independent_per_bot_and_seed() -> None:
    a = sample_u_array(42, ["p1", "p2", "p3"])
    b = sample_u_array(42, ["p0", "p3", "zz", "p1", "p2"])   # 봇 추가·순서 바뀜
    assert a.tolist() == [b[3], b[4], b[1]]
    assert sample_u(42, "p1") != sample_u(43, "p1")


def test_engine_dice_unchanged() -> None:
    # 엔진 주사위는 그대로 default_rng 방식 (원본 vs 변형 공통 난수)
    seq = [42, int.from_bytes(hashlib.sha256(b"p1").digest()[:8], "big"),
           int.from_bytes(hashlib.sha256(b"cta").digest()[:8], "big"), DECISION_CODE["CLICK"]]
    assert dice(42, "p1", "cta", DECISION_CODE["CLICK"]) == float(np.random.default_rng(seq).random())


# ---- 참조 구현과 같음 ----
@pytest.mark.parametrize("age_range,n,seed", [((30, 39), 100, 42), ((30, 39), 10, 43), ((20, 24), 50, 1),
                                              ((45, 50), 300, 42), ((30, 39), 0, 42), ((90, 99), 5, 42)])
def test_matches_reference(age_range, n, seed) -> None:
    ps = _pool(800)
    got, gi = sample_bots(ps, age_range, n, seed, CFG)
    ref, ri = _reference(ps, age_range, n, seed, CFG)
    assert gi == ri
    assert got == ref   # 선택 순서, sample_u / weight / logkey / rank까지 그대로
    for b in got:
        assert type(b["in_target"]) is bool and type(b["sample_rank"]) is int


def test_matches_reference_with_ties_and_injected_dice() -> None:
    # 같은 u·같은 가중치 -> 키 동률 -> persona_uuid 순. u = 0 -> log k = -inf (맨 뒤)
    ps = [{"persona_uuid": uid, "age": 35} for uid in ("c", "a", "b", "e", "d")] + \
         [{"persona_uuid": "z0", "age": 28}, {"persona_uuid": "y0", "age": 28}]
    vals = {("e", "sample", 1): 0.0}
    fd = FixedDice(vals, default=0.5)
    got, gi = sample_bots(ps, (30, 39), 6, 42, {**CFG, "spill_cap": 0.34}, dice=lambda s, uid, k, c: fd(uid, k, c))
    ref, ri = _reference(ps, (30, 39), 6, 42, {**CFG, "spill_cap": 0.34},
                         u_of=lambda uid: 0.0 if uid == "e" else 0.5)
    assert got == ref and gi == ri
    assert [b["persona_uuid"] for b in got] == ["a", "b", "c", "d", "y0", "z0"]
    got7, _ = sample_bots(ps, (30, 39), 7, 42, {**CFG, "spill_cap": 0.3}, dice=lambda s, uid, k, c: fd(uid, k, c))
    assert [b["persona_uuid"] for b in got7][-1] == "e" and got7[-1]["sample_logkey"] == -math.inf


def test_empty_and_no_candidates() -> None:
    chosen, info = sample_bots([], (30, 39), 10, 42, CFG)
    assert chosen == [] and info["n_candidates"] == 0 and info["short"]
    chosen, info = sample_bots([{"persona_uuid": "a", "age": 80}], (30, 39), 10, 42, CFG)
    assert chosen == [] and info["n_candidates"] == 0


# ---- 성질 ----
def test_same_seed_same_result_and_input_order_free() -> None:
    ps = _pool(800)
    a, ia = sample_bots(ps, (30, 39), 100, 42, CFG)
    b, ib = sample_bots(list(reversed(ps)), (30, 39), 100, 42, CFG)
    assert a == b and ia == ib
    c, _ = sample_bots(ps, (30, 39), 100, 43, CFG)
    assert [x["persona_uuid"] for x in c] != [x["persona_uuid"] for x in a]


@pytest.mark.parametrize("n", [1, 5, 10, 37, 100, 400])
def test_spill_cap(n) -> None:
    chosen, info = sample_bots(_pool(800), (30, 39), n, 42, CFG)
    out = sum(not b["in_target"] for b in chosen)
    assert out <= math.floor(0.2 * n) == info["max_out_target"]
    assert info["n_out_target"] == out


def test_adding_bots_keeps_existing_u_and_nested_order() -> None:
    small = _pool(400)
    big = _pool(400) + _pool(400, start=400)
    s, _ = sample_bots(small, (30, 39), 400, 42, CFG)
    b, _ = sample_bots(big, (30, 39), 800, 42, CFG)
    bu = {x["persona_uuid"]: x["sample_u"] for x in b}
    for x in s:
        if x["persona_uuid"] in bu:
            assert bu[x["persona_uuid"]] == x["sample_u"] == sample_u(42, x["persona_uuid"])
    # 같은 집단에서 N을 늘리면 앞 N명 포함 (중첩 표본)
    s50, _ = sample_bots(big, (30, 39), 50, 42, CFG)
    s100, _ = sample_bots(big, (30, 39), 100, 42, CFG)
    assert set(x["persona_uuid"] for x in s50) <= set(x["persona_uuid"] for x in s100)


def test_weight_direction() -> None:
    # 범위 경계에 가까운 나이일수록 더 자주 뽑힘 (seed 여러 개 합산). 범위 밖 상한은 넉넉히
    ps = [{"persona_uuid": f"q{i:05d}", "age": 25 + i % 3 * 2} for i in range(3000)]   # 25, 27, 29세 각 1000명
    cnt = {25: 0, 27: 0, 29: 0}
    for seed in range(20):
        chosen, _ = sample_bots(ps, (30, 39), 150, seed, {**CFG, "spill_cap": 1.0})
        for b in chosen:
            cnt[b["age"]] += 1
    assert cnt[29] > cnt[27] > cnt[25]
    assert age_weight(29, 30, 39, 5)[0] > age_weight(27, 30, 39, 5)[0] > age_weight(25, 30, 39, 5)[0]


def test_pinned_selection_2026_11_30() -> None:
    chosen, info = sample_bots(_pool(800), (30, 39), 10, 42, CFG)
    assert [(b["persona_uuid"], b["age"], b["sample_rank"]) for b in chosen] == [
        ("p0405", 34, 0), ("p0152", 30, 1), ("p0776", 27, 2), ("p0573", 32, 3), ("p0309", 44, 4),
        ("p0574", 39, 7), ("p0764", 36, 8), ("p0617", 30, 13), ("p0246", 37, 17), ("p0277", 37, 20)]
    assert info == {"age_range": [30, 39], "n_requested": 10, "n_selected": 10, "n_candidates": 800,
                    "n_candidates_in_target": 258, "n_out_target": 2, "max_out_target": 2, "short": False}
