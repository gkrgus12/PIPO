"""PIPO 명령행: `python -I -X utf8 -m pipo <명령> ...`.

simulate: 요소 사실(또는 하네스) -> 등급 -> DB 봇 추출 -> 엔진 -> DB 저장. `pipo.pipeline.run_simulation` 하나만 부름
  python -I -X utf8 -m pipo simulate --facts fixtures/face_signup_elements.json --age 25-34 --topic finance \
      --n 1000 --seed 42 [--variant-facts <json>] [--placeholders] [--db <DB 파일>]
  --db 기본값: 환경변수 PIPO_DB -> 저장소면 <PIPO>/data/pipo.duckdb -> 설치본이면 사용자 데이터 폴더 (pipo.paths)
db init: DB 파일과 테이블 만들기
pool export|install: 봇 집단 파일 내보내기·적재 (`pipo.pool.main` 그대로)
run: (옛 경로) 파일에서 바로 읽어 runs/<이름>/에 쓰기. DB 안 씀. --traits·--personas 기본값은 저장소 안에서만 있음
  run_config.json, elements.json, bots.jsonl, events.jsonl, sessions.jsonl, summary.json
종료 코드: 0 성공, 1 실행 거부(TBD·스키마 위반·하네스 없음·봇 집단 없음·출력 폴더 있음 등), 2 사용법 오류.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from pipo import ENGINE_VERSION
from pipo.contracts import PageSource, RunRequest
from pipo.harness_adapter import FactsValidationError, HarnessUnavailableError
from pipo.engine import PageStatusError, simulate, summarize
from pipo.page import element_table, load_page, sha256_file
from pipo.params import ParamsTBDError, load_engine_params, load_sampling
from pipo.personas import load_personas, to_bot
from pipo.rng import RngDice
from pipo.sample import parse_age_range, sample_bots
from pipo.paths import config_path, default_db_path, display
from pipo.store import StoreError, open_store

DEFAULTS = {
    "params": "config/engine_params_v1.yaml",
    "sampling": "config/sampling_v1.yaml",
    "rulebook": "config/slot_rulebook_v1.csv",
    "traits": "data/segment/trait_score_v2_T1_T2_T3_T4_T5_T6.jsonl",
    "personas": "data/segment/sample_ext_2500.parquet",
}
CONFIG_KEYS = ("params", "sampling", "rulebook")   # 설치본에도 있음 (패키지 사본)
REPO_ONLY_KEYS = ("traits", "personas")            # 저장소 data/segment/ 안에만 있음 (git 제외, 세그먼트 담당에게 받음)


def _db_default_help() -> tuple[str, str]:
    p = default_db_path()
    return p.as_posix(), (f"기본값 {display(p)} (환경변수 PIPO_DB -> 저장소 data/pipo.duckdb -> "
                          "설치본이면 사용자 데이터 폴더)")


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=False, allow_nan=False)


def _write_jsonl(path: Path, rows) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(_dump(r))
            f.write("\n")


def _write_json(path: Path, obj) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False))
        f.write("\n")


def _posix(p: str) -> str:
    return Path(p).as_posix()


def register_run(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("run", help="봇 N명이 페이지를 지나가는 실행 1회")
    p.add_argument("--page", required=True, help="요소 사실 JSON (스키마 v1, 스크린샷 불필요)")
    p.add_argument("--age", required=True, help="타깃 연령 범위, 예: 30-39")
    p.add_argument("--n", type=int, required=True, help="봇 수")
    p.add_argument("--seed", type=int, required=True, help="run seed")
    p.add_argument("--out", required=True, help="출력 폴더 (이미 있으면 거부)")
    p.add_argument("--placeholders", action="store_true", help="TBD 항목을 placeholder 값으로 실행")
    for k, v in DEFAULTS.items():
        note = " (저장소 안에서만 있음, 설치본에서는 직접 지정)" if k in REPO_ONLY_KEYS else ""
        p.add_argument(f"--{k}", default=v, help=f"기본값 {v}{note}")
    p.set_defaults(func=cmd_run)


def run_to_dir(args: argparse.Namespace) -> Path:
    out = Path(args.out)
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"출력 폴더가 이미 있고 비어 있지 않음 (덮어쓰지 않음): {out.as_posix()}")
    for k in CONFIG_KEYS:  # 현재 폴더에 없으면 저장소 원본 -> 패키지 사본
        setattr(args, k, config_path(getattr(args, k)).as_posix())
    loaded = load_engine_params(args.params, placeholders=args.placeholders)
    sampling = load_sampling(args.sampling)
    page = load_page(args.page, args.rulebook)
    if page.status != "ok":
        raise PageStatusError(f"페이지 상태가 {page.status}라 실행하지 않음: {page.status_reason}")
    personas = load_personas(args.traits, args.personas)
    age = parse_age_range(args.age)
    chosen, sample_info = sample_bots(personas, age, args.n, args.seed, sampling.values)
    bots = [to_bot(b) for b in chosen]
    result = simulate(page, bots, loaded.values, RngDice(args.seed))

    unscored = sorted({ax for b in chosen for ax, st in b["trait_status"].items() if st == "unscored"})
    out.mkdir(parents=True, exist_ok=True)
    inputs = {}
    for k in ("page", "rulebook", "params", "sampling", "traits", "personas"):
        path = getattr(args, k)
        inputs[k] = {"path": _posix(path), "sha256": sha256_file(path)}
    config = {
        "engine_version": ENGINE_VERSION,
        "params_version": loaded.meta.get("engine_version"),
        "page_id": page.page_id,
        "age_range": args.age,
        "n": args.n,
        "seed": args.seed,
        "has_placeholder": loaded.has_placeholder,
        "placeholder_keys": loaded.placeholder_keys,
        "params_resolved": loaded.values,
        "params_status": loaded.status,
        "sampling": sampling.values,
        "sample_info": sample_info,
        "unscored_axes": unscored,
        "interest_status": "unscored",
        "M0_note": "INT unscored -> M0 = m0_unscored",
        "inputs": inputs,
        "engine_info": {"rulebook": Path(args.rulebook).name, **result.info},
    }
    _write_json(out / "run_config.json", config)
    _write_json(out / "elements.json", element_table(page))
    vals = {v["persona_uuid"]: v for v in result.bot_values}
    bot_rows = []
    for b in chosen:
        row = {k: b[k] for k in ("persona_uuid", "row_idx", "age", "sex", "region", "in_target", "sample_weight",
                                 "sample_rank", "levels", "trait_status", "interest_level", "interest_status")}
        v = vals[b["persona_uuid"]]
        row.update(level_cont=v["level_cont"], r2_u=v["r2_u"], values=v["values"], M0=v["M0"])
        bot_rows.append(row)
    _write_jsonl(out / "bots.jsonl", bot_rows)
    _write_jsonl(out / "events.jsonl", result.events)
    _write_jsonl(out / "sessions.jsonl", result.sessions)
    summary = summarize(result.sessions, {b["persona_uuid"]: b for b in chosen})
    summary["has_placeholder"] = loaded.has_placeholder
    summary["placeholder_count"] = len(loaded.placeholder_keys)
    summary["unscored_axes"] = unscored
    summary["funnel_present"] = bool(page.funnel())
    summary["unconfirmed_slots"] = list(page.unconfirmed_slots)
    _write_json(out / "summary.json", summary)
    return out


def cmd_run(args: argparse.Namespace) -> int:
    try:
        out = run_to_dir(args)
    except (ParamsTBDError, FileExistsError, PageStatusError) as e:
        print(f"실행 거부: {e}", file=sys.stderr)
        return 1
    s = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    a = s["all"]
    head = f"임시값 {s['placeholder_count']}개 사용 | " if s["has_placeholder"] else ""
    print(_primary_line(head, a))
    print(_click_line("", a))
    print(f"봇 {a['n']}명 -> {out.as_posix()}")
    print("끝 종류: " + ", ".join(f"{k} {v}" for k, v in a["end_counts"].items()))
    if s["unscored_axes"]:
        print(f"미채점 축(3단계 고정): {', '.join(s['unscored_axes'])}, INT unscored")
    if s.get("unconfirmed_slots"):
        print(f"미확인 슬롯(효과 없이 계산): {', '.join(s['unconfirmed_slots'])}")
    return 0


# ---------------------------------------------------------------- db / pool / simulate (DB 경로)

def register_db(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("db", help="DB 준비 (db init)")
    dsub = p.add_subparsers(dest="db_command", metavar="<db 명령>")
    i = dsub.add_parser("init", help="DB 파일과 테이블 만들기 (여러 번 해도 같음)")
    db_default, db_help = _db_default_help()
    i.add_argument("--db", default=db_default, help=db_help)
    i.set_defaults(func=cmd_db_init)


def cmd_db_init(args: argparse.Namespace) -> int:
    try:
        with open_store(args.db) as repo:
            pools = repo.list_pools()
    except (StoreError, NotImplementedError) as e:
        print(f"실행 거부: {e}", file=sys.stderr)
        return 1
    print(f"DB 준비됨: {_posix(args.db)}")
    if pools:
        print("적재된 봇 집단: " + ", ".join(str(m["pool_version"]) for m in pools))
    else:
        print(f"적재된 봇 집단 없음 -> pipo pool install --manifest <...manifest.json> --db {_posix(args.db)}")
    return 0


def register_pool(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("pool", help="봇 집단 파일 export | install (pipo.pool과 같은 인자)", add_help=False)
    p.add_argument("pool_args", nargs=argparse.REMAINDER)
    p.set_defaults(func=cmd_pool)


def cmd_pool(args: argparse.Namespace) -> int:
    from pipo import pool
    try:
        return pool.main(args.pool_args)
    except (pool.PoolError, StoreError, FileNotFoundError) as e:
        print(f"실행 거부: {e}", file=sys.stderr)
        return 1


def _source(text: str, facts: str | None) -> PageSource:
    """--page 값 -> PageSource. http(s)는 url, .zip은 zip, 그 밖은 folder."""
    if re.match(r"^https?://", text):
        return PageSource("url", text, facts)
    if text.lower().endswith(".zip"):
        return PageSource("zip", text, facts)
    return PageSource("folder", text, facts)


def _pages(facts: str | None, pages: list[str] | None) -> tuple[PageSource, ...]:
    """--page가 있으면 장마다 PageSource (facts를 주면 묶음 전체의 facts_override). --facts만 있으면 한 장."""
    if pages:
        return tuple(_source(t, facts) for t in pages)
    if facts:
        return (PageSource("folder", facts, facts),)
    return ()


def register_simulate(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("simulate", help="페이지 -> 등급 -> DB 봇 -> 엔진 -> DB 저장 (run_id 출력)")
    p.add_argument("--facts", help="요소 사실 JSON (스키마 v1). 주면 하네스 대신 이 파일 (fixture 어댑터)")
    p.add_argument("--page", action="append", help="페이지 폴더·zip·URL. 여러 번: 1장 landing, 2장부터 funnel")
    p.add_argument("--variant-facts", help="비교용 변형 요소 사실 JSON (같은 봇·같은 seed)")
    p.add_argument("--variant-page", action="append", help="비교용 변형 페이지 폴더·zip·URL")
    p.add_argument("--age", required=True, help="타깃 연령 범위, 예: 25-34")
    p.add_argument("--topic", required=True, help="주제 (필수)")
    p.add_argument("--n", type=int, default=1000, help="봇 수 (기본 1000)")
    p.add_argument("--seed", type=int, default=42, help="run seed (기본 42)")
    p.add_argument("--placeholders", action="store_true", help="TBD 엔진 숫자를 placeholder 값으로 실행")
    db_default, db_help = _db_default_help()
    p.add_argument("--db", default=db_default, help=db_help)
    p.add_argument("--pool-version", help="봇 집단 버전 (기본: 가장 최근 적재)")
    p.add_argument("--viewport", default="1440x900", help="뷰포트 WxH (기본 1440x900, PC)")
    p.add_argument("--allow-remote-styles", action="store_true",
                   help="외부 주소의 스타일시트·글꼴을 불러옴 (기본: 외부 요청 없음. 이미지 등은 켜도 막음)")
    p.add_argument("--facts-patch", help="사람이 확인한 사실 JSON (schemas/facts_patch_v1.json). 원본 페이지의 요소 사실에 덧붙임")
    for k in ("params", "sampling", "rulebook"):
        p.add_argument(f"--{k}", help=f"설정 파일 덮어쓰기 (기본 {DEFAULTS[k]})")
    p.add_argument("--json", action="store_true", help="결과를 JSON 한 줄로")
    p.set_defaults(func=cmd_simulate)


def _primary_line(label: str, a: dict) -> str:
    return f"{label}제출 전환(기본 지표) {a['submit_rate']:.3f}"


def _click_line(label: str, a: dict) -> str:
    return (f"{label}보조: 참여 CTA 클릭 {a['participation_click_rate']:.3f} (funnel 진입 포함, "
            f"funnel 없는 페이지의 클릭 전환 convert_click {a['end_counts']['convert_click']}명)")


def _print_block(label: str, s: dict, head: str = "") -> None:
    a = s["all"]
    print(_primary_line(head + label, a))
    print(_click_line(label, a))
    print(f"{label}끝 종류: " + ", ".join(f"{k} {v}" for k, v in a["end_counts"].items()))


def _request(args: argparse.Namespace) -> RunRequest:
    try:
        w, h = (int(x) for x in args.viewport.lower().split("x"))
    except ValueError:
        raise ValueError(f"--viewport는 WxH 형식 (예: 1440x900): {args.viewport!r}") from None
    pages = _pages(args.facts, args.page)
    if not pages:
        raise ValueError("--facts 또는 --page 중 하나는 필요")
    variant = _pages(args.variant_facts, args.variant_page) or None
    return RunRequest(pages=pages, age_range=parse_age_range(args.age), topic=args.topic, n=args.n,
                      seed=args.seed, variant_pages=variant, placeholders=args.placeholders,
                      pool_version=args.pool_version, viewport=(w, h),
                      allow_remote_styles=bool(getattr(args, "allow_remote_styles", False)),
                      facts_patch=getattr(args, "facts_patch", None),
                      config={k: getattr(args, k) for k in ("params", "sampling", "rulebook") if getattr(args, k)})


def cmd_simulate(args: argparse.Namespace) -> int:
    from pipo.pipeline import PageBlockedError, PipelineError, result_counts, run_simulation
    try:
        req = _request(args)
    except ValueError as e:
        print(f"입력 오류: {e}", file=sys.stderr)
        return 2
    try:
        with open_store(args.db) as repo:
            res = run_simulation(req, repo)
            counts = result_counts(repo, res.run_id)
            vcounts = result_counts(repo, res.variant_run_id) if res.variant_run_id else None
    except PageBlockedError as e:
        # 진행 불가 페이지: 돌리지 않음. 이탈로 세지 않고 상태만 알림 (실행 거부가 아니므로 종료 코드 0)
        if args.json:
            print(_dump({"status": e.status, "page_id": e.page_id, "role": e.label, "reason": e.reason}))
        else:
            print(f"시뮬레이션을 돌리지 않음 (blocked): {e}")
        return 0
    except (ParamsTBDError, FactsValidationError, HarnessUnavailableError, PipelineError, StoreError,
            FileNotFoundError, NotImplementedError, ValueError) as e:
        print(f"실행 거부: {e}", file=sys.stderr)
        return 1
    if args.json:
        out = {"run_id": res.run_id, "experiment_id": res.experiment_id, "page_id": res.page_id,
               "pool_version": res.pool_version, "n_bots": res.n_bots, "n_in_target": res.n_in_target,
               "n_events": counts["events"], "end_counts": res.summary["all"]["end_counts"],
               "has_placeholder": res.has_placeholder, "unscored_axes": list(res.unscored_axes),
               "warnings": list(res.warnings)}
        if res.variant_run_id:
            out.update(variant_run_id=res.variant_run_id, variant_page_id=res.variant_page_id,
                       variant_n_events=vcounts["events"],
                       variant_end_counts=res.variant_summary["all"]["end_counts"])
        print(_dump(out))
        return 0
    head = f"임시값 {len(res.placeholder_keys)}개 사용 | " if res.has_placeholder else ""
    _print_block("", res.summary, head)
    print(f"run_id {res.run_id}")
    print(f"페이지 {res.page_id} | 봇 집단 {res.pool_version} | 봇 {res.n_bots}명 (타깃 안 {res.n_in_target}명) "
          f"| 이벤트 {counts['events']}개")
    if res.variant_run_id:
        print(f"변형 run_id {res.variant_run_id} (페이지 {res.variant_page_id}, 이벤트 {vcounts['events']}개) "
              f"| experiment_id {res.experiment_id}")
        _print_block("변형 ", res.variant_summary)
    if res.unscored_axes:
        print(f"미채점 축: {', '.join(res.unscored_axes)}")
    for wmsg in res.warnings:
        print(f"경고: {wmsg}")
    return 0


# ---------------------------------------------------------------- app (Streamlit 화면)

def register_app(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("app", help="마케터 화면 열기 (패키지 안 pipo/app/streamlit_app.py를 streamlit run)")
    p.add_argument("--port", type=int, default=8501, help="기본 8501")
    p.add_argument("--headless", action="store_true", help="브라우저를 자동으로 열지 않음")
    p.set_defaults(func=cmd_app)


def cmd_app(args: argparse.Namespace) -> int:
    import importlib.util
    import subprocess
    if importlib.util.find_spec("streamlit") is None:
        print('streamlit이 설치되어 있지 않음 -> python -I -m pip install "streamlit>=1.67"', file=sys.stderr)
        return 1
    from pipo.app import script_path
    script = script_path()  # 패키지 안 화면 파일 (설치본·저장소 공통)
    if not script.is_file():
        print(f"화면 파일이 없음: {script.as_posix()}", file=sys.stderr)
        return 1
    cmd = [sys.executable, "-I", "-X", "utf8", "-m", "streamlit", "run", str(script),
           "--server.port", str(args.port), "--theme.primaryColor", "#c6f24a"]
    if args.headless:
        cmd += ["--server.headless", "true"]
    try:
        # 현재 폴더 그대로 (화면은 저장소면 PIPO 폴더, 설치본이면 현재 폴더 기준으로 fixtures/를 찾음)
        return subprocess.call(cmd)
    except KeyboardInterrupt:
        return 0


# ---------------------------------------------------------------- setup / doctor (처음 설치)

def register_setup(sub: argparse._SubParsersAction) -> None:
    from pipo.paths import default_pool_dir
    from pipo.setup_check import POOL_EXAMPLE
    p = sub.add_parser("setup", help="처음 준비: DB 만들기 + 봇 파일 넣기 + Chromium 확인 (여러 번 돌려도 됨)")
    p.add_argument("--pool", help="이미 만든(받은) 봇 집단 parquet 경로 (예: data/incoming/bibo_botpool_v0.9.parquet)")
    p.add_argument("--source", help="Nemotron-Personas-Korea Extended판 원본 parquet 파일 또는 폴더. 봇 파일을 만들고 이어서 넣음 (내려받지 않음)")
    p.add_argument("--version", dest="pool_version", help="봇 집단 버전. 파일 이름이 bibo_botpool_<버전>.parquet이면 생략")
    p.add_argument("--spec", help=f"채점 명세 이름. 생략하면 bot_metadata_spec_<버전>. 예: {POOL_EXAMPLE}")
    p.add_argument("--pool-dir", default=default_pool_dir().as_posix(), help="검사한 봇 파일을 둘 폴더")
    db_default, db_help = _db_default_help()
    p.add_argument("--db", default=db_default, help=db_help)
    p.set_defaults(func=cmd_setup)
    d = sub.add_parser("doctor", help="점검: Python, 패키지, DB, 봇 집단, Chromium을 한 줄씩 (안 된 것이 있으면 종료 코드 1)")
    d.add_argument("--db", default=db_default, help=db_help)
    d.set_defaults(func=cmd_doctor)


def cmd_setup(args: argparse.Namespace) -> int:
    from pipo import pool, setup_check as S
    ok = True
    existed = Path(args.db).is_file()
    try:
        with open_store(args.db) as repo:                      # db init과 같은 동작
            pools = repo.list_pools()
    except (StoreError, NotImplementedError) as e:
        print(f"안 됨  DB: {e}", file=sys.stderr)
        return 1
    print(f"{'이미 됨' if existed else '됨'}  DB: {_posix(args.db)}")
    if args.pool and args.source:
        print("안 됨  봇 집단: --pool(이미 만든 봇 파일)과 --source(원본) 가운데 하나만 주세요", file=sys.stderr)
        ok = False
    elif args.pool or args.source:
        try:
            print(S.setup_pool(args.db, args.pool, args.pool_dir, args.pool_version, args.spec) if args.pool
                  else S.setup_source(args.db, args.source, args.pool_dir, args.pool_version))
        except (S.SetupError, pool.PoolError, StoreError, FileNotFoundError, OSError) as e:
            print(f"안 됨  봇 집단: {e}", file=sys.stderr)
            ok = False
    elif pools:
        print("이미 됨  봇 집단: " + ", ".join(f"{m['pool_version']} ({int(m['row_count']):,}명)" for m in pools))
    else:
        print("안 됨  봇 집단: 들어 있는 봇 집단이 없고 --pool도 --source도 없음", file=sys.stderr)
        print(f"      -> {S.POOL_WAYS}", file=sys.stderr)
        ok = False
    chromium = S.check_chromium()                              # 확인만. 내려받지 않음
    print(chromium.line().replace("됨  ", "이미 됨  ", 1) if chromium.ok else chromium.line(),
          file=sys.stdout if chromium.ok else sys.stderr)
    ok = ok and chromium.ok
    if ok:
        print(f"준비 끝. 다음: {S.APP_CMD}")
        return 0
    print("위의 '안 됨'을 고친 뒤 이 명령을 다시 돌리세요 (이미 된 단계는 넘어갑니다).", file=sys.stderr)
    return 1


def cmd_doctor(args: argparse.Namespace) -> int:
    from pipo import setup_check as S
    checks = S.doctor(args.db)
    for c in checks:
        print(c.line())
    if all(c.ok for c in checks):
        print(f"모두 됨. 화면 열기: {S.APP_CMD}")
        return 0
    return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pipo", description="PIPO 명령행 (엔진 v0)")
    sub = parser.add_subparsers(dest="command", metavar="<명령>")
    register_simulate(sub)
    register_db(sub)
    register_pool(sub)
    register_run(sub)
    register_app(sub)
    register_setup(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help(sys.stderr)
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
