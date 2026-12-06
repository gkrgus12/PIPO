"""발표 시연 실행: 같은 봇 집단으로 v0 → v1 (1차 수정), v1 → v2 (2차 수정)를 돌려 DB에 저장.

실행: python -I -X utf8 testpages/demo/run_demo.py [--db data/pipo.duckdb] [--n 1000] [--seed 7]
결과 run_id는 testpages/demo/runs.json에 남김 (화면에서 ?run=<run_id>&variant=<variant_run_id>로 열기).
시연용이며 분석 근거가 아님. 엔진 숫자 중 정하지 않은 값은 임시값(placeholder)으로 돌림.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from pipo.contracts import PageSource, RunRequest
from pipo.pipeline import run_simulation
from pipo.paths import default_db_path
from pipo.store import open_store

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
FACTS = ROOT / "fixtures" / "demo"


def src(v: str) -> PageSource:
    f = FACTS / f"timesale_{v}.json"
    return PageSource("folder", (HERE / f"timesale_{v}").as_posix(), f.as_posix())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(default_db_path()))
    ap.add_argument("--n", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    out = {}
    with open_store(a.db) as repo:
        for name, base, var in (("1차 수정", "v0", "v1"), ("2차 수정", "v1", "v2")):
            r = run_simulation(RunRequest(pages=(src(base),), variant_pages=(src(var),), age_range=(25, 34),
                                          topic="shopping", n=a.n, seed=a.seed, placeholders=True), repo)
            out[name] = {"base": base, "variant": var, "run_id": r.run_id, "variant_run_id": r.variant_run_id,
                         "experiment_id": r.experiment_id,
                         "submit_base": r.summary["in_target"]["submit_rate"],
                         "submit_variant": (r.variant_summary or {}).get("in_target", {}).get("submit_rate")}
            print(name, out[name])
    (HERE / "runs.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
