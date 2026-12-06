"""하네스 자리 (통합_구현계획.md 4장): 페이지 입력 묶음 -> 요소 사실 v1 dict.

- 파이프라인은 이 모듈의 `extract()`만 부른다. 어댑터를 바꿔도(fixture -> 팀원 하네스) 파이프라인 코드는 같다.
- fixture 어댑터: PageSource.facts_override가 있으면 그 JSON 파일을 그대로 읽는다 (묶음 전체에 하나).
- 하네스 어댑터: 없으면 `pipo.harness.extract_page(sources, viewport)`를 부른다 (팀원 담당, 읽기만).
- 어느 쪽이든 결과는 schemas/page_facts_v1.json으로 검증한다. 틀리면 어느 필드가 틀렸는지 담아 멈춘다.
- 이 모듈은 사실만 다룬다. 등급·판단은 하지 않는다 (page.build_page + 요소 규칙표 CSV).
"""

from __future__ import annotations

import importlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Sequence

from pipo.contracts import PageSource
from pipo.resources import resource_path

SCHEMA_PATH = resource_path("schemas/page_facts_v1.json")  # 저장소 원본, 설치본이면 패키지 사본
HARNESS_MODULE = "pipo.harness"
MAX_ERRORS_SHOWN = 20


class HarnessUnavailableError(RuntimeError):
    """하네스 모듈이 아직 없음 (또는 불러올 수 없음)."""


class FactsValidationError(ValueError):
    """요소 사실이 스키마 v1에 맞지 않음. errors = [(필드 경로, 이유), ...]."""

    def __init__(self, origin: str, errors: list[tuple[str, str]]) -> None:
        self.origin = origin
        self.errors = errors
        shown = "\n".join(f"  - {p}: {m}" for p, m in errors[:MAX_ERRORS_SHOWN])
        more = f"\n  ... 외 {len(errors) - MAX_ERRORS_SHOWN}개" if len(errors) > MAX_ERRORS_SHOWN else ""
        super().__init__(f"요소 사실이 스키마 v1(schemas/page_facts_v1.json)에 맞지 않아 실행하지 않습니다 "
                         f"({origin}, 오류 {len(errors)}개):\n{shown}{more}")


@lru_cache(maxsize=1)
def _validator():
    import jsonschema

    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator(schema)


def schema_errors(doc: Any) -> list[tuple[str, str]]:
    """스키마 위반 목록. 경로는 `$.elements[3].kind` 형식, 경로 순으로 정렬."""
    errs = sorted(_validator().iter_errors(doc), key=lambda e: [str(x) for x in e.absolute_path])
    return [(e.json_path, e.message) for e in errs]


def validate_facts(doc: Any, origin: str = "facts") -> dict:
    errors = schema_errors(doc)
    if errors:
        raise FactsValidationError(origin, errors)
    return doc


def _override_path(sources: Sequence[PageSource]) -> str | None:
    """facts_override는 묶음 전체(landing + funnel)의 사실 파일 하나. 장마다 다른 파일은 받지 않음."""
    paths = {s.facts_override for s in sources if s.facts_override}
    if not paths:
        return None
    if len(paths) > 1:
        raise ValueError(f"facts_override는 페이지 묶음 전체에 하나만 (받은 것: {sorted(paths)}). "
                         "요소 사실 JSON 하나에 landing과 funnel 단계를 모두 넣으세요")
    return paths.pop()


def _load_harness():
    try:
        mod = importlib.import_module(HARNESS_MODULE)
    except ModuleNotFoundError as e:
        if e.name in (HARNESS_MODULE, None) or (e.name or "").startswith(HARNESS_MODULE):
            raise HarnessUnavailableError(
                "하네스 모듈(pipo.harness)이 아직 없음 — facts_override(요소 사실 JSON)로 실행하세요 "
                "(CLI: pipo simulate --facts <요소 사실 JSON>)") from e
        raise HarnessUnavailableError(f"하네스 모듈을 불러오는 중 필요한 패키지가 없음: {e.name} ({e})") from e
    fn = getattr(mod, "extract_page", None)
    if not callable(fn):
        raise HarnessUnavailableError("pipo.harness에 extract_page(sources, viewport)가 없음 — "
                                      "facts_override(요소 사실 JSON)로 실행하세요")
    return fn


def _patched(doc: dict, facts_patch: str | None, origin: str) -> dict:
    """사람이 확인한 사실 파일이 있으면 덧붙이고 스키마 v1로 다시 검증 (pipo.facts_patch)."""
    if not facts_patch:
        return doc
    from pipo.facts_patch import apply_patch, load_patch
    out, _ = apply_patch(doc, load_patch(facts_patch))
    return validate_facts(out, origin=f"{origin} + {Path(facts_patch).as_posix()}")


def extract(sources: Sequence[PageSource], viewport: tuple[int, int], allow_remote_styles: bool = False,
            facts_patch: str | None = None) -> dict:
    """페이지 입력 묶음 -> 검증된 요소 사실 v1 dict. sources[0] = landing, 1부터 = funnel 단계.

    allow_remote_styles: 하네스가 외부 주소의 스타일시트·글꼴을 불러와도 되는가 (기본 꺼짐 = 외부 요청 없음).
    facts_patch: 사람이 확인한 사실 JSON 경로 (schemas/facts_patch_v1.json). 추출한 사실 위에 덧붙인다.
    """
    sources = tuple(sources)
    if not sources:
        raise ValueError("페이지 입력이 없음")
    path = _override_path(sources)
    if path is not None:
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(f"요소 사실 JSON이 없음: {p.as_posix()}")
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise FactsValidationError(p.as_posix(), [("$", f"JSON으로 읽을 수 없음: {e}")]) from e
        return _patched(validate_facts(doc, origin=p.as_posix()), facts_patch, p.as_posix())
    fn = _load_harness()
    doc = fn(sources, tuple(viewport), allow_remote_styles=True) if allow_remote_styles else fn(sources, tuple(viewport))
    return _patched(validate_facts(doc, origin="pipo.harness.extract_page"), facts_patch, "pipo.harness.extract_page")
