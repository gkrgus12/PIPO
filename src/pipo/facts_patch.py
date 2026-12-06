"""사람이 확인한 사실을 요소 사실에 덧붙이는 입력 (schemas/facts_patch_v1.json).

하네스가 읽지 못하는 사실(이미지 안의 문구, 스크립트로 정해지는 것)을 사람이 확인해 JSON 하나로 준다.
- 사실만 덧붙인다. 등급·판단은 적지 않는다 (등급은 규칙표가 매김).
- `page`: 문서 최상위 사실 (min_spend_krw, auth, tasks, conditions, invite, required_hscroll_px, modal_checked, capture_status)
- `elements`: element_id별 요소 사실. dict 값(benefit, urgency_detail, social_proof, modal, label_cues)은 적은 키만 덧씌우고,
  `fields`는 name이 같은 칸에 적은 키만 덧씌운다. 없는 element_id·없는 칸 이름은 오류 (조용히 무시하지 않음).
- `cta_elements`: 사람이 참여 버튼이라고 고른 요소. kind가 button·link인 요소와, 누를 수 있는 것이 든 반복 묶음(kind info,
  `x_repeat.clickable` > 0)만 cta로 바꾼다 (사람이 후보 중에 고른 것). 요소의 종류를 바꾸는 길은 이것 하나뿐이고, `elements`로는
  kind를 바꿀 수 없다. 묶음을 고르면 요소 하나로 들어가고, 버튼 크기·위치·글자 크기·색 대비는 못 잰 것으로 둔다 (apply_patch 주석).
- `not_cta_elements`: 사람이 참여 버튼이 아니라고 표시한 요소. kind가 cta인 요소만 button으로 바꾼다 (하네스가 화면 안에서 내용만
  바꾸는 단추를 참여 버튼으로 읽었을 때). cta_elements보다 먼저 적용된다.
- `answers`: 사실 확인 화면에서 고른 답의 기록. 요소 사실의 `x_confirmed_answers`로 옮겨 리포트가 보여 준다 (계산에 쓰지 않음).
- 덧붙인 결과는 호출한 쪽(harness_adapter.extract)이 page_facts_v1 스키마로 다시 검증한다.
이 모듈은 계산·DB·네트워크를 쓰지 않는다. 같은 입력이면 같은 결과.
"""

from __future__ import annotations

import copy
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

from pipo.resources import resource_path

PATCH_SCHEMA_PATH = resource_path("schemas/facts_patch_v1.json")
CTA_PICK_KINDS = ("button", "link")     # 사람이 참여 버튼으로 고를 수 있는 요소 종류 (누르는 것이지만 하네스가 참여로 보지 않은 것)


def is_group_pick(el: Mapping[str, Any]) -> bool:
    """사람이 참여 버튼으로 고를 수 있는 반복 묶음인가: 하네스가 묶음으로 접은 요소(kind info, x_repeat)이고 안에 누를 수 있는 것이 있음."""
    rep = el.get("x_repeat")
    return el.get("kind") == "info" and isinstance(rep, dict) and isinstance(rep.get("clickable"), int) and rep["clickable"] > 0


def can_pick(el: Mapping[str, Any]) -> bool:
    return el.get("kind") in CTA_PICK_KINDS or is_group_pick(el)


CTA_PICK_UNKNOWN_FROM = ("external", "same_page")   # 고른 요소의 이 목적지는 unknown으로 둠 (apply_patch 주석)
MERGE_KEYS = ("benefit", "urgency_detail", "social_proof", "modal", "label_cues")   # dict 값: 적은 키만 덧씌움


class FactsPatchError(ValueError):
    """사람이 입력한 사실 파일이 형식에 맞지 않거나 요소 사실과 맞지 않음."""


@lru_cache(maxsize=1)
def _validator():
    import jsonschema

    schema = json.loads(PATCH_SCHEMA_PATH.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator(schema)


def validate_patch(patch: Any, origin: str = "facts patch") -> dict:
    errs = sorted(_validator().iter_errors(patch), key=lambda e: [str(x) for x in e.absolute_path])
    if errs:
        shown = "\n".join(f"  - {e.json_path}: {e.message}" for e in errs[:20])
        raise FactsPatchError(f"사람이 입력한 사실 파일이 형식(schemas/facts_patch_v1.json)에 맞지 않음 ({origin}):\n{shown}")
    return patch


def load_patch(path: str | Path) -> dict:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"사람이 입력한 사실 파일이 없음: {p.as_posix()}")
    try:
        doc = json.loads(p.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise FactsPatchError(f"사람이 입력한 사실 파일을 JSON으로 읽을 수 없음 ({p.as_posix()}): {e}") from e
    return validate_patch(doc, p.as_posix())


def apply_patch(facts: Mapping[str, Any], patch: Mapping[str, Any]) -> tuple[dict, int]:
    """요소 사실에 사람이 확인한 사실을 덧붙인 새 dict와 덧붙인 사실 수. 원본은 바꾸지 않는다.

    사실 수 = 최상위 키 수 + 요소마다 바뀐 키 수 (fields는 칸의 키마다, dict 값은 키마다 하나).
    """
    validate_patch(patch)
    out = copy.deepcopy(dict(facts))
    n = 0
    for key, value in (patch.get("page") or {}).items():
        out[key] = copy.deepcopy(value)
        n += 1
    by_id = {e.get("element_id"): e for e in out.get("elements") or [] if isinstance(e, dict)}
    for eid in patch.get("not_cta_elements") or []:
        el = by_id.get(eid)
        if el is None:
            raise FactsPatchError(f"사람이 참여 버튼이 아니라고 표시한 element_id가 요소 사실에 없음: {eid!r}")
        if el.get("kind") != "cta":
            raise FactsPatchError(f"{eid}: 참여 버튼이 아니라고 표시할 수 있는 것은 kind가 cta인 요소뿐 (지금 {el.get('kind')!r})")
        el.update(kind="button", interactive=False, interaction="none")
        ev = el.get("evidence") if isinstance(el.get("evidence"), list) else []
        el["evidence"] = list(ev) + ["사람이 참여 버튼이 아니라고 표시함 (하네스는 cta로 읽음): 화면 안 조작 버튼으로 둠"]
        n += 1
    for eid in patch.get("cta_elements") or []:
        el = by_id.get(eid)
        if el is None:
            raise FactsPatchError(f"사람이 고른 참여 버튼의 element_id가 요소 사실에 없음: {eid!r}")
        if not can_pick(el):
            raise FactsPatchError(f"{eid}: 참여 버튼으로 고를 수 있는 것은 kind가 {'·'.join(CTA_PICK_KINDS)}인 요소와 "
                                  f"누를 수 있는 것이 든 반복 묶음뿐 (지금 {el.get('kind')!r})")
        was = el["kind"]
        group = is_group_pick(el)
        el.update(kind="cta", interactive=True, interaction="tap")
        if not el.get("label"):
            el["label"] = el.get("text")
        ev = el.get("evidence") if isinstance(el.get("evidence"), list) else []
        el["evidence"] = list(ev) + [f"사람이 참여 버튼으로 고름 (하네스는 {was}로 읽음)"]
        if group:
            # 묶음은 버튼 하나가 아니다. 하네스가 잰 상자·글자 크기는 묶음 전체(카드 여러 개를 감싼 상자)의 것이고, 안에 든 버튼 하나하나는
            # 재지 않았다. 묶음의 값을 버튼의 값으로 쓰면 틀린 사실이 되고(높이 수만 px짜리 버튼), 첫 카드의 값이 나머지를 대표한다는
            # 근거도 없으므로 버튼 크기·위치·글자 크기·색 대비를 못 잰 것(null)으로 둔다. 잰 묶음 상자는 x_group_bbox에 남긴다.
            # 위치가 null이면 엔진은 첫 페이지에서 그 요소를 보이는 것으로 본다 (page.py의 bbox 설명, E1-NOPOS).
            el["x_group_bbox"] = el.get("bbox")
            el.update(bbox=None, font_px=None, font_weight=None, fg=None, bg=None, contrast=None)
            if "y_top_pct" in el:
                el["y_top_pct"] = None
            n_in = el["x_repeat"]["clickable"]
            el["evidence"].append(f"반복 묶음(카드 {el['x_repeat'].get('items')}개, 누를 수 있는 것 {n_in}개)을 참여 버튼 하나로 둠: "
                                  "버튼 크기·위치·글자 크기·색 대비는 못 잰 것으로 둠 (묶음 상자는 버튼 하나의 값이 아님)")
        dest = el.get("destination")
        if dest in CTA_PICK_UNKNOWN_FROM:
            # 하네스의 external·same_page는 "주소가 저장한 장 밖·같은 장 안"이라는 뜻일 뿐인데 엔진은 그것을 "참여 아님"으로 읽는다.
            # 사람이 참여 버튼이라고 했으므로 목적지는 "모름"으로 둔다 (어디로 가는지는 이어지는 질문에서 따로 물음). 잰 값은 x_로 남김
            el["x_harness_destination"] = dest
            el["destination"] = "unknown"
            el["evidence"].append(f"목적지를 {dest}에서 unknown으로 둠: 사람이 참여 버튼으로 골랐고, 누른 뒤 어디로 이어지는지는 읽지 못함")
        n += 1
    for eid, add in (patch.get("elements") or {}).items():
        el = by_id.get(eid)
        if el is None:
            raise FactsPatchError(f"사람이 입력한 사실의 element_id가 요소 사실에 없음: {eid!r}")
        changed = []
        for key, value in add.items():
            if key == "fields":
                if not isinstance(value, list) or not isinstance(el.get("fields"), list):
                    raise FactsPatchError(f"{eid}: fields는 입력 칸이 있는 요소에 목록으로 적음")
                by_name = {f.get("name"): f for f in el["fields"]}
                for f in value:
                    name = f.get("name") if isinstance(f, dict) else None
                    if name not in by_name:
                        raise FactsPatchError(f"{eid}: 입력 칸 이름 {name!r}이 요소 사실에 없음 (있는 이름: {sorted(map(str, by_name))})")
                    for k, v in f.items():
                        if k != "name":
                            by_name[name][k] = copy.deepcopy(v)
                            changed.append(f"fields[{name}].{k}")
            elif key in MERGE_KEYS and isinstance(value, dict) and isinstance(el.get(key), dict):
                for k, v in value.items():
                    el[key][k] = copy.deepcopy(v)
                    changed.append(f"{key}.{k}")
            else:
                el[key] = copy.deepcopy(value)
                changed.append(key)
        n += len(changed)
        ev = el.get("evidence") if isinstance(el.get("evidence"), list) else []
        el["evidence"] = list(ev) + [f"사람이 입력한 사실: {', '.join(changed)}"]
    if n:
        out["warnings"] = list(out.get("warnings") or []) + [f"사람이 입력한 사실 {n}개를 덧붙임 (하네스가 읽은 값이 아님)"]
    if isinstance(patch.get("answers"), list):
        # 무엇을 답했는지의 기록 (리포트 표시용). 등급·계산은 이 키를 읽지 않는다
        out["x_confirmed_answers"] = copy.deepcopy(patch["answers"])
    return out, n
