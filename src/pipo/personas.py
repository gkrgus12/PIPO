"""봇 입력 읽기: 채점 결과 jsonl(persona_uuid, axis_id, final_level) + 표본 parquet(uuid, age, sex, region).

- 엔진 입력은 단계 1~5 (S9). 저장 점수(1·3·5·7·9)는 쓰지 않음
- 채점 결과에 없는 축(v0: T7)은 3단계 고정, trait_status = unscored
- INT(주제 관심)도 unscored -> interest_level = None (엔진이 M0 = m0_unscored 사용)
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from pipo.engine.types import AXES, Bot

PERSONA_COLUMNS = ["uuid", "age", "sex", "region", "row_idx"]
UNSCORED_LEVEL = 3


def load_trait_levels(path: str | Path) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            r = json.loads(line)
            lv = int(r["final_level"])
            if not 1 <= lv <= 5:
                raise ValueError(f"final_level이 1~5 밖: {r['persona_uuid']} {r['axis_id']} {lv}")
            out.setdefault(r["persona_uuid"], {})[r["axis_id"]] = lv
    return out


def load_personas(traits_path: str | Path, personas_path: str | Path) -> list[dict]:
    """persona 기록 목록 (uuid 순으로 정렬). 채점 결과가 있는 사람만."""
    levels = load_trait_levels(traits_path)
    cols = [c for c in PERSONA_COLUMNS if c != "row_idx"]
    df = pd.read_parquet(personas_path, columns=None)
    keep = cols + (["row_idx"] if "row_idx" in df.columns else [])
    df = df[keep]
    out = []
    for row in df.itertuples(index=False):
        rec = row._asdict()
        uid = str(rec["uuid"])
        if uid not in levels:
            continue
        scored = {ax: ax in levels[uid] for ax in AXES}
        lv = {ax: levels[uid].get(ax, UNSCORED_LEVEL) for ax in AXES}
        out.append({
            "persona_uuid": uid,
            "age": int(rec["age"]),
            "sex": str(rec["sex"]),
            "region": str(rec["region"]),
            "row_idx": int(rec["row_idx"]) if "row_idx" in rec and rec["row_idx"] is not None else None,
            "levels": lv,
            "trait_status": {ax: ("scored" if scored[ax] else "unscored") for ax in AXES},
            "interest_level": None,
            "interest_status": "unscored",
        })
    out.sort(key=lambda r: r["persona_uuid"])
    return out


def to_bot(rec: dict) -> Bot:
    return Bot(
        persona_uuid=rec["persona_uuid"],
        levels=dict(rec["levels"]),
        scored={ax: rec["trait_status"][ax] == "scored" for ax in AXES},
        interest_level=rec.get("interest_level"),
    )
