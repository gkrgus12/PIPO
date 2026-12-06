"""하네스 출력(요소 사실 JSON, 스키마 v1) 읽기 + 요소 규칙표 -> 엔진용 Page.

- 스키마: schemas/page_facts_v1.json (v0 = 설계_빈칸과_엔진계산.md 1-2도 읽음). 엔진에 필요한 값만 꺼내고
  나머지(urgency_detail, sources, warnings, evidence 등)는 무시한다. 스키마 검사 자체는 이 파일에서 하지 않음.
- x_ 접두어 필드(합의 전 새 사실)는 등급 규칙에서도 보지 않는다.
- bbox가 null이면 위치 모름 (funnel 요소 등). landing에서 위치를 모르면 엔진이 "보임"으로 본다 (E1-NOPOS).
- 입력 항목 required / sensitive가 null이거나 없으면 None(모름)으로 넘긴다. 어느 쪽으로 볼지는 엔진 파라미터.
- 스크린샷은 읽지 않는다. 위치는 px와 viewport 높이(화면 수)로만.
- 등급: 24슬롯 규칙표(config/slot_rulebook_v1.csv)를 pipo.slots가 매긴 것만 엔진에 들어간다 (엔진_패치노트.md D1).
  요소 슬롯 13개는 Element.grades, 페이지 슬롯 11개는 Page.grades. 미확인 슬롯·페이지 상태(blocked 등)도 Page에 담는다.
  옛 등급 6종(config/element_rulebook_v1.csv: cta_ident, benefit, unfamiliar, urgency, readability, defects)은
  엔진이 읽지 않는다. load_rulebook은 옛 실행 기록의 근거 문장을 보여 주려고 옛 규칙표도 읽는다.
- 규칙: 등급마다 위에서부터 처음 맞는 기본 규칙(grade가 정수) 하나 + 맞는 조정 규칙(grade가 +n/-n) 전부. 1~5로 자름.
- pattern 문법: "조건 & 조건", 조건 = 필드 연산자 값. 연산자 = != >= <= > < in(값|값). 필드는 점 경로(benefit.type).
  파생 필드: bbox_x, bbox_y, bbox_w, bbox_h, bbox_min(= min(w, h)), interactive(아래 규칙으로 정한 값),
  large_text(WCAG 큰 글: font_px >= 24, 또는 font_weight >= 700이고 font_px >= 18.5. font_px가 없으면 없음).
  필드가 없으면 그 조건은 거짓.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pipo.engine.types import (GRADE_IDS, LEGACY_GRADE_IDS, LEGACY_PAGE_GRADE_IDS, PAGE_GRADE_IDS, Element, Grade,
                               InputField, Page)

TEXT_KINDS = frozenset({"text", "notice", "terms", "guide"})
INTERACTIVE_KINDS = frozenset({"cta", "form", "input", "button", "roulette", "mission", "quiz", "app_install",
                               "auth"})
SCHEMA_VERSIONS = (None, "v0", "v1")

_COND = re.compile(r"^\s*([A-Za-z_][\w.]*)\s*(>=|<=|!=|=|>|<|\sin\s)\s*(.+?)\s*$")


@dataclass(frozen=True)
class ElementRule:
    rule_id: str
    grade_id: str
    pattern: str
    grade: str
    rationale: str

    @property
    def is_adjust(self) -> bool:
        return self.grade.startswith(("+", "-"))


def load_rulebook(path: str | Path) -> list[ElementRule]:
    """규칙표 읽기. 24슬롯 규칙표와 옛 6종 규칙표(옛 실행 기록의 근거 문장용)를 둘 다 읽는다."""
    known = GRADE_IDS + PAGE_GRADE_IDS + LEGACY_GRADE_IDS + LEGACY_PAGE_GRADE_IDS
    rules = []
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            r = ElementRule(row["rule_id"].strip(), row["grade_id"].strip(), row["pattern"].strip(),
                            row["grade"].strip(), row["rationale"].strip())
            if r.grade_id not in known:
                raise ValueError(f"{r.rule_id}: 모르는 grade_id {r.grade_id!r}")
            int(r.grade)  # 형식 확인
            rules.append(r)
    return rules


def _lookup(facts: dict, path: str) -> Any:
    cur: Any = facts
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _as_cmp(v: Any, lit: str) -> tuple[Any, Any] | None:
    if isinstance(v, bool) or lit.lower() in ("true", "false"):
        return (bool(v) if isinstance(v, bool) else str(v).lower() == "true"), lit.lower() == "true"
    if isinstance(v, (int, float)):
        try:
            return float(v), float(lit)
        except ValueError:
            return None
    return str(v), lit


def _cond_ok(facts: dict, cond: str) -> bool:
    m = _COND.match(cond)
    if not m:
        raise ValueError(f"규칙 조건을 읽을 수 없음: {cond!r}")
    name, op, lit = m.group(1), m.group(2).strip(), m.group(3)
    v = _lookup(facts, name)
    if v is None:
        return False
    if op == "in":
        return str(v) in {x.strip() for x in lit.split("|")}
    pair = _as_cmp(v, lit)
    if pair is None:
        return False
    a, b = pair
    if op == "=":
        return a == b
    if op == "!=":
        return a != b
    if isinstance(a, bool) or not isinstance(a, float):
        return False
    return {">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b}[op]


def matches(facts: dict, pattern: str) -> bool:
    return all(_cond_ok(facts, c) for c in pattern.split("&"))


def _facts(raw: dict) -> dict:
    """x_ 접두어 필드를 뺀 사실."""
    return {k: v for k, v in raw.items() if not str(k).startswith("x_")}


def _derived(raw: dict) -> dict:
    facts = _facts(raw)
    bbox = raw.get("bbox")
    if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
        facts.update(bbox_x=bbox[0], bbox_y=bbox[1], bbox_w=bbox[2], bbox_h=bbox[3])
        if isinstance(bbox[2], (int, float)) and isinstance(bbox[3], (int, float)):
            facts["bbox_min"] = min(bbox[2], bbox[3])
    fpx = raw.get("font_px")
    if isinstance(fpx, (int, float)) and not isinstance(fpx, bool):
        fw = raw.get("font_weight")
        bold = isinstance(fw, (int, float)) and not isinstance(fw, bool) and fw >= 700
        facts["large_text"] = fpx >= 24 or (bold and fpx >= 18.5)
    kind = str(raw.get("kind", "other"))
    facts["interactive"] = bool(raw["interactive"]) if "interactive" in raw else kind in INTERACTIVE_KINDS
    return facts


def _tri(f: dict, key: str, where: str) -> bool | None:
    """true / false / 모름(null·없음). 그 밖의 값은 오류 (bool("no") = True 같은 변환을 막음)."""
    v = f.get(key)
    if v is None or isinstance(v, bool):
        return v
    raise ValueError(f"{where}: {key}는 true/false/null이어야 함: {v!r}")


def _fields(raw: dict) -> tuple[InputField, ...]:
    """fields가 null이면 '입력 항목이 적혀 있지 않음(모름)'. 엔진에는 항목 0개로 들어간다."""
    out = []
    for i, f in enumerate(raw.get("fields") or []):
        if isinstance(f, dict):
            name = str(f.get("name", f"field{i}"))
            where = f"{raw.get('element_id')}.fields[{name}]"
            out.append(InputField(name=name, sensitive=_tri(f, "sensitive", where),
                                  required=_tri(f, "required", where)))
        else:
            out.append(InputField(name=str(f)))
    return tuple(out)


def _benefit_key(raw: dict) -> str | None:
    b = raw.get("benefit")
    if not isinstance(b, dict):
        return None
    return "|".join(str(b.get(k)) for k in ("type", "amount_krw", "rate_pct", "cap_krw"))


def build_element(raw: dict, idx: int, grades: dict[str, Grade] | None = None) -> Element:
    facts = _derived(raw)
    bbox = raw.get("bbox")
    if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
        y_top = float(bbox[1])
    elif raw.get("y_top_px") is not None:
        y_top = float(raw["y_top_px"])
    else:
        y_top = None
    kind = str(raw.get("kind", "other"))
    text = raw.get("text")
    chars = raw.get("text_chars")
    if chars is None:
        chars = len(text) if isinstance(text, str) else 0
    step = raw.get("step_no")
    dest = raw.get("destination")
    return Element(
        element_id=str(raw["element_id"]),
        order_idx=int(raw.get("order_idx", idx)),
        phase=str(raw.get("phase", "landing")),
        kind=kind,
        y_top_px=y_top,
        sticky=bool(raw.get("sticky", False)),
        is_text=kind in TEXT_KINDS,
        text_chars=int(chars),
        interactive=bool(facts["interactive"]),
        is_cta=kind == "cta" or raw.get("role") == "cta",
        step_no=int(step) if step is not None else None,
        fields=_fields(raw),
        benefit_key=_benefit_key(raw),
        destination=str(dest) if dest is not None else None,
        grades=dict(grades or {}),
    )


def build_page(doc: dict, rules: list[ElementRule]) -> Page:
    if doc.get("schema_version") not in SCHEMA_VERSIONS:
        raise ValueError(f"모르는 요소 사실 schema_version: {doc.get('schema_version')!r} (읽을 수 있음: v0, v1)")
    from pipo import slots   # slots가 이 모듈의 규칙 문법을 쓰므로 여기서 부름
    sg = slots.grade_slots(doc, rules)
    elements = tuple(build_element(e, i, sg.elements.get(str(e["element_id"])))
                     for i, e in enumerate(doc.get("elements") or []))
    ids = [e.element_id for e in elements]
    if len(set(ids)) != len(ids):
        raise ValueError("element_id가 겹침")
    vp = doc.get("viewport") or {}
    height = doc.get("page_height_px")
    if height is None:
        ys = [e.y_top_px for e in elements if e.y_top_px is not None]
        raise ValueError(f"page_height_px가 없음 (요소 최대 y = {max(ys) if ys else None})")
    status, reason = slots.page_status(doc)
    return Page(page_id=str(doc.get("page_id", "page")), page_height_px=float(height),
                viewport_h=float(vp.get("h", 900)), elements=elements, grades=sg.page,
                path_complete=doc.get("capture_status") not in ("partial", "failed"),
                status=status, status_reason=reason,
                unconfirmed_slots=tuple(slots.unconfirmed_slots(doc, sg)),
                privacy_elements=slots.privacy_deciding_elements(doc))


def load_page(page_path: str | Path, rulebook_path: str | Path) -> Page:
    with open(page_path, encoding="utf-8") as f:
        doc = json.load(f)
    return build_page(doc, load_rulebook(rulebook_path))


def page_meta(doc: dict) -> dict:
    """엔진에는 안 들어가는 페이지 정보 (기록·리포트용)."""
    return {
        "schema_version": doc.get("schema_version"),
        "page_id": doc.get("page_id"),
        "harness_version": doc.get("harness_version"),
        "viewport": doc.get("viewport"),
        "sources": list(doc.get("sources") or []),
        "warnings": [str(w) for w in (doc.get("warnings") or [])],
    }


def element_table(page: Page) -> list[dict]:
    """run 폴더 기록용: 요소와 등급."""
    return [{
        "element_id": e.element_id, "order_idx": e.order_idx, "phase": e.phase, "kind": e.kind,
        "y_top_px": e.y_top_px, "sticky": e.sticky, "is_cta": e.is_cta, "interactive": e.interactive,
        "is_text": e.is_text, "text_chars": e.text_chars, "step_no": e.step_no, "destination": e.destination,
        "fields": [{"name": f.name, "sensitive": f.sensitive, "required": f.required} for f in e.fields],
        "grades": {k: {"level": g.level, "rule_id": g.rule_id} for k, g in e.grades.items()},
    } for e in page.elements]


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
