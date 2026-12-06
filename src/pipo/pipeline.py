"""파이프라인: `run_simulation(RunRequest) -> RunResult` (통합_구현계획.md 1장).

화면·CLI·나중의 서버는 모두 이 함수 하나만 부른다. 화면에만 있는 계산을 만들지 않는다.

순서
  1. 설정 읽기: 엔진 파라미터(TBD면 placeholders=False일 때 거부), 봇 추출 설정, 요소 규칙표
  2. 하네스 어댑터 -> 요소 사실 v1 (스키마 검증). 변형이 있으면 변형도 여기서 검증
  3. page.build_page -> 24슬롯 규칙표로 등급 (pipo.slots). 페이지 상태가 capture_failed면 실행 거부,
     blocked(행사 종료·품절·닫을 수 없는 팝업)면 돌리지 않고 PageBlockedError로 상태만 알림 (DB에 아무것도 안 씀)
  4. store.candidates -> sample_bots(seed) -> engine.simulate -> summarize  (원본, 변형은 같은 봇·같은 seed)
  5. 저장: page·page_element·element_grade -> (변형이면 experiment) -> save_run (실행마다 한 번에)

DB page_id = `<요소 사실 page_id>@<내용 sha256 앞 12자리>` (`stored_page_id`). 내용 = viewport·page_height_px·elements
와 값이 있는 24슬롯 최상위 사실(min_spend_krw·auth 등, PAGE_SLOT_KEYS)
(sources·captured_at·warnings·_notes 같은 측정 기록 필드는 뺌). 같은 내용이면 같은 id라 다시 저장하지 않고,
정답지가 고쳐지면 새 id가 생겨 옛 기록과 부딪히지 않는다. 원래 page_id는 실행 config의 facts_page_id에 남긴다.

DB 쓰기는 계산이 모두 끝난 뒤에만 한다. 앞 단계에서 멈추면 DB에는 아무것도 남지 않는다.
엔진에는 메모리 표(dict·dataclass)만 넘긴다. 이 모듈은 duckdb를 import하지 않는다 (pipo.store만).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from pipo import ENGINE_VERSION
from pipo import harness_adapter
from pipo.contracts import CONTRACT_VERSION, RunRequest, RunResult
from pipo.engine import AXES, Page, simulate, summarize
from pipo.engine.walk import PAGE_ELEMENT as PAGE_GRADE_ELEMENT   # 페이지 등급의 element_id
from pipo.page import build_page, load_rulebook, page_meta, sha256_file
from pipo.params import LoadedParams, load_engine_params, load_sampling
from pipo.paths import config_path
from pipo.personas import to_bot
from pipo.rng import RngDice
from pipo.repro import runtime_signature
from pipo.sample import sample_bots
from pipo.store import Repository, open_store

DEFAULT_CONFIG: dict[str, str] = {
    "params": "config/engine_params_v1.yaml",
    "sampling": "config/sampling_v1.yaml",
    "rulebook": "config/slot_rulebook_v1.csv",
}
INT_UNSCORED_WARNING = "주제 관심도(INT) 미채점: 주제가 결과에 반영되지 않음"


class PipelineError(RuntimeError):
    """입력은 형식상 맞지만 실행할 수 없음 (봇 집단 없음, 후보 0명 등)."""


class PageBlockedError(PipelineError):
    """진행 불가 페이지(blocked): 시뮬레이션을 돌리지 않음. 이탈로 세지 않고 상태만 알린다 (엔진_패치노트.md D10)."""

    def __init__(self, label: str, page_id: str, reason: str | None) -> None:
        self.status = "blocked"
        self.label, self.page_id, self.reason = label, page_id, reason
        super().__init__(f"{label} 페이지가 진행 불가 상태(blocked)라 시뮬레이션을 돌리지 않음: {reason}")


@dataclass(frozen=True)
class _Config:
    paths: dict[str, Path]
    params: LoadedParams
    sampling: LoadedParams
    rules: list
    rulebook_version: str
    sampling_version: str
    inputs: dict[str, dict[str, str]]


PAGE_CONTENT_KEYS = ("viewport", "page_height_px", "elements")
# 24슬롯의 문서 최상위 사실: 값이 있을 때만 내용 해시에 넣는다 (없는 문서의 page_id는 그대로).
# 요소는 같고 이 값만 다른 문서(사람이 최소 지출을 덧붙인 경우 등)가 같은 page_id로 부딪히지 않게 한다.
PAGE_SLOT_KEYS = ("capture_status", "min_spend_krw", "auth", "tasks", "conditions", "invite", "required_hscroll_px",
                  "modal_checked")
PAGE_HASH_LEN = 12


def page_content_sha256(facts: Mapping[str, Any]) -> str:
    """요소 사실의 내용 sha256: viewport·page_height_px·elements와, 값이 있는 24슬롯 최상위 사실(PAGE_SLOT_KEYS). 키 정렬 JSON (UTF-8)."""
    body = {k: facts.get(k) for k in PAGE_CONTENT_KEYS}
    body.update({k: facts[k] for k in PAGE_SLOT_KEYS if facts.get(k) is not None})
    text = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def stored_page_id(facts: Mapping[str, Any]) -> str:
    """DB에 저장할 page_id = `<facts.page_id>@<내용 sha256 앞 12자리>`."""
    return f"{facts['page_id']}@{page_content_sha256(facts)[:PAGE_HASH_LEN]}"


@dataclass(frozen=True)
class _PageRun:
    facts: dict                  # DB에 저장할 요소 사실 (page_id = stored_page_id)
    facts_page_id: str           # 하네스·정답지가 준 원래 page_id
    page: Page
    grades: list[dict[str, Any]]
    warnings: list[str]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _resolve(p: str | Path) -> Path:
    """설정 파일 경로: 절대경로 또는 현재 폴더 기준으로 있으면 그것, 없으면 저장소 원본 -> 패키지 사본."""
    return config_path(p)


def _version_tag(path: Path, sha: str) -> str:
    return f"{path.stem}@{sha[:12]}"


def _load_config(req: RunRequest) -> _Config:
    unknown = set(req.config) - set(DEFAULT_CONFIG)
    if unknown:
        raise ValueError(f"모르는 config 키: {sorted(unknown)} (가능: {', '.join(DEFAULT_CONFIG)})")
    paths = {k: _resolve(req.config.get(k, v)) for k, v in DEFAULT_CONFIG.items()}
    for k, p in paths.items():
        if not p.is_file():
            raise FileNotFoundError(f"{k} 설정 파일이 없음: {p.as_posix()}")
    params = load_engine_params(paths["params"].as_posix(), placeholders=req.placeholders)  # TBD면 ParamsTBDError
    sampling = load_sampling(paths["sampling"].as_posix())
    rules = load_rulebook(paths["rulebook"])
    shas = {k: sha256_file(p) for k, p in paths.items()}
    inputs = {k: {"path": p.as_posix(), "sha256": shas[k]} for k, p in paths.items()}
    return _Config(paths=paths, params=params, sampling=sampling, rules=rules,
                   rulebook_version=_version_tag(paths["rulebook"], shas["rulebook"]),
                   sampling_version=_version_tag(paths["sampling"], shas["sampling"]), inputs=inputs)


def grade_rows(page: Page) -> list[dict[str, Any]]:
    """page.build_page가 매긴 등급을 element_grade 행으로 (새로 판단하지 않음). 페이지 등급은 element_id = PAGE_GRADE_ELEMENT."""
    rows = [{"element_id": e.element_id, "grade_id": gid, "level": g.level, "rule_id": g.rule_id}
            for e in page.elements for gid, g in sorted(e.grades.items())]
    rows += [{"element_id": PAGE_GRADE_ELEMENT, "grade_id": gid, "level": g.level, "rule_id": g.rule_id}
             for gid, g in sorted(page.grades.items())]
    return rows


def _prepare_page(sources, req: RunRequest, cfg: _Config, label: str) -> _PageRun:
    raw = harness_adapter.extract(sources, req.viewport, req.allow_remote_styles,
                                  req.facts_patch if label == "원본" else None)
    facts = {**raw, "page_id": stored_page_id(raw)}
    page = build_page(facts, cfg.rules)
    if page.status == "capture_failed":
        raise PipelineError(f"{label} 페이지 수집 실패(capture_failed)라 실행하지 않음: {page.status_reason}")
    if page.status == "blocked":
        raise PageBlockedError(label, str(raw["page_id"]), page.status_reason)
    warnings = [f"{label} 하네스: {w}" for w in page_meta(facts)["warnings"]]
    if page.unconfirmed_slots:
        warnings.append(f"{label} 미확인 슬롯(못 잰 슬롯, 효과 없이 계산): {', '.join(page.unconfirmed_slots)}")
    if not page.path_complete:
        warnings.append(f"{label}: 참여 경로가 중간까지만 수집됨 (끝까지 지나가도 pass_partial, 전환율에 넣지 않음)")
    vp = facts.get("viewport") or {}
    if (vp.get("w"), vp.get("h")) != tuple(req.viewport):
        warnings.append(f"{label} 뷰포트가 요청과 다름: 요소 사실 {vp.get('w')}x{vp.get('h')}, "
                        f"요청 {req.viewport[0]}x{req.viewport[1]} (요소 사실 기준으로 계산)")
    if not page.funnel():
        warnings.append(f"{label}: funnel 단계 요소 없음 (제출 전환은 계산되지 않음)")
    return _PageRun(facts=facts, facts_page_id=str(raw["page_id"]), page=page, grades=grade_rows(page),
                    warnings=warnings)


def _sources_meta(sources) -> list[dict[str, Any]]:
    return [{"index": i, "kind": s.kind, "ref": s.ref, "facts_override": s.facts_override}
            for i, s in enumerate(sources)]


def _run_row(*, run_id: str, experiment_id: str | None, page_id: str, variant_page_id: str | None,
             facts_page_id: str, role: str, req: RunRequest, cfg: _Config, pool_version: str, chosen: list[dict],
             summary: dict, sample_info: dict, unscored: list[str], warnings: list[str], sources,
             started: datetime, engine_info: dict, confirmed_answers: list | None = None) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "experiment_id": experiment_id,
        "page_id": page_id,
        "variant_page_id": variant_page_id,
        "topic": req.topic,
        "age_range": tuple(req.age_range),
        "n_requested": req.n,
        "n_bots": len(chosen),
        "n_in_target": sum(1 for b in chosen if b["in_target"]),
        "seed": req.seed,
        "contract_version": CONTRACT_VERSION,
        "engine_version": ENGINE_VERSION,
        "pool_version": pool_version,
        "params_version": cfg.params.meta.get("engine_version"),
        "rulebook_version": cfg.rulebook_version,
        "sampling_version": cfg.sampling_version,
        "has_placeholder": cfg.params.has_placeholder,
        "placeholder_keys": list(cfg.params.placeholder_keys),
        "config": {
            "role": role,
            "facts_page_id": facts_page_id,
            "viewport": list(req.viewport),
            "sources": _sources_meta(sources),
            "inputs": cfg.inputs,
            "params_resolved": cfg.params.values,
            "cohort_snapshot": chosen,
            "rulebook_snapshot": [asdict(rule) for rule in cfg.rules],
            "runtime_signature": runtime_signature(),
            "params_status": cfg.params.status,
            "sampling": cfg.sampling.values,
            "sample_info": sample_info,
            "unscored_axes": unscored,
            "warnings": warnings,
            # 사실 확인 화면에서 무엇을 답했는지 (리포트 표시용, 계산에 쓰지 않음). 페이지가 아니라 실행에 붙인다:
            # 같은 내용의 페이지는 처음 저장한 것을 유지하므로(_save_page), 요소 사실을 바꾸지 않는 답("이 중에 없음", 모르겠어요)은
            # 페이지에만 두면 먼저 돌린 실행의 기록에 가려진다
            "confirmed_answers": confirmed_answers,
            # 쓴 규칙표, 깊이 단위, 미확인 슬롯, 목표 CTA의 S04 등급 (엔진_패치노트.md S-8)
            "engine_info": {"rulebook": cfg.rulebook_version, **engine_info},
        },
        "summary": summary,
        "status": "done",
        "owner": req.owner,
        "created_at": started,
        "finished_at": _utcnow(),
    }


def _save_page(repo: Repository, facts: dict) -> None:
    """같은 page_id(= 같은 내용)가 이미 있으면 그대로 둔다. 측정 기록 필드만 다른 재측정은 처음 저장한 것을 유지."""
    if repo.get_page(facts["page_id"]) is None:
        repo.save_page(facts)


def run_simulation(req: RunRequest, store: Repository | None = None) -> RunResult:
    """실행 1회 (변형이 있으면 원본·변형 2회를 같은 봇·같은 seed로). store가 없으면 기본 DB를 열고 닫는다."""
    own = store is None
    repo = open_store() if own else store
    try:
        return _run(req, repo)
    finally:
        if own:
            repo.close()


def _run(req: RunRequest, repo: Repository) -> RunResult:
    started = _utcnow()
    cfg = _load_config(req)

    # ---- 페이지: 하네스 -> 스키마 검증 -> 등급 (변형까지 DB 쓰기 전에 모두 확인)
    base = _prepare_page(req.pages, req, cfg, "원본")
    variant = _prepare_page(req.variant_pages, req, cfg, "변형") if req.variant_pages else None
    warnings: list[str] = list(base.warnings)
    if variant is not None:
        warnings += variant.warnings
        if variant.page.page_id == base.page.page_id:  # 같은 원래 page_id + 같은 내용
            warnings.append(f"변형이 원본과 같은 페이지임 (page_id {base.page.page_id}): 두 결과는 같게 나옴")

    # ---- 봇: DB 후보 -> Python seed 추출 (SQL random 없음)
    pool_version = req.pool_version or repo.latest_pool_version()
    if pool_version is None:
        raise PipelineError("적재된 봇 집단이 없음: 먼저 pipo pool install --manifest <...> 로 적재하세요")
    sv = cfg.sampling.values
    cands = repo.candidates(tuple(req.age_range), sigma=float(sv["age_sigma"]),
                            k=float(sv["candidate_range_sigma"]), pool_version=pool_version, topic=req.topic)
    chosen, sample_info = sample_bots(cands, tuple(req.age_range), req.n, req.seed, sv)
    if not chosen:
        raise PipelineError(f"연령 {req.age_range[0]}-{req.age_range[1]} 근처 봇 후보가 0명 "
                            f"(봇 집단 {pool_version}, 후보 범위 ±{sv['candidate_range_sigma']}σ)")
    if sample_info["short"]:
        warnings.append(f"봇 부족(short): 요청 {req.n}명 중 {len(chosen)}명만 추출 "
                        f"(후보 {sample_info['n_candidates']}명, 범위 안 {sample_info['n_candidates_in_target']}명, "
                        f"범위 밖 상한 {sample_info['max_out_target']}명)")

    unscored = sorted({ax for b in chosen for ax, st in b["trait_status"].items() if st == "unscored"},
                      key=AXES.index)
    n_int = sum(1 for b in chosen if b.get("interest_status") == "scored")
    if n_int < len(chosen):
        unscored.append("INT")
        if n_int == 0:
            warnings.append(INT_UNSCORED_WARNING)
        else:
            warnings.append(f"주제 관심도(INT) 일부 미채점: {len(chosen) - n_int}/{len(chosen)}명은 "
                            f"주제 '{req.topic}' 관심도가 없어 기본값으로 계산")

    # ---- 엔진 (순수 계산). 변형도 같은 봇 목록·같은 seed
    bots = [to_bot(b) for b in chosen]
    by_uuid = {b["persona_uuid"]: b for b in chosen}
    res = simulate(base.page, bots, cfg.params.values, RngDice(req.seed))
    summary = summarize(res.sessions, by_uuid)
    vres = vsummary = None
    if variant is not None:
        vres = simulate(variant.page, bots, cfg.params.values, RngDice(req.seed))
        vsummary = summarize(vres.sessions, by_uuid)

    # ---- 저장 (계산이 다 끝난 뒤)
    _save_page(repo, base.facts)
    repo.save_grades(base.page.page_id, base.grades, rulebook_version=cfg.rulebook_version)
    experiment_id = None
    vpid = variant.page.page_id if variant is not None else None
    if variant is not None:
        if vpid != base.page.page_id:
            _save_page(repo, variant.facts)
            repo.save_grades(vpid, variant.grades, rulebook_version=cfg.rulebook_version)
        experiment_id = repo.save_experiment({
            "experiment_id": str(uuid.uuid4()),
            "name": f"{base.page.page_id} vs {vpid}",
            "kind": "variant_compare",
            "description": "같은 봇(같은 persona_uuid)·같은 seed로 원본 vs 변형",
            "config": {"page_id": base.page.page_id, "variant_page_id": vpid,
                       "facts_page_id": base.facts_page_id, "variant_facts_page_id": variant.facts_page_id, "topic": req.topic,
                       "age_range": list(req.age_range), "n": req.n, "seed": req.seed,
                       "pool_version": pool_version},
            "owner": req.owner,
            "created_at": started,
        })

    run_id = str(uuid.uuid4())
    common = dict(experiment_id=experiment_id, variant_page_id=vpid, req=req, cfg=cfg, pool_version=pool_version,
                  chosen=chosen, sample_info=sample_info, unscored=unscored, warnings=warnings, started=started)
    repo.save_run(_run_row(run_id=run_id, page_id=base.page.page_id, facts_page_id=base.facts_page_id, role="original" if variant else "single",
                           summary=summary, sources=req.pages, engine_info=res.info,
                           confirmed_answers=base.facts.get("x_confirmed_answers"), **common),
                  chosen, res.events, res.sessions)
    variant_run_id = None
    if variant is not None:
        variant_run_id = str(uuid.uuid4())
        repo.save_run(_run_row(run_id=variant_run_id, page_id=vpid, facts_page_id=variant.facts_page_id,
                               role="variant", summary=vsummary,
                               sources=req.variant_pages, engine_info=vres.info, **common),
                      chosen, vres.events, vres.sessions)

    return RunResult(
        run_id=run_id,
        experiment_id=experiment_id,
        page_id=base.page.page_id,
        contract_version=CONTRACT_VERSION,
        engine_version=ENGINE_VERSION,
        pool_version=pool_version,
        n_bots=len(chosen),
        n_in_target=sum(1 for b in chosen if b["in_target"]),
        has_placeholder=cfg.params.has_placeholder,
        placeholder_keys=tuple(cfg.params.placeholder_keys),
        unscored_axes=tuple(unscored),
        summary=summary,
        variant_run_id=variant_run_id,
        variant_page_id=vpid,
        variant_summary=vsummary,
        warnings=tuple(warnings),
    )


def result_counts(repo: Repository, run_id: str) -> Mapping[str, int]:
    """저장된 실행의 봇 수·이벤트 수 (CLI 출력·확인용)."""
    return {"bots": len(repo.get_bots(run_id)), "events": len(repo.get_events(run_id))}
