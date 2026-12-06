"""봇 집단 파일 내보내기·설치 (schemas/bot_pool_v1.md).

- export: 채점 결과 jsonl + 페르소나 parquet -> bibo_botpool_<pool_version>.parquet + .manifest.json
  서술 원문·이름·주소·근거 문장·OCEAN 원점수는 읽지도 쓰지도 않음 (허용 열 목록으로만 만듦)
- import: 세그먼트 담당이 만든 봇 집단 parquet(봇 메타데이터 명세서 v0.8 9절 형식) -> 값 검사·정렬·형 맞춤
  -> bibo_botpool_<pool_version>.parquet + .manifest.json (manifest는 받는 쪽에서 만듦)
- install: manifest의 sha256 확인 -> 다르면 거부 -> 저장소(Repository)에 적재
- fetch: 네트워크 다운로드는 자리만 둠 (사용자 확인 전에는 내려받지 않음). 로컬 파일만 복사

사용 (PIPO 폴더에서):
    python -I -X utf8 -m pipo.pool export --traits <jsonl> --personas <parquet> --out data/pool --version <v>
    python -I -X utf8 -m pipo.pool import --parquet <팀원 parquet> --version v0.8 --spec bot_metadata_spec_v0.8 --install
    python -I -X utf8 -m pipo.pool install --manifest data/pool/<...>.manifest.json --db data/pipo.duckdb
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import pyarrow as pa
import pyarrow.parquet as pq

from pipo.store.repository import AXES, UNSCORED_LEVEL, Repository

FORMAT = "bibo_botpool"
FORMAT_VERSION = "v1"
LEVELS = range(1, 6)
INT_LEVELS = range(1, 6)  # 2026-11-30 봇 집단 v0.8부터 1~5 전부 (엔진은 1·3·5 기준값 사이를 보간)

REQUIRED_COLUMNS = ("persona_uuid", "age", "sex", "province")
OPTIONAL_PROFILE = ("age_group", "occupation", "occupation_group", "income_bracket", "economic_status", "family_type",
                    "marital_status", "row_idx")
# 페르소나 parquet 열 -> 봇 집단 열 (신상 구간만. 여기 없는 열은 읽지 않음)
PROFILE_SOURCE = {
    "occupation_group": "occupation_group",
    "income_bracket": "income_bracket",
    "economic_activity_status": "economic_status",
    "family_type": "family_type",
}
_INT_COL = re.compile(r"^INT_[A-Za-z0-9_]+$")
_UUID = re.compile(r"^[0-9a-f]{32}$")
_FORBIDDEN_HINT = re.compile(r"persona|name|street|address|postcode|unit|city|district|evidence|ocean|"
                             r"openness|conscientiousness|extraversion|agreeableness|neuroticism|cultural|"
                             r"skills|career|hobbies", re.I)


class PoolError(ValueError):
    """봇 집단 파일 형식 오류."""


class PoolIntegrityError(PoolError):
    """sha256·행 수가 manifest와 다름 -> 설치 거부."""


def allowed_column(name: str) -> bool:
    if name in REQUIRED_COLUMNS or name in OPTIONAL_PROFILE or name == "INT_status":
        return True
    for ax in AXES:
        if name in (ax, f"{ax}_status", f"{ax}_rules"):
            return True
    return bool(_INT_COL.match(name))


def check_pool_schema(schema: pa.Schema) -> None:
    """허용 열만 있는지, 필수 열이 다 있는지. 서술·식별 필드가 섞이면 거부."""
    names = schema.names
    bad = [n for n in names if not allowed_column(n)]
    if bad:
        hint = [n for n in bad if _FORBIDDEN_HINT.search(n)]
        raise PoolError(f"봇 집단 파일에 허용하지 않는 열: {bad}" + (f" (서술·식별 필드로 보임: {hint})" if hint else ""))
    missing = [n for n in REQUIRED_COLUMNS if n not in names]
    missing += [f"{ax}{suf}" for ax in AXES for suf in ("", "_status") if f"{ax}{suf}" not in names]
    if "INT_status" not in names:
        missing.append("INT_status")
    if missing:
        raise PoolError(f"봇 집단 파일에 필수 열이 없음: {missing}")


def sha256_file(path: str | Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def pool_file_names(pool_version: str) -> tuple[str, str]:
    if not re.match(r"^[A-Za-z0-9._-]+$", pool_version):
        raise PoolError(f"pool_version에는 영문·숫자·. _ -만: {pool_version!r}")
    base = f"bibo_botpool_{pool_version}"
    return f"{base}.parquet", f"{base}.manifest.json"


def _utc_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------- export

def read_scores(traits_path: str | Path) -> tuple[dict[str, dict], set[str]]:
    """jsonl -> {uuid: {"levels": {ax: lv}, "rules": {ax: [...]}, "ints": {topic: lv}, "row_idx": int|None}}."""
    out: dict[str, dict] = {}
    versions: set[str] = set()
    with open(traits_path, encoding="utf-8") as f:
        for no, line in enumerate(f, 1):
            if not line.strip():
                continue
            r = json.loads(line)
            uid = str(r["persona_uuid"])
            ax = str(r["axis_id"])
            lv = int(r["final_level"])
            rec = out.setdefault(uid, {"levels": {}, "rules": {}, "ints": {}, "row_idx": r.get("row_idx")})
            if r.get("rulebook_version"):
                versions.add(str(r["rulebook_version"]))
            if ax in AXES:
                if lv not in LEVELS:
                    raise PoolError(f"{traits_path}:{no} final_level이 1~5 밖: {uid} {ax} {lv}")
                if ax in rec["levels"]:
                    raise PoolError(f"{traits_path}:{no} 같은 축이 두 번: {uid} {ax}")
                rec["levels"][ax] = lv
                rec["rules"][ax] = [str(x) for x in (r.get("matched_rules") or [])]
            elif ax.startswith("INT_"):
                if not _INT_COL.match(ax) or lv not in INT_LEVELS:
                    raise PoolError(f"{traits_path}:{no} INT 축 이름·단계가 잘못됨: {ax} {lv}")
                rec["ints"][ax[len("INT_"):]] = lv
            else:
                raise PoolError(f"{traits_path}:{no} 모르는 축: {ax}")
    return out, versions


def build_pool_table(scores: Mapping[str, dict], personas_path: str | Path) -> pa.Table:
    """채점된 사람만, persona_uuid 순. 신상은 허용 열만 읽음."""
    src_names = pq.read_schema(personas_path).names
    want = ["uuid", "age", "sex", "region"] + [c for c in ("row_idx", *PROFILE_SOURCE) if c in src_names]
    for c in ("uuid", "age", "sex", "region"):
        if c not in src_names:
            raise PoolError(f"페르소나 파일에 {c} 열이 없음: {personas_path}")
    prof = pq.read_table(personas_path, columns=want).to_pylist()
    by_uuid = {}
    for p in prof:
        uid = str(p["uuid"])
        if uid in by_uuid:
            raise PoolError(f"페르소나 파일에 uuid 중복: {uid}")
        by_uuid[uid] = p
    missing = sorted(set(scores) - set(by_uuid))
    if missing:
        raise PoolError(f"채점 결과에 있는데 페르소나 파일에 없는 uuid {len(missing)}개 (예: {missing[:3]})")

    uids = sorted(scores)
    topics = sorted({t for s in scores.values() for t in s["ints"]})
    cols: dict[str, list] = {c: [] for c in ("persona_uuid", "age", "sex", "province", "age_group")}
    present_opt = [PROFILE_SOURCE[c] for c in PROFILE_SOURCE if c in src_names]
    for c in present_opt:
        cols[c] = []
    for ax in AXES:
        cols[ax], cols[f"{ax}_status"], cols[f"{ax}_rules"] = [], [], []
    for t in topics:
        cols[f"INT_{t}"] = []
    cols["INT_status"] = []
    cols["row_idx"] = []

    for uid in uids:
        if not _UUID.match(uid):
            raise PoolError(f"persona_uuid가 32자 hex가 아님: {uid!r}")
        p, s = by_uuid[uid], scores[uid]
        age = int(p["age"])
        if age < 19:
            raise PoolError(f"19세 미만: {uid} {age}")
        cols["persona_uuid"].append(uid)
        cols["age"].append(age)
        cols["sex"].append(str(p["sex"]))
        cols["province"].append(str(p["region"]))
        cols["age_group"].append(f"{age // 10 * 10}대")
        for c in PROFILE_SOURCE:
            if c in src_names:
                v = p.get(c)
                cols[PROFILE_SOURCE[c]].append(None if v is None else str(v))
        for ax in AXES:
            scored = ax in s["levels"]
            cols[ax].append(s["levels"][ax] if scored else UNSCORED_LEVEL)
            cols[f"{ax}_status"].append("scored" if scored else "unscored")
            rules = s["rules"].get(ax) or []
            cols[f"{ax}_rules"].append(";".join(rules) if rules else None)
        for t in topics:
            cols[f"INT_{t}"].append(s["ints"].get(t))
        cols["INT_status"].append("scored" if s["ints"] else "unscored")
        ri = p.get("row_idx", s.get("row_idx"))
        cols["row_idx"].append(None if ri is None else int(ri))

    def typ(name: str) -> pa.DataType:
        if name == "age":
            return pa.int16()
        if name in AXES or (name.startswith("INT_") and name != "INT_status"):
            return pa.int8()
        if name == "row_idx":
            return pa.int32()
        return pa.string()

    order = ["persona_uuid", "age", "sex", "province", "age_group", *present_opt,
             *AXES, *(f"{a}_status" for a in AXES), *(f"INT_{t}" for t in topics), "INT_status",
             *(f"{a}_rules" for a in AXES), "row_idx"]
    table = pa.table({c: pa.array(cols[c], typ(c)) for c in order})
    check_pool_schema(table.schema)
    return table


def export_pool(traits_path: str | Path, personas_path: str | Path, out_dir: str | Path, pool_version: str, *,
                rulebook_path: str | Path | None = None, source: Mapping[str, Any] | None = None,
                created_at: str | None = None, license_info: Mapping[str, Any] | None = None,
                trace_level: str = "rule_only") -> dict[str, Any]:
    """봇 집단 파일 두 개를 쓰고 manifest dict를 돌려준다. 같은 입력이면 parquet 바이트가 같다."""
    pq_name, mf_name = pool_file_names(pool_version)
    scores, versions = read_scores(traits_path)
    if not scores:
        raise PoolError(f"채점 결과가 비어 있음: {traits_path}")
    table = build_pool_table(scores, personas_path)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pq_path = out / pq_name
    pq.write_table(table.replace_schema_metadata(None), pq_path, compression="zstd", version="2.6")
    rb: dict[str, Any] = {"version": ",".join(sorted(versions)) if versions else None,
                          "file": None, "sha256": None}
    if rulebook_path is not None:
        rb["file"] = Path(rulebook_path).as_posix()
        rb["sha256"] = sha256_file(rulebook_path)
    axes = {ax: ("scored" if any(ax in s["levels"] for s in scores.values()) else "unscored") for ax in AXES}
    manifest = {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "pool_version": pool_version,
        "created_at": created_at or _utc_iso(),
        "rows": table.num_rows,
        "parquet_file": pq_name,
        "parquet_sha256": sha256_file(pq_path),
        "rulebook": rb,
        "axes": axes,
        "topics": sorted({t for s in scores.values() for t in s["ints"]}),
        "source": dict(source) if source else {"dataset": None, "revision": None, "row_range": None,
                                               "sampling": None},
        "trace_level": trace_level,
        "license": dict(license_info) if license_info else {"status": "TBD",
                                                            "notice": "공개 배포 전 원본 라이선스 확인 필요"},
    }
    (out / mf_name).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest["_paths"] = {"parquet": str(pq_path), "manifest": str(out / mf_name)}
    return manifest


# ---------------------------------------------------------------- import (팀원이 만든 parquet)

_STATUS = ("scored", "unscored")


def check_pool_values(table: pa.Table) -> dict[str, Any]:
    """봇 집단 표의 값 검사. 통과하면 요약(dict), 아니면 PoolError."""
    import pyarrow.compute as pc
    n = table.num_rows
    if n == 0:
        raise PoolError("봇 집단 파일이 비어 있음")
    uid = table["persona_uuid"]
    if uid.null_count:
        raise PoolError(f"persona_uuid 빈 값 {uid.null_count}개")
    bad_uid = n - pc.sum(pc.match_substring_regex(uid, r"^[0-9a-f]{32}$").cast(pa.int64())).as_py()
    if bad_uid:
        raise PoolError(f"persona_uuid가 32자 소문자 hex가 아닌 행 {bad_uid}개")
    distinct = pc.count_distinct(uid).as_py()
    if distinct != n:
        raise PoolError(f"persona_uuid 중복 {n - distinct}개")
    for c in REQUIRED_COLUMNS:
        if table[c].null_count:
            raise PoolError(f"{c} 빈 값 {table[c].null_count}개")
    age_min, age_max = pc.min(table["age"]).as_py(), pc.max(table["age"]).as_py()
    if age_min < 19:
        raise PoolError(f"19세 미만 있음 (최소 {age_min})")

    def check_levels(col: str, allowed_null: bool) -> None:
        a = table[col]
        if a.null_count and not allowed_null:
            raise PoolError(f"{col} 빈 값 {a.null_count}개 (채점 안 된 축은 3 + {col}_status = unscored)")
        lo, hi = pc.min(a).as_py(), pc.max(a).as_py()
        if lo is not None and (lo < 1 or hi > 5):
            raise PoolError(f"{col} 값이 1~5 밖: {lo}~{hi}")

    def statuses(col: str) -> set:
        vals = set(pc.unique(table[col]).to_pylist())
        if not vals <= set(_STATUS):
            raise PoolError(f"{col} 값이 scored/unscored가 아님: {sorted(map(str, vals - set(_STATUS)))}")
        return vals

    axes = {}
    for ax in AXES:
        check_levels(ax, allowed_null=False)
        axes[ax] = "scored" if "scored" in statuses(f"{ax}_status") else "unscored"
    topics = sorted(c[len("INT_"):] for c in table.schema.names if _INT_COL.match(c) and c != "INT_status")
    for t in topics:
        check_levels(f"INT_{t}", allowed_null=True)
    statuses("INT_status")
    return {"rows": n, "axes": axes, "topics": topics, "age_range": [age_min, age_max]}


def normalize_pool_table(table: pa.Table) -> pa.Table:
    """형 맞춤(age int16, 단계 int8, row_idx int32, 나머지 string)과 uuid 정렬. 열 순서는 형식 문서 순."""
    check_pool_schema(table.schema)

    def typ(name: str) -> pa.DataType:
        if name == "age":
            return pa.int16()
        if name in AXES or (_INT_COL.match(name) and name != "INT_status"):
            return pa.int8()
        if name == "row_idx":
            return pa.int32()
        return pa.string()

    names = table.schema.names
    topics = sorted(c for c in names if _INT_COL.match(c) and c != "INT_status")
    order = [c for c in ("persona_uuid", "age", "sex", "province", *OPTIONAL_PROFILE[:-1]) if c in names]
    order += [*AXES, *(f"{a}_status" for a in AXES), *topics, "INT_status"]
    order += [c for c in (*(f"{a}_rules" for a in AXES), "row_idx") if c in names]
    t = pa.table({c: table[c].cast(typ(c)) for c in order})
    return t.sort_by("persona_uuid").combine_chunks()


def import_pool(parquet_path: str | Path, out_dir: str | Path, pool_version: str, *,
                spec: str | None = None, spec_path: str | Path | None = None,
                source: Mapping[str, Any] | None = None, created_at: str | None = None,
                license_info: Mapping[str, Any] | None = None, trace_level: str = "none") -> dict[str, Any]:
    """세그먼트 담당이 만든 봇 집단 parquet -> 검사 -> 이름 규칙대로 parquet + manifest.

    채점은 하지 않고 형식만 맞춘다 (열 이름은 이미 bot_pool_v1.md 형식이어야 함). 같은 입력이면 parquet 바이트가 같다.
    """
    pq_name, mf_name = pool_file_names(pool_version)
    table = normalize_pool_table(pq.read_table(parquet_path))
    summary = check_pool_values(table)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pq_path = out / pq_name
    if pq_path.resolve() == Path(parquet_path).resolve():
        raise PoolError("입력 파일과 출력 파일이 같음 -> 다른 폴더나 다른 pool_version으로")
    pq.write_table(table.replace_schema_metadata(None), pq_path, compression="zstd", version="2.6")
    rb: dict[str, Any] = {"version": spec, "file": None, "sha256": None}
    if spec_path is not None:
        rb["file"] = Path(spec_path).name
        rb["sha256"] = sha256_file(spec_path)
    manifest = {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "pool_version": pool_version,
        "created_at": created_at or _utc_iso(),
        "rows": summary["rows"],
        "parquet_file": pq_name,
        "parquet_sha256": sha256_file(pq_path),
        "rulebook": rb,
        "axes": summary["axes"],
        "topics": summary["topics"],
        "source": dict(source) if source else {"dataset": None, "revision": None, "row_range": None,
                                               "sampling": None},
        "imported_from": {"file": Path(parquet_path).name, "sha256": sha256_file(parquet_path)},
        "trace_level": trace_level,
        "license": dict(license_info) if license_info else {"status": "TBD",
                                                            "notice": "공개 배포 전 원본 라이선스 확인 필요"},
    }
    (out / mf_name).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest["_paths"] = {"parquet": str(pq_path), "manifest": str(out / mf_name)}
    manifest["_summary"] = summary
    return manifest


# ---------------------------------------------------------------- install

def read_manifest(manifest_path: str | Path) -> dict[str, Any]:
    m = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    if m.get("format") != FORMAT or m.get("format_version") != FORMAT_VERSION:
        raise PoolError(f"봇 집단 manifest 형식이 아님: format={m.get('format')!r} "
                        f"format_version={m.get('format_version')!r}")
    for k in ("pool_version", "parquet_file", "parquet_sha256", "rows"):
        if m.get(k) in (None, ""):
            raise PoolError(f"manifest에 {k}가 없음")
    return m


def verify_pool(manifest_path: str | Path, parquet_path: str | Path | None = None) -> tuple[dict, Path]:
    """sha256·열·행 수 확인. 통과하면 (manifest, parquet 경로)."""
    m = read_manifest(manifest_path)
    pqp = Path(parquet_path) if parquet_path else Path(manifest_path).parent / m["parquet_file"]
    if not pqp.is_file():
        raise PoolError(f"봇 집단 parquet가 없음: {pqp}")
    got = sha256_file(pqp)
    if got != str(m["parquet_sha256"]).lower():
        raise PoolIntegrityError(f"sha256 불일치 -> 설치 거부: 파일 {got}, manifest {m['parquet_sha256']}")
    pf = pq.ParquetFile(pqp)
    check_pool_schema(pf.schema_arrow)
    if pf.metadata.num_rows != int(m["rows"]):
        raise PoolIntegrityError(f"행 수 불일치: 파일 {pf.metadata.num_rows}, manifest {m['rows']}")
    return m, pqp


def install(repo: Repository, manifest_path: str | Path, *, parquet_path: str | Path | None = None,
            replace: bool = False) -> dict[str, Any]:
    m, pqp = verify_pool(manifest_path, parquet_path)
    n = repo.install_pool(pqp, m, replace=replace)
    return {"pool_version": m["pool_version"], "rows": n, "parquet": str(pqp), "sha256": m["parquet_sha256"]}


# ---------------------------------------------------------------- fetch (다운로드 자리)

def fetch(source: str | Path, dest_dir: str | Path) -> Path:
    """봇 집단 파일을 dest_dir로 가져와 manifest 경로를 돌려준다.

    지금은 로컬 manifest 경로만 받는다 (parquet도 같은 폴더에서 복사 후 sha256 확인).
    http(s) 내려받기는 파일명·크기를 사용자에게 확인받는 절차를 만든 뒤에 구현한다.
    """
    s = str(source)
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", s) and not s.startswith("file://"):
        raise NotImplementedError("네트워크 다운로드는 아직 하지 않음 (사용자 확인 필요). 로컬 manifest 경로를 주세요")
    if s.startswith("file://"):
        s = s[len("file://"):]
    m, pqp = verify_pool(s)
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    out_pq = dest / m["parquet_file"]
    out_mf = dest / Path(s).name
    if out_pq.resolve() != pqp.resolve():
        shutil.copyfile(pqp, out_pq)
    if out_mf.resolve() != Path(s).resolve():
        shutil.copyfile(s, out_mf)
    verify_pool(out_mf)
    return out_mf


# ---------------------------------------------------------------- 명령줄

def main(argv: Sequence[str] | None = None) -> int:
    from pipo.paths import default_db_path, default_pool_dir
    ap = argparse.ArgumentParser(prog="python -m pipo.pool", description="봇 집단 파일 내보내기·가져오기·설치")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("--traits", required=True)
    e.add_argument("--personas", required=True)
    e.add_argument("--out", default=default_pool_dir().as_posix())
    e.add_argument("--version", required=True, dest="pool_version")
    e.add_argument("--rulebook")
    e.add_argument("--source-json", help="manifest source 칸 (JSON 문자열)")
    m_ = sub.add_parser("import", help="세그먼트 담당이 만든 봇 집단 parquet -> 검사 -> parquet + manifest")
    m_.add_argument("--parquet", required=True)
    m_.add_argument("--out", default=default_pool_dir().as_posix())
    m_.add_argument("--version", required=True, dest="pool_version")
    m_.add_argument("--spec", help="채점 규칙 문서 버전 (manifest rulebook.version), 예: bot_metadata_spec_v0.8")
    m_.add_argument("--spec-file", help="채점 규칙 문서 파일 (sha256을 manifest에 기록)")
    m_.add_argument("--source-json", help="manifest source 칸 (JSON 문자열)")
    m_.add_argument("--install", action="store_true", help="만든 뒤 바로 --db에 적재")
    m_.add_argument("--db", default=default_db_path().as_posix())
    b = sub.add_parser("build", help="원본(Nemotron-Personas-Korea Extended) -> 채점 -> parquet + manifest (pipo.pool_build)")
    b.add_argument("--source", required=True, help="받아 둔 Extended판 원본 parquet 파일 또는 그 폴더 (내려받지 않음)")
    b.add_argument("--out", default=default_pool_dir().as_posix(), help="만든 파일을 둘 폴더")
    b.add_argument("--version", dest="pool_version", help="봇 집단 버전. 생략하면 채점 명세서의 규칙 버전")
    b.add_argument("--replace", action="store_true", help="같은 이름의 파일이 있으면 덮어씀")
    b.add_argument("--install", action="store_true", help="만든 뒤 바로 --db에 적재")
    b.add_argument("--db", default=default_db_path().as_posix())
    i = sub.add_parser("install")
    i.add_argument("--manifest", required=True)
    i.add_argument("--parquet")
    i.add_argument("--db", default=default_db_path().as_posix())
    i.add_argument("--replace", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "export":
        m = export_pool(a.traits, a.personas, a.out, a.pool_version, rulebook_path=a.rulebook,
                        source=json.loads(a.source_json) if a.source_json else None)
        print(json.dumps({"rows": m["rows"], "sha256": m["parquet_sha256"], **m["_paths"]}, ensure_ascii=False))
        return 0
    if a.cmd == "build":
        from pipo import pool_build
        m = pool_build.build(a.source, a.out, a.pool_version, replace=a.replace)
        print(json.dumps({"rows": m["rows"], "sha256": m["parquet_sha256"], "pool_version": m["pool_version"],
                          "source": m["source"]["files"], **m["_paths"]}, ensure_ascii=False))
        if not a.install:
            return 0
        a.manifest, a.parquet = m["_paths"]["manifest"], None
    if a.cmd == "import":
        m = import_pool(a.parquet, a.out, a.pool_version, spec=a.spec, spec_path=a.spec_file,
                        source=json.loads(a.source_json) if a.source_json else None)
        print(json.dumps({"rows": m["rows"], "sha256": m["parquet_sha256"], "topics": m["topics"],
                          "axes": m["axes"], **m["_paths"]}, ensure_ascii=False))
        if not a.install:
            return 0
        a.manifest, a.parquet, a.replace = m["_paths"]["manifest"], None, False
    from pipo.store import open_store
    repo = open_store(a.db)
    try:
        info = install(repo, a.manifest, parquet_path=a.parquet, replace=a.replace)
    finally:
        repo.close()
    print(json.dumps(info, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
