"""엔진 민감도 측정 (docs/design/엔진_패치노트.md 8절, D17). 숫자를 고치는 도구가 아니다.

    python -I -X utf8 tools/sensitivity/run.py --exp E0          # 수렴 검사. 봇 수와 잡음 기준을 정함 (가장 먼저)
    python -I -X utf8 tools/sensitivity/run.py --exp E1          # E1~E6은 E0이 정한 봇 수를 읽어 씀
    python -I -X utf8 tools/sensitivity/run.py --exp all         # E0 -> E1 ... E6 -> 요약·그림
    python -I -X utf8 tools/sensitivity/run.py --exp all --quick # 빨리 확인: 봇 200명, 숫자 3개만 (결과는 data/ 아래)
    python -I -X utf8 tools/sensitivity/run.py --exp repro --param k14   # 같은 실행을 두 번 돌려 바이트 단위로 같은지
    python -I -X utf8 tools/sensitivity/report.py                # CSV -> summary.md, 그림

결과 표: docs/validation/sensitivity_v1/ (git에 넣음). 실행별 원자료: data/sensitivity/ (git에 넣지 않음).
같은 명령을 두 번 돌리면 결과 파일이 바이트 단위로 같다 (봇 추출과 엔진 주사위가 seed에 묶여 있음).
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))    # -I로 돌리면 스크립트 폴더가 경로에 없음

import core  # noqa: E402
import pages  # noqa: E402
from pipo.engine.ledger import END_ORDER  # noqa: E402

ROOT = pages.ROOT
OUT_DIR = ROOT / "docs" / "validation" / "sensitivity_v1"
RAW_DIR = ROOT / "data" / "sensitivity"
E0_SIZES = (100, 300, 1000, 3000, 10000)
E0_STD_LIMIT_PP = 1.0
FACTORS = (0.8, 1.2)
TAU_VALUES = (0.05, 0.1, 0.2, 0.4)
W23_VALUES = (0.0, 0.2, 0.4)
S23_LEVELS = (4, 2)
QUICK_BOTS = 200
QUICK_PARAMS = ("click_tau", "k14", "t4_allowed_steps")
EXPS = ("E0", "E1", "E2", "E3", "E4", "E5", "E6")
PARAM_COLS = ["exp", "param", "variant", "page", "base_pct", "conv_pct", "delta_pp", "noise_pp", "ratio",
              "top1_base", "top1", "top_changed", "top3_base", "top3", "top3_changed", "note", "class"]


class Ctx:
    def __init__(self, quick: bool, db: str | None) -> None:
        self.quick = quick
        self.out = RAW_DIR / "quick" / "out" if quick else OUT_DIR
        self.raw = RAW_DIR / "quick" / "raw" if quick else RAW_DIR / "raw"
        self.db = db
        self.params = core.base_params()
        self.pages = {name: pages.make_page(name) for name in pages.PAGES}
        self._pools: dict[str, core.Pool] = {}
        self._base: dict[str, dict] = {}
        self._meta: dict | None = None

    def pool(self, version: str = "v0.9") -> core.Pool:
        if version not in self._pools:
            self._pools[version] = core.Pool(version, self.db)
        return self._pools[version]

    @property
    def meta(self) -> dict:
        if self._meta is None:
            path = self.out / "run_meta.json"
            if not path.is_file():
                raise SystemExit("E0을 먼저 돌려야 함 (봇 수와 잡음 기준이 run_meta.json에 없음): --exp E0")
            import json
            self._meta = json.loads(path.read_text(encoding="utf-8"))
        return self._meta

    @property
    def n_bots(self) -> int:
        return int(self.meta["n_bots"])

    def noise(self, page: str) -> float:
        return float(self.meta["noise_pp"][page])

    def base(self, page: str) -> dict:
        """기준 실행: seed 42, 정한 봇 수, 설정 그대로."""
        if page not in self._base:
            rec = core.run_once(self.pages[page], self.pool().chosen(core.BASE_SEED, self.n_bots), self.params,
                                core.BASE_SEED)
            core.write_json(self.raw / "base" / f"{page}.json", core.public(rec))
            self._base[page] = rec
        return self._base[page]

    def save(self, exp: str, name: str, rec: dict) -> None:
        core.write_json(self.raw / exp / f"{name}.json", core.public(rec))


def compare(ctx: Ctx, page: str, rec: dict) -> dict:
    """기준 실행과 비교한 요약 지표 (8-4)."""
    base = ctx.base(page)
    delta = (rec["submit_rate"] - base["submit_rate"]) * 100.0
    noise = ctx.noise(page)
    return {
        "page": page, "base_pct": base["submit_rate"] * 100.0, "conv_pct": rec["submit_rate"] * 100.0,
        "delta_pp": delta, "noise_pp": noise, "ratio": core.noise_ratio(delta, noise),
        "top1_base": base["top1"], "top1": rec["top1"], "top_changed": rec["top1"] != base["top1"],
        "top3_base": base["top3"], "top3": rec["top3"], "top3_changed": rec["top3"] != base["top3"],
    }


def write_pages(ctx: Ctx) -> None:
    rows = [r for name in pages.PAGES for r in pages.grade_rows(name)]
    core.write_csv(ctx.out / "pages_grades.csv", rows,
                   ["page", "slot", "slot_id", "element_id", "target", "level", "rule_id", "match"])


# ---------------------------------------------------------------- E0 수렴

def exp_e0(ctx: Ctx) -> None:
    sizes = (50, QUICK_BOTS) if ctx.quick else E0_SIZES
    rows, ok_by_n = [], {n: True for n in sizes}
    stds: dict[tuple[str, int], float] = {}
    for page in pages.PAGES:
        for n in sizes:
            convs, tops = [], []
            for seed in core.NOISE_SEEDS:
                rec = core.run_once(ctx.pages[page], ctx.pool().chosen(seed, n), ctx.params, seed)
                ctx.save("E0", f"{page}_n{n}_s{seed}", rec)
                convs.append(rec["submit_rate"] * 100.0)
                tops.append(rec["top1"])
            sd = core.stdev(convs)
            same = len(set(tops)) == 1
            meets = sd <= E0_STD_LIMIT_PP and same
            ok_by_n[n] = ok_by_n[n] and meets
            stds[page, n] = sd
            rows.append({"page": page, "n_bots": n, "mean_pct": sum(convs) / len(convs), "std_pp": sd,
                         "min_pct": min(convs), "max_pct": max(convs), "top1_by_seed": "|".join(tops),
                         "top1_same": same, "meets_rule": meets})
    core.write_csv(ctx.out / "convergence.csv", rows,
                   ["page", "n_bots", "mean_pct", "std_pp", "min_pct", "max_pct", "top1_by_seed", "top1_same",
                    "meets_rule"])
    passing = [n for n in sizes if ok_by_n[n]]
    chosen = passing[0] if passing else sizes[-1]
    meta = {"n_bots": chosen, "rule_met": bool(passing), "std_limit_pp": E0_STD_LIMIT_PP,
            "noise_pp": {page: round(stds[page, chosen], 6) for page in pages.PAGES},
            "pool_version": "v0.9", "topic": core.TOPIC, "age_range": list(core.AGE_RANGE),
            "base_seed": core.BASE_SEED, "noise_seeds": list(core.NOISE_SEEDS), "sizes": list(sizes),
            "quick": ctx.quick}
    core.write_json(ctx.out / "run_meta.json", meta)
    ctx._meta = None
    print(f"E0: 봇 수 {chosen}명 (규칙 충족: {bool(passing)}), 잡음 기준 {meta['noise_pp']}")


# ---------------------------------------------------------------- E1 숫자 하나씩, E2 클릭 기울기

def _write_params(ctx: Ctx, exp: str, rows: list[dict]) -> None:
    core.write_csv(ctx.raw / f"params_{exp}.csv", rows, PARAM_COLS)
    merged = []
    for e in ("E1", "E2"):
        part = ctx.raw / f"params_{e}.csv"
        if part.is_file():
            merged += core.read_csv(part)
    core.write_csv(ctx.out / "params_summary.csv", merged, PARAM_COLS)


def exp_e1(ctx: Ctx) -> None:
    keys = core.numeric_params(ctx.params)
    if ctx.quick:
        keys = [k for k in keys if k in QUICK_PARAMS]
    rows = []
    for key in keys:
        mine = []
        for factor in FACTORS:
            params, note = core.scaled(ctx.params, key, factor)
            for page in pages.PAGES:
                rec = core.run_once(ctx.pages[page], ctx.pool().chosen(core.BASE_SEED, ctx.n_bots), params,
                                    core.BASE_SEED)
                ctx.save("E1", f"{key}_x{factor}_{page}", rec)
                mine.append({"exp": "E1", "param": key, "variant": f"x{factor}", "note": note,
                             **compare(ctx, page, rec)})
        cls = core.classify(mine)
        rows += [{**r, "class": cls} for r in mine]
    _write_params(ctx, "E1", rows)
    print(f"E1: 숫자 {len(keys)}개 × 2 × 페이지 3")


def exp_e2(ctx: Ctx) -> None:
    rows = []
    for tau in TAU_VALUES:
        params = {**ctx.params, "click_tau": tau}
        for page in pages.PAGES:
            rec = core.run_once(ctx.pages[page], ctx.pool().chosen(core.BASE_SEED, ctx.n_bots), params,
                                core.BASE_SEED)
            ctx.save("E2", f"tau{tau}_{page}", rec)
            rows.append({"exp": "E2", "param": "click_tau", "variant": f"={tau}", "note": "", "class": "",
                         **compare(ctx, page, rec)})
    _write_params(ctx, "E2", rows)


# ---------------------------------------------------------------- E3 S23의 T3 조절

def exp_e3(ctx: Ctx) -> None:
    rows = []
    for s23 in S23_LEVELS:
        page = pages.make_page("mid", {"S23": s23})
        got = page.grades["social_dependency"].level
        for w in W23_VALUES:
            rec = core.run_once(page, ctx.pool().chosen(core.BASE_SEED, ctx.n_bots), {**ctx.params, "w23": w},
                                core.BASE_SEED)
            ctx.save("E3", f"s23_{s23}_w{w}", rec)
            common = {"s23_target": s23, "s23_level": got, "w23": w}
            rows.append({**common, "group": "all", "n": rec["n"], "conv_pct": rec["submit_rate"] * 100.0,
                         "exit_intent_pct": rec["end_rates"]["exit_intent"] * 100.0,
                         "exit_patience_pct": rec["end_rates"]["exit_patience"] * 100.0, "top1": rec["top1"]})
            for lv in core.LEVELS:
                c = rec["axis_levels"]["T3"][str(lv)]
                n = c["n"]
                rows.append({**common, "group": f"T3={lv}", "n": n,
                             "conv_pct": c["submitted"] / n * 100.0 if n else None,
                             "exit_intent_pct": c["ends"]["exit_intent"] / n * 100.0 if n else None,
                             "exit_patience_pct": c["ends"]["exit_patience"] / n * 100.0 if n else None,
                             "top1": ""})
    core.write_csv(ctx.out / "w23.csv", rows,
                   ["s23_target", "s23_level", "w23", "group", "n", "conv_pct", "exit_intent_pct",
                    "exit_patience_pct", "top1"])


# ---------------------------------------------------------------- E4 축별

def exp_e4(ctx: Ctx) -> None:
    level_rows, sum_rows = [], []
    for page in pages.PAGES:
        base = ctx.base(page)
        chosen = ctx.pool().chosen(core.BASE_SEED, ctx.n_bots)
        level_of = {b["persona_uuid"]: {**b["levels"], "INT": b.get("interest_level")} for b in chosen}
        for ax in core.AXIS_KEYS:                                # (가) 단계별로 나눠 보기
            for lv in core.LEVELS:
                c = base["axis_levels"][ax][str(lv)]
                n = c["n"]
                only = {uid for uid, d in level_of.items() if d[ax] == lv}
                reasons, _ = core.exit_reasons(base["_res"], only)
                level_rows.append({"page": page, "axis": ax, "level": lv, "n": n,
                                   "conv_pct": c["submitted"] / n * 100.0 if n else None,
                                   **{f"{k}_pct": (c["ends"][k] / n * 100.0 if n else None) for k in END_ORDER},
                                   "top1": core.top1(reasons)})
    for ax in core.AXIS_KEYS:                                    # (나) 그 축만 3으로 고정
        mine = []
        for page in pages.PAGES:
            chosen = ctx.pool().chosen(core.BASE_SEED, ctx.n_bots)
            rec = core.run_once(ctx.pages[page], chosen, ctx.params, core.BASE_SEED, fix_axis=ax)
            ctx.save("E4", f"fix_{ax}_{page}", rec)
            moved = sum(1 for b in chosen if (b.get("interest_level") if ax == "INT" else b["levels"][ax]) != 3)
            lv = ctx.base(page)["axis_levels"][ax]
            conv = {k: (lv[str(k)]["submitted"] / lv[str(k)]["n"] * 100.0 if lv[str(k)]["n"] else None)
                    for k in core.LEVELS}
            mine.append({"axis": ax, "moved_pct": moved / len(chosen) * 100.0,
                         "level1_conv_pct": conv[1], "level5_conv_pct": conv[5],
                         "level5_minus_1_pp": (conv[5] - conv[1]) if None not in (conv[1], conv[5]) else None,
                         **compare(ctx, page, rec)})
        cls = core.classify(mine)
        sum_rows += [{**r, "class": cls} for r in mine]
    core.write_csv(ctx.out / "axes_levels.csv", level_rows,
                   ["page", "axis", "level", "n", "conv_pct", *[f"{k}_pct" for k in END_ORDER], "top1"])
    core.write_csv(ctx.out / "axes_summary.csv", sum_rows,
                   ["axis", "page", "level1_conv_pct", "level5_conv_pct", "level5_minus_1_pp", "moved_pct",
                    "base_pct", "conv_pct", "delta_pp", "noise_pp", "ratio", "top1_base", "top1", "top_changed",
                    "top3_base", "top3", "top3_changed", "class"])


# ---------------------------------------------------------------- E5 T4 × T5

def exp_e5(ctx: Ctx) -> None:
    rows = []
    for page in pages.PAGES:
        base = ctx.base(page)
        chosen = ctx.pool().chosen(core.BASE_SEED, ctx.n_bots)
        cell_of = {b["persona_uuid"]: (b["levels"]["T4"], b["levels"]["T5"]) for b in chosen}
        cells = {(a, b): [0, 0, 0, 0] for a in core.LEVELS for b in core.LEVELS}
        for s in base["_res"].sessions:
            c = cells[cell_of[s["persona_uuid"]]]
            c[0] += 1
            c[1] += bool(s["submitted"])
            c[2] += s["end_type"] == "exit_patience"
            c[3] += s["end_type"] == "deferred"
        for (t4, t5), (n, sub, pat, dfr) in sorted(cells.items()):
            rows.append({"page": page, "T4": t4, "T5": t5, "n": n,
                         "conv_pct": sub / n * 100.0 if n else None,
                         "exit_patience_pct": pat / n * 100.0 if n else None,
                         "deferred_pct": dfr / n * 100.0 if n else None, "under_30": n < 30})
    core.write_csv(ctx.out / "t4t5_grid.csv", rows,
                   ["page", "T4", "T5", "n", "conv_pct", "exit_patience_pct", "deferred_pct", "under_30"])


# ---------------------------------------------------------------- E6 봇 v0.8 대 v0.9

def exp_e6(ctx: Ctx) -> None:
    new = ctx.pool("v0.9").chosen(core.BASE_SEED, ctx.n_bots)
    old = ctx.pool("v0.8").chosen(core.BASE_SEED, ctx.n_bots)
    a, b = [x["persona_uuid"] for x in new], [x["persona_uuid"] for x in old]
    match = len(set(a) & set(b)) / len(a) * 100.0
    by_old = {x["persona_uuid"]: x for x in old}
    same_levels = {ax: sum(1 for x in new if x["persona_uuid"] in by_old and
                           (x.get("interest_level") if ax == "INT" else x["levels"][ax]) ==
                           (by_old[x["persona_uuid"]].get("interest_level") if ax == "INT"
                            else by_old[x["persona_uuid"]]["levels"][ax])) / len(new) * 100.0
                   for ax in core.AXIS_KEYS}
    rows = []
    for page in pages.PAGES:
        base = ctx.base(page)
        rec = core.run_once(ctx.pages[page], old, ctx.params, core.BASE_SEED)
        ctx.save("E6", f"v0.8_{page}", rec)
        for ver, r in (("v0.9", base), ("v0.8", rec)):
            rows.append({"page": page, "pool": ver, "n": r["n"], "conv_pct": r["submit_rate"] * 100.0,
                         **{f"{k}_pct": r["end_rates"][k] * 100.0 for k in END_ORDER},
                         "top1": r["top1"], "top3": r["top3"],
                         "delta_pp_vs_v0.9": (r["submit_rate"] - base["submit_rate"]) * 100.0,
                         "noise_pp": ctx.noise(page), "uuid_match_pct": match, "same_order": a == b,
                         **{f"same_{ax}_pct": same_levels[ax] for ax in core.AXIS_KEYS}})
    core.write_csv(ctx.out / "pool_compare.csv", rows,
                   ["page", "pool", "n", "conv_pct", *[f"{k}_pct" for k in END_ORDER], "top1", "top3",
                    "delta_pp_vs_v0.9", "noise_pp", "uuid_match_pct", "same_order",
                    *[f"same_{ax}_pct" for ax in core.AXIS_KEYS]])


def exp_repro(ctx: Ctx, key: str) -> bool:
    """재현성 확인: E1의 숫자 하나를 두 번 돌려 결과 파일이 바이트 단위로 같은지, 본 결과의 그 줄과도 같은지."""
    files = []
    for tag in ("a", "b"):
        rows = []
        for factor in FACTORS:
            params, note = core.scaled(ctx.params, key, factor)
            for page in pages.PAGES:
                rec = core.run_once(ctx.pages[page], ctx.pool().chosen(core.BASE_SEED, ctx.n_bots), params,
                                    core.BASE_SEED)
                core.write_json(ctx.raw / "repro" / tag / f"{key}_x{factor}_{page}.json", core.public(rec))
                rows.append({"exp": "E1", "param": key, "variant": f"x{factor}", "note": note,
                             **compare(ctx, page, rec)})
        cls = core.classify(rows)
        path = ctx.raw / "repro" / f"{tag}.csv"
        core.write_csv(path, [{**r, "class": cls} for r in rows], PARAM_COLS)
        files.append(path)
        ctx._base.clear()                       # 두 번째는 기준 실행도 다시 계산
    same = files[0].read_bytes() == files[1].read_bytes()
    raw_same = all((ctx.raw / "repro" / "a" / p.name).read_bytes() == p.read_bytes()
                   for p in sorted((ctx.raw / "repro" / "b").glob(f"{key}_*.json")))
    main_rows = [r for r in core.read_csv(ctx.out / "params_summary.csv") if r["exp"] == "E1" and r["param"] == key]
    same_main = main_rows == core.read_csv(files[0])
    print(f"재현성 ({key}): 두 번 돌린 표 바이트 동일 {same}, 원자료 바이트 동일 {raw_same}, "
          f"본 결과(params_summary.csv)의 그 줄과 동일 {same_main}")
    return same and raw_same and same_main


RUNNERS = {"E0": exp_e0, "E1": exp_e1, "E2": exp_e2, "E3": exp_e3, "E4": exp_e4, "E5": exp_e5, "E6": exp_e6}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="엔진 민감도 측정 (엔진_패치노트.md 8절). 숫자를 고치지 않는다")
    ap.add_argument("--exp", required=True, choices=(*EXPS, "all", "repro"),
                    help="실험 하나, all, 또는 repro(E1의 숫자 하나를 두 번 돌려 바이트 단위로 같은지 확인)")
    ap.add_argument("--param", default="k14", help="--exp repro에서 확인할 숫자 (기본 k14)")
    ap.add_argument("--quick", action="store_true", help=f"빨리 확인: 봇 {QUICK_BOTS}명, 숫자 3개만. 결과는 data/sensitivity/quick/")
    ap.add_argument("--db", help="DB 파일 (기본: 저장소 data/pipo.duckdb)")
    a = ap.parse_args(argv)
    ctx = Ctx(a.quick, a.db)
    if a.exp == "repro":
        return 0 if exp_repro(ctx, a.param) else 1
    write_pages(ctx)
    times = {}
    for exp in (EXPS if a.exp == "all" else (a.exp,)):
        if exp == "E6":
            from pipo.store import open_store
            from pipo.paths import default_db_path
            with open_store(a.db or default_db_path().as_posix()) as repo:
                versions = [m["pool_version"] for m in repo.list_pools()]
            if "v0.8" not in versions:
                print("E6 건너뜀: 봇 집단 v0.8이 DB에 없음")
                continue
        t = time.time()
        RUNNERS[exp](ctx)
        times[exp] = round(time.time() - t, 1)
        print(f"{exp} 끝: {times[exp]}초 -> {ctx.out.as_posix()}")
    core.write_json(ctx.raw / f"timing_{a.exp}.json", times)       # 시간은 실행마다 달라 git 밖(data/)에만 둠
    if a.exp == "all":
        import report
        report.build(ctx.out)
    print(f"전체 {sum(times.values()):.1f}초")
    return 0


if __name__ == "__main__":
    sys.exit(main())
