from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pipo.engine import AXES, Bot
from pipo.params import load_engine_params

ROOT = Path(__file__).resolve().parents[1]
MINI = ROOT / "tests" / "fixtures" / "mini_page.json"
RULEBOOK = ROOT / "config" / "slot_rulebook_v1.csv"              # 엔진이 읽는 24슬롯 규칙표
LEGACY_RULEBOOK = ROOT / "config" / "element_rulebook_v1.csv"    # 옛 등급 6종 (엔진 미사용, D1)
PARAMS = ROOT / "config" / "engine_params_v1.yaml"
SAMPLING = ROOT / "config" / "sampling_v1.yaml"


@pytest.fixture(scope="session")
def params() -> dict:
    """설정 파일의 값 + placeholder (엔진 테스트 공용)."""
    return load_engine_params(PARAMS, placeholders=True).values


@pytest.fixture()
def params_before_d21(params) -> dict:
    """D21 전의 조작 실패 배수(5단계 0.5)로 되돌린 값. 그때 저장한 기준 파일(d19_before·d20_before)과 봇 단위로 비교하는 테스트만 쓴다."""
    return {**params, "op_difficulty_mult": {1: 2.0, 3: 1.0, 5: 0.5}}


@pytest.fixture()
def mini_doc() -> dict:
    return json.loads(MINI.read_text(encoding="utf-8"))


def synthetic_bots(n: int, seed: int = 7) -> list[Bot]:
    """테스트용 봇. 단계는 지역 Generator로 (전역 np.random 아님)."""
    g = np.random.default_rng(seed)
    bots = []
    for i in range(n):
        lv = {ax: int(g.integers(1, 6)) for ax in AXES}
        scored = {ax: ax != "T7" for ax in AXES}
        bots.append(Bot(persona_uuid=f"bot-{i:05d}", levels=lv, scored=scored, interest_level=None))
    return bots


def sanity_bots(n: int, seed: int = 20261203) -> list[Bot]:
    """상식 검사용 봇: 일곱 축 모두 채점(1~5 고르게, 축끼리 독립), 주제 관심도 1~5. 봇 v0.9의 축 상관은 없음."""
    g = np.random.default_rng(seed)
    lv = g.integers(1, 6, size=(n, len(AXES)))
    interest = g.integers(1, 6, size=n)
    return [Bot(persona_uuid=f"sb-{i:05d}", levels={ax: int(lv[i, j]) for j, ax in enumerate(AXES)},
                scored={ax: True for ax in AXES}, interest_level=int(interest[i])) for i in range(n)]


class HashDice:
    """테스트용 빠른 주사위. RngDice와 같이 (seed, 봇, key, 판정 종류)에 묶이고 같은 seed면 같은 값.

    RngDice는 판정마다 numpy Generator를 새로 만들어 봇 1만 명 × 슬롯 등급별 반복에는 느리다.
    """

    def __init__(self, seed: int) -> None:
        self.seed = int(seed)

    def __call__(self, persona_uuid: str, key: str, decision_code: int) -> float:
        h = hashlib.blake2b(f"{self.seed}|{persona_uuid}|{key}|{decision_code}".encode("utf-8"), digest_size=8)
        return (int.from_bytes(h.digest(), "big") >> 11) / float(1 << 53)


@pytest.fixture()
def tiny_data(tmp_path):
    """git에 없는 표본 대신 임시 채점 결과·parquet."""
    rows, recs = [], []
    for i in range(300):
        uid = f"u{i:04d}"
        recs.append({"uuid": uid, "age": 22 + i % 26, "sex": "남자" if i % 2 else "여자", "region": "서울",
                     "row_idx": i})
        for j, ax in enumerate(("T1", "T2", "T3", "T4", "T5", "T6")):
            rows.append({"persona_uuid": uid, "axis_id": ax, "final_level": 1 + (i * (j + 3)) % 5})
    tr = tmp_path / "traits.jsonl"
    tr.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    pq = tmp_path / "personas.parquet"
    pd.DataFrame(recs).to_parquet(pq, index=False)
    return tr, pq
