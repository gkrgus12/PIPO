"""DuckDB 구현 (설치형 로컬 DB).

- SQL은 표준만. DuckDB 전용은 `install_pool`의 `read_parquet` 한 곳과, Arrow 표를 이름으로 등록하는
  `_insert_arrow`(Python API `register`) 뿐. PostgreSQL 구현은 이 둘만 COPY 등으로 바꾸면 됨
- 매개변수 자리표시는 `?` (PostgreSQL 드라이버는 `%s` 또는 `$1`)
- 시각은 UTC (TIMESTAMP 열에 시간대 없는 UTC 값을 넣고, 읽을 때 ISO 문자열 + "Z")
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import duckdb
import pyarrow as pa

from pipo.resources import package_path
from pipo.store.repository import (
    AXES,
    EVENT_KEY_TO_COLUMN,
    EVENT_OPTIONAL_KEYS,
    RUN_FIELDS,
    UNSCORED_LEVEL,
    StoreError,
)

SCHEMA_VERSION = "v1"
SCHEMA_PATH = package_path("sql/schema.sql")  # 패키지 데이터 (importlib.resources). 저장소 sql/는 옮겨 감
_INT_COL = re.compile(r"^INT_[A-Za-z0-9_]+$")
_PROFILE_OPTIONAL = ("occupation", "occupation_group", "income_bracket", "economic_status", "family_type",
                     "marital_status")
POOL_TABLES = ("persona_profile", "persona_trait_wide", "persona_interest", "persona_trait_rule")


# ---------------------------------------------------------------- 도움 함수

def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _to_utc(value: Any) -> datetime | None:
    """datetime 또는 ISO 문자열 -> 시간대 없는 UTC datetime."""
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not isinstance(value, datetime):
        raise StoreError(f"시각 값이 아님: {value!r}")
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.isoformat() + "Z"


def _dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def split_sql(text: str) -> list[str]:
    """schema.sql을 문장으로 나눈다 (`--` 주석 줄 제거 후 세미콜론 기준)."""
    lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


# ---------------------------------------------------------------- 구현

class DuckDBStore:
    """`pipo.store.Repository` 구현."""

    backend = "duckdb"

    def __init__(self, path: str | Path = ":memory:", *, schema_path: str | Path | None = None) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.schema_path = Path(schema_path) if schema_path else SCHEMA_PATH
        self.con = duckdb.connect(self.path)
        self.init_schema()

    # ---- 준비 ----
    def init_schema(self) -> None:
        if not self.schema_path.is_file():
            raise StoreError(f"스키마 파일이 없음: {self.schema_path}")
        stmts = split_sql(self.schema_path.read_text(encoding="utf-8"))
        for stmt in stmts:      # CREATE ... IF NOT EXISTS + 옛 DB 칸 맞추기 (ALTER ... ADD COLUMN IF NOT EXISTS)
            self.con.execute(stmt)
        if self._drop_pool_primary_keys(stmts):
            for stmt in stmts:  # 다시 만든 표의 색인
                self.con.execute(stmt)
        row = self.con.execute("SELECT meta_value FROM schema_meta WHERE meta_key = 'schema_version'").fetchone()
        if row is None:
            self.con.execute("INSERT INTO schema_meta (meta_key, meta_value) VALUES ('schema_version', ?)",
                             [SCHEMA_VERSION])
        elif row[0] != SCHEMA_VERSION:
            raise StoreError(f"DB 스키마 버전이 다름: {row[0]} (코드 {SCHEMA_VERSION})")

    def _drop_pool_primary_keys(self, stmts: Sequence[str]) -> list[str]:
        """옛 DB의 persona_* 표에 PRIMARY KEY가 있으면 PK 없는 새 정의로 옮겨 담는다 (내용 그대로).

        PK 색인이 100만 행에서 DB를 1.7GB로 키움 (schema.sql 머리말). 표준 SQL + information_schema만 씀.
        옮긴 표 이름 목록을 돌려준다.
        """
        marks = ", ".join("?" for _ in POOL_TABLES)
        has_pk = [r[0] for r in self.con.execute(
            "SELECT DISTINCT table_name FROM information_schema.table_constraints "
            f"WHERE constraint_type = 'PRIMARY KEY' AND table_name IN ({marks}) ORDER BY table_name",
            list(POOL_TABLES)).fetchall()]
        if not has_pk:
            return []
        create = {}
        for s in stmts:
            m = re.match(r"CREATE TABLE IF NOT EXISTS (\w+)", s)
            if m:
                create[m.group(1)] = s
        index_on = {}
        for s in stmts:
            m = re.match(r"CREATE INDEX IF NOT EXISTS (\w+) ON (\w+)", s)
            if m:
                index_on.setdefault(m.group(2), []).append(m.group(1))
        self._begin()
        try:
            for t in has_pk:
                cols = ", ".join(r[0] for r in self.con.execute(
                    "SELECT column_name FROM information_schema.columns WHERE table_name = ? "
                    "ORDER BY ordinal_position", [t]).fetchall())
                tmp = f"_pipo_mig_{t}"
                self.con.execute(f"CREATE TEMP TABLE {tmp} AS SELECT {cols} FROM {t}")
                for ix in index_on.get(t, []):
                    self.con.execute(f"DROP INDEX IF EXISTS {ix}")
                self.con.execute(f"DROP TABLE {t}")
                self.con.execute(create[t])
                self.con.execute(f"INSERT INTO {t} ({cols}) SELECT {cols} FROM {tmp}")
                self.con.execute(f"DROP TABLE {tmp}")
            self._commit()
        except Exception:
            self._rollback()
            raise
        return has_pk

    def close(self) -> None:
        self.con.close()

    def __enter__(self) -> "DuckDBStore":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # ---- 트랜잭션 ----
    def _begin(self) -> None:
        self.con.execute("BEGIN TRANSACTION")

    def _commit(self) -> None:
        self.con.execute("COMMIT")

    def _rollback(self) -> None:
        try:
            self.con.execute("ROLLBACK")
        except duckdb.Error:
            pass

    def _rows(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        cur = self.con.execute(sql, list(params))
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]

    def _insert_arrow(self, table: str, columns: Sequence[str], data: pa.Table) -> None:
        """Arrow 표 -> INSERT ... SELECT (한 번에). DuckDB Python API의 register를 씀."""
        view = f"_pipo_src_{uuid.uuid4().hex}"
        self.con.register(view, data)
        try:
            cols = ", ".join(columns)
            self.con.execute(f"INSERT INTO {table} ({cols}) SELECT {cols} FROM {view}")
        finally:
            self.con.unregister(view)

    # ---------------------------------------------------------------- 봇 집단
    def install_pool(self, parquet_path: str | Path, manifest: Mapping[str, Any], *,
                     replace: bool = False) -> int:
        pv = manifest.get("pool_version")
        sha = manifest.get("parquet_sha256")
        if not pv or not sha:
            raise StoreError("manifest에 pool_version·parquet_sha256이 없음")
        old = self.con.execute("SELECT parquet_sha256 FROM pool_manifest WHERE pool_version = ?", [pv]).fetchone()
        if old is not None and old[0] != sha and not replace:
            raise StoreError(f"같은 pool_version({pv})이 다른 파일(sha256 {old[0][:12]}…)로 이미 적재됨. "
                             "바꾸려면 replace=True")
        src = f"_pipo_pool_{uuid.uuid4().hex}"
        self._begin()
        try:
            # DuckDB 전용 문법은 여기 한 곳 (read_parquet)
            self.con.execute(f"CREATE TEMP TABLE {src} AS SELECT * FROM read_parquet(?)", [str(parquet_path)])
            cols = {d[0] for d in self.con.execute(f"SELECT * FROM {src} LIMIT 0").description}
            n = self._load_pool_rows(src, cols, pv)
            want = manifest.get("rows")
            if want is not None and int(want) != n:
                raise StoreError(f"행 수가 manifest와 다름: 파일 {n}, manifest {want}")
            rb = manifest.get("rulebook") or {}
            self.con.execute(
                "INSERT INTO pool_manifest (pool_version, format_version, row_count, parquet_file, parquet_sha256, "
                "rulebook_version, rulebook_sha256, axes_json, topics_json, trace_level, license_status, "
                "manifest_json, created_at, installed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [pv, manifest.get("format_version", "v1"), n, manifest.get("parquet_file") or Path(parquet_path).name,
                 sha, rb.get("version"), rb.get("sha256"), _dumps(manifest.get("axes") or {}),
                 _dumps(list(manifest.get("topics") or [])), manifest.get("trace_level"),
                 (manifest.get("license") or {}).get("status"), _dumps(dict(manifest)),
                 manifest.get("created_at"), _utcnow()])
            self.con.execute(f"DROP TABLE {src}")
            self._commit()
        except Exception:
            self._rollback()
            raise
        return n

    def _load_pool_rows(self, src: str, cols: set[str], pv: str) -> int:
        for need in ("persona_uuid", "age", "sex", "province"):
            if need not in cols:
                raise StoreError(f"봇 집단 파일에 필수 열이 없음: {need}")
        # persona_* 표에 PRIMARY KEY가 없으므로 (schema.sql 머리말) 유일성은 여기서 확인.
        # interest·rule 행은 (uuid × 열 이름)이라 uuid가 유일하면 같이 유일함
        n_null, n_dup = self.con.execute(
            f"SELECT COUNT(*) - COUNT(persona_uuid), COUNT(persona_uuid) - COUNT(DISTINCT persona_uuid) FROM {src}"
        ).fetchone()
        if n_null or n_dup:
            raise StoreError(f"persona_uuid가 비었거나 중복: 빈 값 {n_null}개, 중복 {n_dup}개")
        for t in ("persona_profile", "persona_trait_wide", "persona_interest", "persona_trait_rule", "pool_manifest"):
            self.con.execute(f"DELETE FROM {t} WHERE pool_version = ?", [pv])

        def opt(c: str) -> str:
            return _quote(c) if c in cols else "CAST(NULL AS TEXT)"

        age_group = (_quote("age_group") if "age_group" in cols else
                     "CAST(CAST(FLOOR(age / 10.0) * 10 AS INTEGER) AS TEXT) || '대'")
        row_idx = "CAST(row_idx AS INTEGER)" if "row_idx" in cols else "CAST(NULL AS INTEGER)"
        self.con.execute(
            "INSERT INTO persona_profile (pool_version, persona_uuid, age, sex, province, age_group, "
            + ", ".join(_PROFILE_OPTIONAL) + ", row_idx) "
            f"SELECT ?, persona_uuid, CAST(age AS SMALLINT), sex, province, {age_group}, "
            + ", ".join(opt(c) for c in _PROFILE_OPTIONAL) + f", {row_idx} FROM {src}", [pv])

        lv_exprs, st_exprs = [], []
        for ax in AXES:
            if ax in cols:
                lv_exprs.append(f"CAST(COALESCE({_quote(ax)}, {UNSCORED_LEVEL}) AS SMALLINT)")
                st = f"{ax}_status"
                st_exprs.append(f"COALESCE({_quote(st)}, 'scored')" if st in cols else "'scored'")
            else:
                lv_exprs.append(f"CAST({UNSCORED_LEVEL} AS SMALLINT)")
                st_exprs.append("'unscored'")
        int_status = "COALESCE(\"INT_status\", 'unscored')" if "INT_status" in cols else "'unscored'"
        lv_cols = ", ".join(a.lower() for a in AXES)
        st_cols = ", ".join(f"{a.lower()}_status" for a in AXES)
        self.con.execute(
            f"INSERT INTO persona_trait_wide (pool_version, persona_uuid, {lv_cols}, {st_cols}, int_status) "
            f"SELECT ?, persona_uuid, {', '.join(lv_exprs)}, {', '.join(st_exprs)}, {int_status} FROM {src}", [pv])

        bad_cond = " OR ".join(f"{a.lower()} < 1 OR {a.lower()} > 5" for a in AXES)
        bad_st = " OR ".join(f"{a.lower()}_status NOT IN ('scored', 'unscored')" for a in AXES)
        bad = self.con.execute(
            f"SELECT COUNT(*) FROM persona_trait_wide WHERE pool_version = ? AND ({bad_cond} OR {bad_st} "
            "OR int_status NOT IN ('scored', 'unscored'))", [pv]).fetchone()[0]
        if bad:
            raise StoreError(f"단계가 1~5 밖이거나 status 값이 잘못된 행 {bad}개")
        bad_age = self.con.execute(
            "SELECT COUNT(*) FROM persona_profile WHERE pool_version = ? AND age < 19", [pv]).fetchone()[0]
        if bad_age:
            raise StoreError(f"19세 미만 행 {bad_age}개")

        for c in sorted(cols):
            if c == "INT_status" or not c.startswith("INT_"):
                continue
            if not _INT_COL.match(c):
                raise StoreError(f"INT 열 이름이 잘못됨: {c!r}")
            self.con.execute(
                "INSERT INTO persona_interest (pool_version, persona_uuid, topic_id, level) "
                f"SELECT ?, persona_uuid, ?, CAST({_quote(c)} AS SMALLINT) FROM {src} WHERE {_quote(c)} IS NOT NULL",
                [pv, c[len("INT_"):]])
        for ax in AXES:
            rc = f"{ax}_rules"
            if rc not in cols:
                continue
            self.con.execute(
                "INSERT INTO persona_trait_rule (pool_version, persona_uuid, axis, rule_ids) "
                f"SELECT ?, persona_uuid, ?, {_quote(rc)} FROM {src} "
                f"WHERE {_quote(rc)} IS NOT NULL AND {_quote(rc)} <> ''", [pv, ax])
        return int(self.con.execute(f"SELECT COUNT(*) FROM {src}").fetchone()[0])

    def list_pools(self) -> list[dict[str, Any]]:
        rows = self._rows("SELECT pool_version, format_version, row_count, parquet_file, parquet_sha256, "
                          "rulebook_version, axes_json, topics_json, trace_level, license_status, created_at, "
                          "installed_at FROM pool_manifest ORDER BY installed_at, pool_version")
        for r in rows:
            r["axes"] = json.loads(r.pop("axes_json"))
            r["topics"] = json.loads(r.pop("topics_json"))
            r["installed_at"] = _iso(r["installed_at"])
        return rows

    def get_pool_manifest(self, pool_version: str) -> dict[str, Any] | None:
        row = self.con.execute("SELECT manifest_json FROM pool_manifest WHERE pool_version = ?",
                               [pool_version]).fetchone()
        return json.loads(row[0]) if row else None

    def latest_pool_version(self) -> str | None:
        row = self.con.execute("SELECT pool_version FROM pool_manifest "
                               "ORDER BY installed_at DESC, pool_version DESC LIMIT 1").fetchone()
        return row[0] if row else None

    def _pool(self, pool_version: str | None) -> str:
        pv = pool_version or self.latest_pool_version()
        if pv is None:
            raise StoreError("적재된 봇 집단이 없음 (python -m pipo pool install)")
        if self.con.execute("SELECT 1 FROM pool_manifest WHERE pool_version = ?", [pv]).fetchone() is None:
            raise StoreError(f"적재되지 않은 pool_version: {pv}")
        return pv

    def count_profiles(self, pool_version: str | None = None) -> int:
        pv = self._pool(pool_version)
        return int(self.con.execute("SELECT COUNT(*) FROM persona_profile WHERE pool_version = ?",
                                    [pv]).fetchone()[0])

    def candidate_counts(self, age_range: tuple[int, int], *, sigma: float, k: float,
                         pool_version: str | None = None) -> tuple[int, int]:
        lo, hi = int(age_range[0]), int(age_range[1])
        if lo > hi:
            raise StoreError(f"연령 범위가 거꾸로: {age_range}")
        pv = self._pool(pool_version)
        a_min, a_max = lo - float(k) * float(sigma), hi + float(k) * float(sigma)
        row = self.con.execute(
            "SELECT COUNT(*) FILTER (WHERE p.age >= ? AND p.age <= ?), COUNT(*) FROM persona_profile p "
            "JOIN persona_trait_wide w ON w.pool_version = p.pool_version AND w.persona_uuid = p.persona_uuid "
            "WHERE p.pool_version = ? AND p.age >= ? AND p.age <= ?", [lo, hi, pv, a_min, a_max]).fetchone()
        return int(row[0]), int(row[1]) - int(row[0])

    def candidates(self, age_range: tuple[int, int], *, sigma: float, k: float,
                   pool_version: str | None = None, topic: str | None = None,
                   sexes: Sequence[str] | None = None, provinces: Sequence[str] | None = None,
                   min_interest: int | None = None) -> list[dict[str, Any]]:
        lo, hi = int(age_range[0]), int(age_range[1])
        if lo > hi:
            raise StoreError(f"연령 범위가 거꾸로: {age_range}")
        if min_interest is not None and topic is None:
            raise StoreError("min_interest는 topic과 같이 줘야 함")
        pv = self._pool(pool_version)
        a_min, a_max = lo - float(k) * float(sigma), hi + float(k) * float(sigma)
        lv = ", ".join(f"w.{a.lower()}" for a in AXES)
        st = ", ".join(f"w.{a.lower()}_status" for a in AXES)
        where, params = "WHERE p.pool_version = ? AND p.age >= ? AND p.age <= ?", [topic, pv, a_min, a_max]
        for col, vals in (("p.sex", sexes), ("p.province", provinces)):
            if vals is not None:
                vals = sorted({str(v) for v in vals})
                if not vals:
                    return []
                where += f" AND {col} IN ({', '.join('?' for _ in vals)})"
                params += vals
        if min_interest is not None:
            where += " AND i.level >= ?"
            params.append(int(min_interest))
        cur = self.con.execute(
            f"SELECT p.persona_uuid, p.age, p.sex, p.province, p.row_idx, {lv}, {st}, w.int_status, i.level "
            "FROM persona_profile p "
            "JOIN persona_trait_wide w ON w.pool_version = p.pool_version AND w.persona_uuid = p.persona_uuid "
            "LEFT JOIN persona_interest i ON i.pool_version = p.pool_version AND i.persona_uuid = p.persona_uuid "
            f"AND i.topic_id = ? {where} "
            "ORDER BY p.persona_uuid", params)
        # 100만 행 집단에서는 후보가 수십만 명이라 행마다 하는 일을 줄임 (SMALLINT·INTEGER는 이미 int)
        n = len(AXES)
        s_lv, s_st, i_lv = slice(5, 5 + n), slice(5 + n, 5 + 2 * n), 5 + 2 * n + 1
        return [{
            "persona_uuid": r[0],
            "age": r[1],
            "sex": r[2],
            "region": r[3],
            "province": r[3],
            "row_idx": r[4],
            "levels": dict(zip(AXES, r[s_lv])),
            "trait_status": dict(zip(AXES, r[s_st])),
            "interest_level": r[i_lv],
            "interest_status": "unscored" if r[i_lv] is None else "scored",
        } for r in cur.fetchall()]

    def trait_rules(self, persona_uuid: str, pool_version: str | None = None) -> dict[str, list[str]]:
        pv = self._pool(pool_version)
        rows = self.con.execute("SELECT axis, rule_ids FROM persona_trait_rule WHERE pool_version = ? "
                                "AND persona_uuid = ? ORDER BY axis", [pv, persona_uuid]).fetchall()
        return {ax: [x for x in ids.split(";") if x] for ax, ids in rows}

    # ---------------------------------------------------------------- 페이지
    def save_page(self, facts: Mapping[str, Any], *, replace: bool = False) -> str:
        doc = json.loads(_dumps(dict(facts)))  # 깊은 복사 + JSON으로 표현 가능한지 확인
        page_id = doc.get("page_id")
        if not page_id:
            raise StoreError("page_id가 없음")
        old = self.get_page(page_id)
        if old is not None:
            if old == doc:
                return page_id
            if not replace:
                raise StoreError(f"page_id {page_id}가 다른 내용으로 이미 저장됨. 바꾸려면 replace=True")
        elements = doc.pop("elements", []) or []
        vp = doc.get("viewport") or {}
        srcs = doc.get("sources") or []
        first = srcs[0] if srcs else {}
        self._begin()
        try:
            for t in ("element_grade", "page_element", "page"):
                self.con.execute(f"DELETE FROM {t} WHERE page_id = ?", [page_id])
            self.con.execute(
                "INSERT INTO page (page_id, schema_version, source_kind, source_sha256, harness_version, "
                "viewport_w, viewport_h, device, page_height_px, captured_at, meta_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [page_id, doc.get("schema_version", "v1"), first.get("kind"), first.get("sha256"),
                 doc.get("harness_version"), vp.get("w"), vp.get("h"), vp.get("device"),
                 doc.get("page_height_px"), doc.get("captured_at"), _dumps(doc), _utcnow()])
            rows = []
            seen = set()
            for pos, el in enumerate(elements):
                eid = el["element_id"]
                if eid in seen:
                    raise StoreError(f"element_id 중복: {eid}")
                seen.add(eid)
                bbox = el.get("bbox") or [None, None, None, None]
                rows.append([page_id, eid, pos, el["order_idx"], el["phase"], el.get("step_no"), el["kind"],
                             el.get("destination"), *bbox, _dumps(el)])
            if rows:
                self.con.executemany(
                    "INSERT INTO page_element (page_id, element_id, elem_pos, order_idx, phase, step_no, kind, "
                    "destination, bbox_x, bbox_y, bbox_w, bbox_h, facts_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    rows)
            self._commit()
        except Exception:
            self._rollback()
            raise
        return page_id

    def get_page(self, page_id: str) -> dict[str, Any] | None:
        row = self.con.execute("SELECT meta_json FROM page WHERE page_id = ?", [page_id]).fetchone()
        if row is None:
            return None
        doc = json.loads(row[0])
        els = self.con.execute("SELECT facts_json FROM page_element WHERE page_id = ? ORDER BY elem_pos",
                               [page_id]).fetchall()
        doc["elements"] = [json.loads(e[0]) for e in els]
        return doc

    def save_grades(self, page_id: str, grades: Iterable[Mapping[str, Any]], *, rulebook_version: str) -> int:
        if self.con.execute("SELECT 1 FROM page WHERE page_id = ?", [page_id]).fetchone() is None:
            raise StoreError(f"저장되지 않은 page_id: {page_id}")
        rows = [[page_id, rulebook_version, g["element_id"], g["grade_id"], g.get("level"), g.get("rule_id")]
                for g in grades]
        self._begin()
        try:
            self.con.execute("DELETE FROM element_grade WHERE page_id = ? AND rulebook_version = ?",
                             [page_id, rulebook_version])
            if rows:
                self.con.executemany(
                    "INSERT INTO element_grade (page_id, rulebook_version, element_id, grade_id, level, rule_id) "
                    "VALUES (?, ?, ?, ?, ?, ?)", rows)
            self._commit()
        except Exception:
            self._rollback()
            raise
        return len(rows)

    def get_grades(self, page_id: str, *, rulebook_version: str | None = None) -> list[dict[str, Any]]:
        sql = ("SELECT page_id, rulebook_version, element_id, grade_id, level, rule_id FROM element_grade "
               "WHERE page_id = ?")
        params: list[Any] = [page_id]
        if rulebook_version is not None:
            sql += " AND rulebook_version = ?"
            params.append(rulebook_version)
        return self._rows(sql + " ORDER BY rulebook_version, element_id, grade_id", params)

    # ---------------------------------------------------------------- 실험·실행
    def save_experiment(self, experiment: Mapping[str, Any]) -> str:
        eid = str(experiment.get("experiment_id") or uuid.uuid4())
        if self.con.execute("SELECT 1 FROM experiment WHERE experiment_id = ?", [eid]).fetchone():
            raise StoreError(f"experiment_id 중복: {eid}")
        self.con.execute(
            "INSERT INTO experiment (experiment_id, name, kind, description, config_json, owner, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [eid, experiment.get("name"), experiment.get("kind"), experiment.get("description"),
             _dumps(experiment.get("config") or {}), experiment.get("owner"),
             _to_utc(experiment.get("created_at")) or _utcnow()])
        return eid

    def get_experiment(self, experiment_id: str) -> dict[str, Any] | None:
        rows = self._rows("SELECT experiment_id, name, kind, description, config_json, owner, created_at "
                          "FROM experiment WHERE experiment_id = ?", [experiment_id])
        if not rows:
            return None
        e = rows[0]
        e["config"] = json.loads(e.pop("config_json"))
        e["created_at"] = _iso(e["created_at"])
        e["run_ids"] = [r[0] for r in self.con.execute(
            "SELECT run_id FROM simulation_run WHERE experiment_id = ? ORDER BY created_at, run_id",
            [experiment_id]).fetchall()]
        return e

    def save_run(self, run: Mapping[str, Any], bots: Sequence[Mapping[str, Any]],
                 events: Any = (), sessions: Sequence[Mapping[str, Any]] = ()) -> str:
        r = dict(run)
        if "age_range" in r:
            r["age_lo"], r["age_hi"] = r.pop("age_range")
        unknown = set(r) - set(RUN_FIELDS)
        if unknown:
            raise StoreError(f"simulation_run에 없는 키: {sorted(unknown)}")
        for need in ("page_id", "topic", "age_lo", "age_hi", "seed"):
            if r.get(need) is None:
                raise StoreError(f"simulation_run 필수 값이 없음: {need}")
        run_id = str(r.get("run_id") or uuid.uuid4())
        if self.con.execute("SELECT 1 FROM simulation_run WHERE run_id = ?", [run_id]).fetchone():
            raise StoreError(f"run_id 중복: {run_id}")

        by_uuid = {}
        for s in sessions:
            by_uuid[s["persona_uuid"]] = s
        bot_uuids = [b["persona_uuid"] for b in bots]
        if len(set(bot_uuids)) != len(bot_uuids):
            raise StoreError("한 실행에 같은 persona_uuid 봇이 두 번 있음")
        missing = set(by_uuid) - set(bot_uuids)
        if missing:
            raise StoreError(f"봇 목록에 없는 세션 {len(missing)}개")
        bot_tbl = _bots_table(run_id, bots, by_uuid)
        ev_tbl = _events_table(run_id, events)

        n_in = r.get("n_in_target")
        if n_in is None:
            n_in = sum(1 for b in bots if b.get("in_target"))
        params = [
            run_id, r.get("experiment_id"), r["page_id"], r.get("variant_page_id"), r["topic"],
            int(r["age_lo"]), int(r["age_hi"]), int(r.get("n_requested") if r.get("n_requested") is not None
                                                     else len(bots)),
            int(r.get("n_bots") if r.get("n_bots") is not None else len(bots)), int(n_in), int(r["seed"]),
            r.get("contract_version"), r.get("engine_version"), r.get("pool_version"), r.get("params_version"),
            r.get("rulebook_version"), r.get("sampling_version"), bool(r.get("has_placeholder", False)),
            _dumps(list(r.get("placeholder_keys") or [])), _dumps(r.get("config") or {}),
            _dumps(r["summary"]) if r.get("summary") is not None else None, r.get("status") or "done",
            r.get("owner"), _to_utc(r.get("created_at")) or _utcnow(), _to_utc(r.get("finished_at")),
        ]
        self._begin()
        try:
            self.con.execute(
                "INSERT INTO simulation_run (run_id, experiment_id, page_id, variant_page_id, topic, age_lo, age_hi, "
                "n_requested, n_bots, n_in_target, seed, contract_version, engine_version, pool_version, "
                "params_version, rulebook_version, sampling_version, has_placeholder, placeholder_keys_json, "
                "config_json, summary_json, status, owner, created_at, finished_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", params)
            if bot_tbl.num_rows:
                self._insert_arrow("bot", bot_tbl.column_names, bot_tbl)
            if ev_tbl.num_rows:
                self._insert_arrow("bot_event_log", ev_tbl.column_names, ev_tbl)
            self._commit()
        except Exception:
            self._rollback()
            raise
        return run_id

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        rows = self._rows("SELECT * FROM simulation_run WHERE run_id = ?", [run_id])
        return _run_out(rows[0]) if rows else None

    def list_runs(self, *, experiment_id: str | None = None, owner: str | None = None) -> list[dict[str, Any]]:
        sql, params = "SELECT * FROM simulation_run WHERE 1 = 1", []
        if experiment_id is not None:
            sql += " AND experiment_id = ?"
            params.append(experiment_id)
        if owner is not None:
            sql += " AND owner = ?"
            params.append(owner)
        return [_run_out(r) for r in self._rows(sql + " ORDER BY created_at, run_id", params)]

    def get_bots(self, run_id: str) -> list[dict[str, Any]]:
        rows = self._rows("SELECT run_id, bot_id, persona_uuid, in_target, sample_weight, sample_u, sample_rank, "
                          "end_type, end_element_id, end_axis, clicked, submitted, m_final, p_final, depth_px "
                          "FROM bot WHERE run_id = ? ORDER BY bot_id", [run_id])
        for r in rows:
            r["M_final"] = r.pop("m_final")
            r["P_final"] = r.pop("p_final")
        return rows

    def get_sessions(self, run_id: str) -> list[dict[str, Any]]:
        rows = self.con.execute("SELECT session_json FROM bot WHERE run_id = ? AND session_json IS NOT NULL "
                                "ORDER BY bot_id", [run_id]).fetchall()
        return [json.loads(r[0]) for r in rows]

    def get_events(self, run_id: str) -> list[dict[str, Any]]:
        cols = ", ".join(c for _, c in EVENT_KEY_TO_COLUMN)
        cur = self.con.execute(f"SELECT {cols} FROM bot_event_log WHERE run_id = ? ORDER BY ev_idx", [run_id])
        keys = [k for k, _ in EVENT_KEY_TO_COLUMN]
        return [dict(zip(keys, row)) for row in cur.fetchall()]


# ---------------------------------------------------------------- Arrow 변환 (순수 Python)

_EVENT_TYPES = {
    "persona_uuid": pa.string(), "seq": pa.int32(), "phase": pa.string(), "element_id": pa.string(),
    "step": pa.string(), "outcome": pa.string(), "d_m": pa.float64(), "d_p": pa.float64(),
    "m_after": pa.float64(), "p_after": pa.float64(), "axis": pa.string(), "u": pa.float64(),
    "p": pa.float64(), "rule_id": pa.string(), "grade_rule_id": pa.string(), "detail": pa.string(),
    "unknown": pa.string(), "participation": pa.bool_(),
}


def _events_table(run_id: str, events: Any) -> pa.Table:
    """엔진 이벤트(list[dict] / DataFrame / Arrow Table) -> bot_event_log 열 이름의 Arrow 표."""
    if isinstance(events, pa.Table):
        data = {k: events.column(k).to_pylist() for k, _ in EVENT_KEY_TO_COLUMN if k in events.column_names}
        n = events.num_rows
    elif hasattr(events, "to_dict") and hasattr(events, "columns"):  # pandas DataFrame
        t = pa.Table.from_pandas(events, preserve_index=False)
        return _events_table(run_id, t)
    else:
        evs = list(events)
        n = len(evs)
        data = {}
        for k, _ in EVENT_KEY_TO_COLUMN:
            if k not in EVENT_OPTIONAL_KEYS and any(k not in e for e in evs):
                raise StoreError(f"이벤트에 키가 없음: {k}")
            data[k] = [e.get(k) for e in evs]
    for k, _ in EVENT_KEY_TO_COLUMN:
        if k not in data and k in EVENT_OPTIONAL_KEYS:
            data[k] = [None] * n
        if k not in data:
            raise StoreError(f"이벤트에 키가 없음: {k}")
    arrays = {"run_id": pa.array([run_id] * n, pa.string()), "ev_idx": pa.array(range(n), pa.int32())}
    for k, c in EVENT_KEY_TO_COLUMN:
        vals = data[k]
        if c in ("d_m", "d_p", "m_after", "p_after", "u", "p"):
            vals = [float(v) if v is not None else None for v in vals]
        elif c == "participation":
            vals = [bool(v) if v is not None else None for v in vals]
        arrays[c] = pa.array(vals, _EVENT_TYPES[c])
    return pa.table(arrays)


def _bots_table(run_id: str, bots: Sequence[Mapping[str, Any]], sessions: Mapping[str, Mapping]) -> pa.Table:
    cols: dict[str, list] = {k: [] for k in (
        "run_id", "bot_id", "persona_uuid", "in_target", "sample_weight", "sample_u", "sample_rank",
        "end_type", "end_element_id", "end_axis", "clicked", "submitted", "m_final", "p_final", "depth_px",
        "session_json")}
    for i, b in enumerate(bots):
        s = sessions.get(b["persona_uuid"])
        cols["run_id"].append(run_id)
        cols["bot_id"].append(i)
        cols["persona_uuid"].append(b["persona_uuid"])
        cols["in_target"].append(bool(b.get("in_target", True)))
        cols["sample_weight"].append(float(b.get("sample_weight", 1.0)))
        cols["sample_u"].append(None if b.get("sample_u") is None else float(b["sample_u"]))
        cols["sample_rank"].append(b.get("sample_rank"))
        cols["end_type"].append(s.get("end_type") if s else None)
        cols["end_element_id"].append(s.get("end_element_id") if s else None)
        cols["end_axis"].append(s.get("end_axis") if s else None)
        cols["clicked"].append(bool(s["clicked"]) if s and s.get("clicked") is not None else None)
        cols["submitted"].append(bool(s["submitted"]) if s and s.get("submitted") is not None else None)
        cols["m_final"].append(float(s["M_final"]) if s and s.get("M_final") is not None else None)
        cols["p_final"].append(float(s["P_final"]) if s and s.get("P_final") is not None else None)
        cols["depth_px"].append(float(s["depth_px"]) if s and s.get("depth_px") is not None else None)
        cols["session_json"].append(_dumps(dict(s)) if s else None)
    types = {"run_id": pa.string(), "bot_id": pa.int32(), "persona_uuid": pa.string(), "in_target": pa.bool_(),
             "sample_weight": pa.float64(), "sample_u": pa.float64(), "sample_rank": pa.int32(),
             "end_type": pa.string(), "end_element_id": pa.string(), "end_axis": pa.string(),
             "clicked": pa.bool_(), "submitted": pa.bool_(), "m_final": pa.float64(), "p_final": pa.float64(),
             "depth_px": pa.float64(), "session_json": pa.string()}
    return pa.table({k: pa.array(v, types[k]) for k, v in cols.items()})


def _run_out(r: dict[str, Any]) -> dict[str, Any]:
    r["placeholder_keys"] = json.loads(r.pop("placeholder_keys_json"))
    r["config"] = json.loads(r.pop("config_json"))
    sj = r.pop("summary_json")
    r["summary"] = json.loads(sj) if sj is not None else None
    r["created_at"] = _iso(r["created_at"])
    r["finished_at"] = _iso(r["finished_at"])
    return r
