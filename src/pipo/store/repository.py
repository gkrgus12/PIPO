"""저장 계층 인터페이스 (통합_구현계획.md 1장, 3장).

다른 모듈은 이 Protocol만 안다. DuckDB·PostgreSQL 등 구현은 `pipo.store.<backend>_store`에 있고,
`pipo.store.open_store()`가 고른다. 엔진은 이 모듈도 import하지 않는다 (파이프라인이 읽어서 넘김).

자료 모양
- 봇 후보: `pipo.personas.load_personas()`가 돌려주는 dict와 같은 키 + `province`
  {persona_uuid, age, sex, region, province, row_idx, levels{T1..T7}, trait_status{T1..T7},
   interest_level, interest_status}
- 이벤트: `pipo.engine.walk` emit dict와 같은 키 (dM, dP, M_after, P_after ...)
- 세션: `pipo.engine.walk` 세션 dict (end_type, clicked, ... exit_share)
- 시각은 UTC. id는 UUID 문자열
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Mapping, Protocol, Sequence, runtime_checkable

AXES: tuple[str, ...] = ("T1", "T2", "T3", "T4", "T5", "T6", "T7")
UNSCORED_LEVEL = 3

# 엔진 이벤트 키 -> bot_event_log 열 (열 이름은 소문자, PostgreSQL 호환)
EVENT_KEY_TO_COLUMN: tuple[tuple[str, str], ...] = (
    ("persona_uuid", "persona_uuid"),
    ("seq", "seq"),
    ("phase", "phase"),
    ("element_id", "element_id"),
    ("step", "step"),
    ("outcome", "outcome"),
    ("dM", "d_m"),
    ("dP", "d_p"),
    ("M_after", "m_after"),
    ("P_after", "p_after"),
    ("axis", "axis"),
    ("u", "u"),
    ("p", "p"),
    ("rule_id", "rule_id"),
    ("grade_rule_id", "grade_rule_id"),
    ("detail", "detail"),
    ("unknown", "unknown"),
    ("participation", "participation"),
)
# 없어도 되는 이벤트 키 (옛 엔진 출력). 없으면 None
EVENT_OPTIONAL_KEYS: frozenset[str] = frozenset({"unknown", "participation"})

# simulation_run에 넣을 수 있는 키. 없는 키는 기본값(None 등)
RUN_FIELDS: tuple[str, ...] = (
    "run_id", "experiment_id", "page_id", "variant_page_id", "topic", "age_lo", "age_hi",
    "n_requested", "n_bots", "n_in_target", "seed", "contract_version", "engine_version",
    "pool_version", "params_version", "rulebook_version", "sampling_version", "has_placeholder",
    "placeholder_keys", "config", "summary", "status", "owner", "created_at", "finished_at",
)


class StoreError(Exception):
    """저장 계층 오류 (충돌, 없는 id 등)."""


@runtime_checkable
class Repository(Protocol):
    """PIPO 저장소. 구현은 트랜잭션 단위로 원자적이어야 한다."""

    # ---- 준비 ----
    def init_schema(self) -> None:
        """sql/schema.sql 실행. 여러 번 불러도 같음."""

    def close(self) -> None: ...

    # ---- 봇 집단 ----
    def install_pool(self, parquet_path: str | Path, manifest: Mapping[str, Any], *,
                     replace: bool = False) -> int:
        """bot_pool_v1 parquet를 적재하고 적재한 행 수를 돌려준다.

        sha256 확인은 호출하는 쪽(`pipo.pool.install`) 책임. 같은 pool_version·같은 sha256이면
        지우고 다시 넣어 결과가 같다. sha256이 다르면 replace=True일 때만 바꾼다.
        """

    def list_pools(self) -> list[dict[str, Any]]:
        """적재된 봇 집단 manifest 목록 (installed_at, pool_version 순)."""

    def latest_pool_version(self) -> str | None: ...

    def candidates(self, age_range: tuple[int, int], *, sigma: float, k: float,
                   pool_version: str | None = None, topic: str | None = None,
                   sexes: Sequence[str] | None = None, provinces: Sequence[str] | None = None,
                   min_interest: int | None = None) -> list[dict[str, Any]]:
        """나이 [lo - k·sigma, hi + k·sigma] 안의 봇 후보. persona_uuid 순 고정. 추출(난수)은 하지 않음.

        sexes·provinces: 주면 그 값만 (None = 거르지 않음, 빈 목록 = 후보 없음).
        min_interest: topic 관심 단계가 이 값 이상인 봇만 (INT 미채점 봇은 빠짐). topic이 있어야 함.
        """

    def candidate_counts(self, age_range: tuple[int, int], *, sigma: float, k: float,
                         pool_version: str | None = None) -> tuple[int, int]:
        """candidates()와 같은 후보를 행을 읽지 않고 센다: (연령 범위 안, 범위 밖). 추출은 하지 않음."""

    def count_profiles(self, pool_version: str | None = None) -> int: ...

    def trait_rules(self, persona_uuid: str, pool_version: str | None = None) -> dict[str, list[str]]:
        """축별 규칙 번호 목록."""

    # ---- 페이지 ----
    def save_page(self, facts: Mapping[str, Any], *, replace: bool = False) -> str:
        """요소 사실 v1 문서 저장, page_id 반환. 같은 내용이면 그대로, 다르면 replace=True일 때만."""

    def get_page(self, page_id: str) -> dict[str, Any] | None:
        """저장한 요소 사실 문서를 그대로 돌려준다 (요소 순서 포함)."""

    def save_grades(self, page_id: str, grades: Iterable[Mapping[str, Any]], *,
                    rulebook_version: str) -> int:
        """(page_id, rulebook_version)의 등급을 통째로 바꾼다. 행 수 반환."""

    def get_grades(self, page_id: str, *, rulebook_version: str | None = None) -> list[dict[str, Any]]: ...

    # ---- 실행 ----
    def save_experiment(self, experiment: Mapping[str, Any]) -> str: ...

    def get_experiment(self, experiment_id: str) -> dict[str, Any] | None:
        """실험 dict + run_ids (created_at, run_id 순)."""

    def save_run(self, run: Mapping[str, Any], bots: Sequence[Mapping[str, Any]],
                 events: Any = (), sessions: Sequence[Mapping[str, Any]] = ()) -> str:
        """실행 하나를 한 트랜잭션으로 저장 (simulation_run + bot + bot_event_log). run_id 반환.

        events는 엔진 이벤트 dict 목록 또는 같은 키의 pandas DataFrame / pyarrow Table.
        엔진이 끝난 뒤 한 번에 부른다.
        """

    def get_run(self, run_id: str) -> dict[str, Any] | None: ...

    def list_runs(self, *, experiment_id: str | None = None, owner: str | None = None) -> list[dict[str, Any]]: ...

    def get_bots(self, run_id: str) -> list[dict[str, Any]]:
        """bot_id 순."""

    def get_sessions(self, run_id: str) -> list[dict[str, Any]]:
        """저장한 세션 dict (bot_id 순, 세션이 없던 봇은 빠짐)."""

    def get_events(self, run_id: str) -> list[dict[str, Any]]:
        """엔진 키 이름 그대로, 저장할 때 받은 순서 (ev_idx)."""
