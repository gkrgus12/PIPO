"""사실 확인 화면의 질문과 답 -> 사람이 확인한 사실(schemas/facts_patch_v1.json).

- 묻는 것은 사실뿐이다. 등급·점수는 묻지 않는다 (등급은 규칙표가 매김).
- 질문은 미확인 슬롯(pipo.slots.unconfirmed_slots, 파이프라인과 같은 계산)에서만 나온다.
- 모든 질문의 기본 답은 UNKNOWN("모르겠어요")이고, 그 답은 아무 사실도 덧붙이지 않는다 (추측해 채우지 않음).
- 이 모듈은 Streamlit·DB·네트워크를 쓰지 않는다. 같은 입력이면 같은 결과.
"""
from __future__ import annotations

from typing import Any, Mapping

from pipo.engine.types import SLOTS
from pipo.facts_patch import CTA_PICK_KINDS, FactsPatchError, apply_patch, can_pick, is_group_pick, validate_patch
from pipo.report.slot_names import SLOT_NAMES
from pipo.slots import CONTEXT_LEVEL, PARTICIPATION_KINDS, _leaves_unknown, _slot_targets

UNKNOWN = "unknown"
UNKNOWN_LABEL = "모르겠어요"

SLOT_OF = {sid: no for no, sid, _ in SLOTS}

AUTH_OPTIONS = (("none", "필요 없음"), ("session", "로그인돼 있으면 됨"), ("login", "로그인"),
                ("simple_cert", "간편인증"), ("signup", "회원가입"), ("identity", "본인확인"))
CONTEXT_OPTIONS = (("same_tab", "같은 화면"), ("new_tab", "새 탭"), ("other_site", "다른 사이트"),
                   ("app_open", "앱이 열림"), ("app_install", "앱 설치"))
# 지급 시점: 계약(benefit.paid_after_hours)은 시간 수라서 고른 구간의 끝 값을 적는다. "그 뒤"는 한 달(720시간)을 넘는다는 표시값
PAYOUT_OPTIONS = ((0, "바로"), (24, "하루 안"), (168, "일주일 안"), (720, "한 달 안"), (721, "그 뒤"))
FIELD_OPTIONS = (("required", "필수"), ("optional", "선택"))
# 단계별 입력 칸 묶음의 답: 한 번에 고르거나, 칸마다 고르거나
GROUP_OPTIONS = (("all_required", "전부 필수"), ("all_optional", "전부 선택"), ("each", "하나씩 고르기"))
CONTROL_KO = {"text": "글자 입력", "select": "선택 상자", "checkbox": "체크", "choice": "하나 고르기", "other": "그 밖의 입력"}
CONTEXT_ALL = "ctx_all"          # 버튼 전체에 한 번에 주는 답 (같은 화면). 버튼별 답이 있으면 그 답이 먼저
TASK_KO = (("simple", "간단한 일"), ("short_text", "짧은 글쓰기·공유"), ("long_text", "긴 글쓰기·사진 올리기·만들기"))
CATEGORY_KO = {"none": "개인정보 아님", "low": "닉네임 등", "basic": "이름·이메일", "contact": "전화번호·주소",
               "high": "주민등록번호·금융·생체 정보"}


def _label(e: Mapping[str, Any], limit: int = 40) -> str:
    text = " ".join(str(e.get("label") or e.get("text") or "").split())
    return (text[:limit] + "…") if len(text) > limit else (text or "이름 없는 요소")


def _where(e: Mapping[str, Any]) -> str:
    return f"참여 절차 {e.get('step_no') or '?'}단계" if e.get("phase") == "funnel" else "첫 페이지"


def unconfirmed(facts: Mapping[str, Any], rules: list) -> list[str]:
    """미확인 슬롯 번호. 파이프라인이 경고에 적는 것과 같은 계산 (page.build_page)."""
    from pipo.page import build_page
    return list(build_page(dict(facts), rules).unconfirmed_slots)


CTA_PICK = "cta_pick"            # 참여 버튼 고르기 질문의 id
CTA_NONE = "cta_none"            # "이 중에 없음" 답의 키 (True)
CTA_NONE_LABEL = "이 중에 없음"


def has_landing_cta(facts: Mapping[str, Any]) -> bool:
    """첫 장에 참여 버튼(cta·auth·app_install)이 하나라도 있는가. 없으면 참여 완료를 계산할 수 없다."""
    return any(isinstance(e, dict) and e.get("kind") in PARTICIPATION_KINDS and e.get("phase") == "landing"
               for e in facts.get("elements") or [])


def _box(c: Mapping[str, Any]) -> list | None:
    box = c.get("bbox")
    ok = isinstance(box, (list, tuple)) and len(box) == 4 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in box)
    return list(box) if ok else None


def screen_no(c: Mapping[str, Any], facts: Mapping[str, Any]) -> int | None:
    """그 장의 몇 번째 화면에 있는가: 요소의 위 끝 ÷ 화면 높이 (1부터). 화면에 고정된 것, 자리를 못 잰 것은 None."""
    box, vh = _box(c), float((facts.get("viewport") or {}).get("h") or 0)
    if box is None or not vh or c.get("sticky"):
        return None
    return int(max(0.0, box[1]) // vh) + 1


def _order(c: Mapping[str, Any]) -> list:
    """한 장 안에서 보여 주는 순서: 화면에 고정된 것 먼저, 그다음 페이지에 나오는 순서(위에서 아래, 왼쪽에서 오른쪽). 자리를 못 잰 것은 맨 뒤."""
    box = _box(c)
    return [2, 0.0, 0.0] if box is None else [0 if c.get("sticky") else 1, float(box[1]), float(box[0])]


def _spot(c: Mapping[str, Any], facts: Mapping[str, Any]) -> str:
    """요소가 그 장의 어디에 있는지 (잰 자리 그대로: 몇 번째 화면, 가로 어느 쪽, 고정 여부). 눈에 띄는 정도는 판단하지 않음."""
    box = _box(c)
    if box is None:
        return "자리를 재지 못함"
    vp = facts.get("viewport") or {}
    vw, vh = float(vp.get("w") or 0), float(vp.get("h") or 0)
    if c.get("sticky"):
        side = "화면에 고정"
        if vh:
            side += ", 화면 아래쪽" if box[1] + box[3] / 2 > vh / 2 else ", 화면 위쪽"
    else:
        n = screen_no(c, facts)
        side = f"{n}번째 화면" if n else f"위에서 {box[1]:,.0f}px"
    if vw:
        mid = (box[0] + box[2] / 2) / vw
        side += ", " + ("왼쪽" if mid < 1 / 3 else "오른쪽" if mid > 2 / 3 else "가운데")
    return side


def cta_question(facts: Mapping[str, Any]) -> dict | None:
    """참여 버튼 후보: 하네스가 남긴 후보(x_cta_candidates, 모든 장) 중에 사람이 고른다.

    가장 눈에 띄는 것을 자동으로 고르지 않는다 (눈에 띈다는 것은 판단). 후보는 하네스가 낸 순서 그대로 둔다
    (화면은 찾은 것과 섞어 order = 장 안에서 나오는 순서로 보여 준다).
    found = 첫 페이지에 참여 버튼을 이미 찾았는가. 찾은 페이지에서는 후보가 꺼진 채 있을 뿐이라 답해야 하는 질문이 아니고,
    후보도 없으면 None. 못 찾은 페이지에서는 후보가 없어도 질문을 낸다 (참여 완료를 계산할 수 없다는 안내).
    반복 묶음 후보는 group(카드 수, 안에 든 누를 수 있는 것의 수, 그 앞 몇 개의 글)이 붙는다.
    """
    found = has_landing_cta(facts)
    by_id = {e.get("element_id"): e for e in facts.get("elements") or [] if isinstance(e, dict)}
    items = []
    for c in facts.get("x_cta_candidates") or []:
        e = by_id.get((c or {}).get("element_id"))
        if e is None or not can_pick(e):
            continue
        page_no = int(c.get("page_index") or 0) + 1
        item = {"id": f"cta:{e['element_id']}", "element_id": e["element_id"], "label": _label({"label": c.get("label") or e.get("text")}),
                "page": page_no, "where": f"{page_no}번째 장, {_spot(c, facts)}", "order": _order(c), "screen": screen_no(c, facts),
                "capture": (e.get("x_capture") or {}).get("image"),
                "step": e.get("step_no") if e.get("phase") == "funnel" else None}
        if is_group_pick(e):
            rep = e["x_repeat"]
            item["group"] = {"items": rep.get("items"), "clickable": rep["clickable"], "labels": list(rep.get("labels") or [])}
            item["label"] = f"반복되는 카드 {rep.get('items')}개 묶음"
            item["where"] += f", 안에 누를 수 있는 것 {rep['clickable']:,}개"
        items.append(item)
    if found and not items:
        return None
    if found:
        label = f"참여 버튼 후보 {len(items)}개"
    else:
        label = ("참여 버튼을 찾지 못했습니다. 아래에 참여 버튼이 있으면 골라 주세요." if items
                 else "참여 버튼을 찾지 못했습니다. 참여 버튼으로 볼 만한 후보도 찾지 못했습니다.")
    return {"id": CTA_PICK, "slots": [], "kind": "cta_pick", "title": "참여 버튼", "found": found, "label": label,
            "help": "누르면 참여(신청, 응모, 쿠폰 받기 등)가 시작되는 버튼입니다. 여러 개를 고를 수 있습니다. "
                    "고르지 않으면 참여 완료를 계산할 수 없습니다.",
            "options": [], "items": items}


def cta_title(check: Mapping[str, Any] | None, pick: Mapping[str, Any] | None) -> str:
    """참여 버튼 목록 하나의 이름표: 찾은 것(켜진 채)과 후보(꺼진 채)의 수."""
    return f"참여 버튼 확인 (찾은 것 {len((check or {}).get('items') or [])}개, 후보 {len((pick or {}).get('items') or [])}개)"


def cta_picks(q: Mapping[str, Any] | None, answers: Mapping[str, Any]) -> tuple[str, ...]:
    """고른 참여 버튼의 element_id (후보 순서). "이 중에 없음"을 골랐으면 빈 목록."""
    if not q or answers.get(CTA_NONE) is True:
        return ()
    return tuple(it["element_id"] for it in q["items"] if answers.get(it["id"]) is True)


CTA_CHECK = "cta_check"          # 찾은 참여 버튼 확인 질문의 id
NOT_CTA_LABEL = "참여 버튼이 아님"


def cta_check_question(facts: Mapping[str, Any]) -> dict | None:
    """하네스가 찾은 참여 버튼(kind cta, 모든 장)을 사람이 확인하는 질문. 각 버튼에 "참여 버튼이 아님"을 표시할 수 있다.

    화면 안에서 내용만 바꾸는 단추(넘기는 화살표, 분류 고르기)가 글자 때문에 참여 버튼으로 읽힌 경우를 사람이 바로잡는다.
    로그인·앱 설치 버튼(auth, app_install)은 여기서 다루지 않는다. 찾은 것이 없으면 None.
    """
    items = []
    for e in sorted((e for e in facts.get("elements") or [] if isinstance(e, dict) and e.get("kind") == "cta"),
                    key=lambda e: e.get("order_idx") or 0):
        cap = e.get("x_capture") or {}
        page_no = int(cap.get("page_index") if cap.get("page_index") is not None else (e.get("step_no") or 0)) + 1
        items.append({"id": f"notcta:{e['element_id']}", "element_id": e["element_id"], "label": _label(e),
                      "page": page_no, "where": f"{page_no}번째 장, {_spot(e, facts)}", "order": _order(e), "screen": screen_no(e, facts),
                      "capture": cap.get("image"),
                      "step": e.get("step_no") if e.get("phase") == "funnel" else None})
    if not items:
        return None
    # 이 목록에 없는 참여 버튼(로그인·앱 설치)이 있는 단계: cta를 전부 빼도 참여 버튼이 남는다
    other = sorted({e.get("step_no") for e in facts.get("elements") or [] if isinstance(e, dict) and e.get("phase") == "funnel"
                    and e.get("kind") in PARTICIPATION_KINDS and e.get("kind") != "cta" and e.get("step_no") is not None})
    return {"id": CTA_CHECK, "slots": [], "kind": "cta_check", "title": "참여 버튼 확인", "other_steps": other,
            "label": f"찾은 참여 버튼 {len(items)}개",
            "help": "페이지에서 참여 버튼으로 읽은 것입니다. 참여와 상관없는 버튼(화면 안에서 내용만 넘기는 화살표 등)이 있으면 "
                    "표시해 주세요. 표시한 버튼은 누르는 행동을 계산하지 않습니다.",
            "options": [], "items": items}


def cta_drops(q: Mapping[str, Any] | None, answers: Mapping[str, Any]) -> tuple[str, ...]:
    """사람이 "참여 버튼이 아님"으로 표시한 element_id (화면 순서)."""
    return tuple(it["element_id"] for it in (q or {}).get("items") or [] if answers.get(it["id"]) is True)


def emptied_steps(q: Mapping[str, Any] | None, answers: Mapping[str, Any], pick: Mapping[str, Any] | None = None) -> list[int]:
    """참여 절차의 단계 가운데, 찾은 참여 버튼을 전부 "아님"으로 표시해 참여 버튼이 하나도 남지 않는 단계 번호.

    화면에 알리기만 한다 (분석을 막지 않음). 엔진은 참여 절차의 요소를 순서대로 지나가므로 버튼이 없는 단계에서도 멈추지 않고,
    그 단계의 버튼 누르기 판정(조작 실패, 계속할지 다시 판단)만 빠진다. 첫 페이지는 여기서 다루지 않는다 (참여 버튼 없는 페이지 안내).
    """
    steps: dict[int, list[bool]] = {}
    for it in (q or {}).get("items") or []:
        if it.get("step") is not None:
            steps.setdefault(it["step"], []).append(answers.get(it["id"]) is True)
    kept = set((q or {}).get("other_steps") or [])
    kept |= {it.get("step") for it in (pick or {}).get("items") or [] if it["element_id"] in cta_picks(pick, answers)}   # 그 단계의 후보를 켬
    return sorted(step for step, marks in steps.items() if all(marks) and step not in kept)


def with_cta(facts: Mapping[str, Any], picks, drops=()) -> Mapping[str, Any]:
    """고른 요소를 참여 버튼으로, "아님"으로 표시한 요소를 화면 조작 버튼으로 바꾼 요소 사실 (나머지 질문을 이 사실에서 뽑는다)."""
    if not picks and not drops:
        return facts
    patch: dict[str, Any] = {"schema_version": "facts-patch-v1"}
    if drops:
        patch["not_cta_elements"] = list(drops)
    if picks:
        patch["cta_elements"] = list(picks)
    return apply_patch(facts, patch)[0]


def all_questions(facts: Mapping[str, Any], rules: list, picks=(), drops=()) -> list[dict]:
    """화면에 나오는 질문 전체: 찾은 참여 버튼 확인·참여 버튼 후보(맨 앞, 화면에서는 목록 하나) + 그 답을 반영한 사실에서 나온 나머지 질문."""
    q, chk = cta_question(facts), cta_check_question(facts)
    rest = questions(with_cta(facts, picks if q else (), drops if chk else ()), rules)
    head = [x for x in ((chk, q) if q and q.get("found") else (q, chk)) if x]
    return head + rest


def questions(facts: Mapping[str, Any], rules: list) -> list[dict]:
    """미확인 슬롯 가운데 사람이 답할 수 있는 질문 목록 (화면 순서). 미확인이 아닌 슬롯은 묻지 않는다."""
    missing = set(unconfirmed(facts, rules))
    els = [e for e in facts.get("elements") or [] if isinstance(e, dict)]
    out: list[dict] = []
    # 순서: 결과에 크게 걸리는 것부터 (개인정보·필수 칸, 최소 지출, 조건, 인증, 버튼 이동, 나머지)
    if missing & {"S14", "S16"}:
        groups: dict[str, dict] = {}
        for e in els:
            fields = [f for f in e.get("fields") or [] if isinstance(f, dict)]
            names = [f.get("name") for f in fields]
            for f in fields:
                name = f.get("name")
                # 필수 여부를 못 읽은 칸만. 같은 요소에 이름이 겹치는 칸은 가리킬 수 없어 묻지 않음
                if f.get("required") is None and isinstance(name, str) and name and names.count(name) == 1:
                    where = _where(e)
                    gid = f"fgroup:{e.get('step_no') or 0}" if e.get("phase") == "funnel" else "fgroup:landing"
                    g = groups.setdefault(gid, {"id": gid, "label": where, "items": []})
                    g["items"].append({"id": f"field:{e['element_id']}:{name}", "element_id": e["element_id"], "name": name,
                                       "label": name, "where": where, "control": CONTROL_KO.get(f.get("control")),
                                       "options": [str(o) for o in f.get("options") or []][:6],
                                       "category": CATEGORY_KO.get(f.get("data_category")),
                                       "top": f.get("data_category") == "high"})
        if groups:
            out.append({"id": "fields", "slots": sorted(missing & {"S14", "S16"}), "kind": "fields",
                        "title": "꼭 채워야 하는 칸", "label": "입력 칸은 꼭 채워야 하나요?",
                        "help": "페이지에서 찾았지만 필수인지 읽지 못한 칸입니다. 단계마다 한 번에 고르거나 칸마다 고를 수 있습니다.",
                        "options": list(FIELD_OPTIONS), "group_options": list(GROUP_OPTIONS),
                        "groups": list(groups.values()), "items": [it for g in groups.values() for it in g["items"]]})
    if "S09" in missing:
        out.append({"id": "min_spend", "slots": ["S09"], "kind": "min_spend", "title": "최소 지출",
                    "label": "참여하려면 최소 얼마를 써야 하나요?",
                    "options": [("none", "없음"), ("amount", "금액 입력")]})
    if "S19" in missing:
        seen, cands = set(), []
        for c in facts.get("x_condition_candidates") or []:
            text = " ".join(str((c or {}).get("text") or "").split())
            if text and text not in seen:
                seen.add(text)
                cands.append(text)
        out.append({"id": "conditions", "slots": ["S19"], "kind": "conditions", "title": "참여 조건의 수",
                    "label": "참여 조건은 몇 개인가요?",
                    "help": "참여하거나 혜택을 받기 위해 지켜야 하는 조건의 수입니다. 같은 조건은 한 번만 세고, "
                            "약관의 법정 고지 문구는 세지 않습니다.",
                    "options": [("none", "없음"), ("confirmed", "있음 (개수 입력)")], "candidates": cands})
    if "S15" in missing:
        out.append({"id": "auth", "slots": ["S15"], "kind": "choice", "title": "로그인·본인확인",
                    "label": "로그인이나 본인확인이 필요한가요?",
                    "help": "여러 가지가 필요하면 가장 번거로운 것을 고르세요.", "options": list(AUTH_OPTIONS)})
    if "S17" in missing:
        items = [{"id": f"ctx:{e['element_id']}", "element_id": e["element_id"], "label": _label(e), "where": _where(e)}
                 for e in els if e.get("kind") in PARTICIPATION_KINDS
                 and e.get("context_switch") not in CONTEXT_LEVEL and _leaves_unknown(e)]
        if items:
            out.append({"id": "context", "slots": ["S17"], "kind": "context", "title": "버튼을 누른 뒤의 화면 이동",
                        "label": "버튼을 누르면 어디로 가나요?",
                        "help": "누른 뒤 어디로 가는지 읽지 못한 참여 버튼입니다.",
                        "note": "버튼 하나라도 '모르겠어요'로 남으면 화면 이동 항목 전체를 확인되지 않은 것으로 두고 계산합니다. "
                                "앱 설치로 답한 버튼이 있을 때만 나머지를 몰라도 반영됩니다.",
                        "options": list(CONTEXT_OPTIONS), "items": items})
    if "S18" in missing:
        out.append({"id": "tasks", "slots": ["S18"], "kind": "tasks", "title": "입력 말고 해야 하는 일",
                    "label": "입력 말고 해야 하는 일이 있나요?",
                    "help": "퀴즈, 글쓰기, 사진 올리기처럼 참여하려면 꼭 해야 하는 일입니다.",
                    "options": [("none", "없음"), ("some", "있음 (개수 입력)")]})
    if "S20" in missing and not any(e.get("kind") == "modal" for e in els):
        out.append({"id": "modal", "slots": ["S20"], "kind": "choice", "title": "팝업",
                    "label": "페이지를 열면 뜨는 팝업이 있나요?", "options": [("none", "없음")]})
    if "S23" in missing:
        out.append({"id": "invite", "slots": ["S23"], "kind": "invite", "title": "친구 초대·공유",
                    "label": "친구 초대나 공유가 필요한가요?",
                    "options": [("none", "필요 없음"), ("share", "공유만"), ("invite", "친구 초대 (인원 입력)")]})
    if "S24" in missing:
        ids = [e["element_id"] for e in els if isinstance(e.get("benefit"), dict)
               and e["benefit"].get("paid_after_hours") is None and "reward_delay" in _slot_targets(e)]
        if ids:
            out.append({"id": "payout", "slots": ["S24"], "kind": "choice", "title": "혜택을 받는 시점",
                        "label": "혜택은 언제 받나요?", "help": "참여를 마친 뒤 혜택을 받기까지 걸리는 시간입니다.",
                        "options": [(str(h), name) for h, name in PAYOUT_OPTIONS], "element_ids": ids})
    return out


def field_answer(q: Mapping[str, Any], group: Mapping[str, Any], item: Mapping[str, Any], answers: Mapping[str, Any]) -> str:
    """입력 칸 하나의 답 (required | optional | unknown). 묶음에서 '전부 필수·전부 선택'을 골랐으면 그 답, 아니면 칸의 답."""
    mode = answers.get(group["id"], UNKNOWN)
    if mode == "all_required":
        return "required"
    if mode == "all_optional":
        return "optional"
    v = answers.get(item["id"], UNKNOWN)
    return v if v in ("required", "optional") else UNKNOWN


def context_answer(q: Mapping[str, Any], item: Mapping[str, Any], answers: Mapping[str, Any]) -> str:
    """버튼 하나의 답. 버튼별 답이 있으면 그 답, 없으면 한 번에 고른 답(같은 화면), 둘 다 없으면 unknown."""
    v = answers.get(item["id"], UNKNOWN)
    if v in CONTEXT_LEVEL:
        return v
    return "same_tab" if answers.get(CONTEXT_ALL) == "same_tab" else UNKNOWN


def condition_count(q: Mapping[str, Any], answers: Mapping[str, Any]) -> int:
    """조건 수 = 넣은 숫자 그대로. 페이지에서 찾은 문장(candidates)은 화면에서 읽기만 하고 답에 넣지 않는다."""
    return _int(answers.get("conditions_extra", 0), q["label"])


def migrate_answers(answers: Mapping[str, Any]) -> tuple[dict, int]:
    """옛 형식의 답(조건 후보 문장을 체크한 `cond:...` 키)을 지금 형식으로. (답, 옮긴 체크 수).

    체크한 수를 조건 수(`conditions_extra`)에 더하고 `cond:` 키는 지운다 (조건 수 = 넣은 수 + 체크한 수였음).
    """
    out = {k: v for k, v in answers.items() if not str(k).startswith("cond:")}
    moved = sum(1 for k, v in answers.items() if str(k).startswith("cond:") and v is True)
    if moved:
        base = out.get("conditions_extra", 0)
        out["conditions_extra"] = (int(base) if isinstance(base, (int, float)) and not isinstance(base, bool) else 0) + moved
    return out, moved


def unaskable(facts: Mapping[str, Any], rules: list, qs: list[dict] | None = None) -> list[str]:
    """질문으로 물을 수 없는 미확인 슬롯의 이름 (화면 아래에 이름만 보여 줌)."""
    qs = questions(facts, rules) if qs is None else qs
    asked = {s for q in qs for s in q["slots"]}
    return [SLOT_NAMES[s] for s in unconfirmed(facts, rules) if s not in asked]


def _int(value: Any, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value) or value < 0:
        raise AnswerError(what, "0 이상의 숫자를 입력해 주세요.")
    return int(value)


class AnswerError(ValueError):
    """어느 질문의 답이 문제인지 (화면에 그대로 보여 줌)."""

    def __init__(self, question: str, reason: str) -> None:
        self.question, self.reason = question, reason
        super().__init__(f"「{question}」의 답을 확인해 주세요. {reason}")


def build_patch(qs: list[dict], answers: Mapping[str, Any], note: str | None = None, record: bool = False) -> dict | None:
    """답 -> facts_patch_v1 dict. 모든 답이 "모르겠어요"면 None (덧붙일 사실 없음).

    qs는 all_questions(facts, rules, 고른 참여 버튼)으로 만든 것 (참여 버튼을 고르면 그 버튼의 질문이 qs에 들어 있음).
    answers: 질문 id -> 고른 값. 참여 버튼은 `cta:<element_id>`(bool)와 `cta_none`(bool). 딸린 값은 `<id>_amount`, `tasks_simple|short|long`, `cond:<문장 해시>`(bool),
    `conditions_extra`, `invite_count`, 입력 칸은 묶음 id(`fgroup:<단계>`)와 칸 id, 버튼은 `ctx_all`과 버튼 id.
    record=True면 덧붙일 사실이 없어도 무엇을 답했는지(`answers`)만 담은 패치를 돌려 준다 (리포트 표시용, 계산에 쓰지 않음).
    """
    page: dict[str, Any] = {}
    elements: dict[str, dict] = {}
    picked: tuple[str, ...] = ()
    dropped: tuple[str, ...] = ()
    for q in qs:
        a = answers.get(q["id"], UNKNOWN)
        kind, label = q["kind"], q["label"]
        if kind == "cta_pick":
            picked = cta_picks(q, answers)
        elif kind == "cta_check":
            dropped = cta_drops(q, answers)
        elif kind == "min_spend":
            if a == "none":
                page["min_spend_krw"] = 0
            elif a == "amount":
                amount = _int(answers.get("min_spend_amount"), label)
                if amount <= 0:
                    raise AnswerError(label, "금액을 1원 이상으로 입력하거나 '없음'을 골라 주세요.")
                page["min_spend_krw"] = amount
        elif q["id"] == "auth":
            if a != UNKNOWN:
                # 절차 수는 묻지 않는다: 필요 없음이면 0, 그 밖에는 모름(null)으로 둔다
                page["auth"] = {"type": a, "count": 0 if a == "none" else None}
        elif kind == "fields":
            for g in q["groups"]:
                for it in g["items"]:
                    v = field_answer(q, g, it, answers)
                    if v in ("required", "optional"):
                        elements.setdefault(it["element_id"], {}).setdefault("fields", []).append(
                            {"name": it["name"], "required": v == "required"})
        elif kind == "context":
            for it in q["items"]:
                v = context_answer(q, it, answers)
                if v != UNKNOWN:
                    elements.setdefault(it["element_id"], {})["context_switch"] = v
        elif kind == "tasks":
            if a == "none":
                page["tasks"] = {"simple": 0, "short_text": 0, "long_text": 0}
            elif a == "some":
                t = {k: _int(answers.get(f"tasks_{k}", 0), label) for k in ("simple", "short_text", "long_text")}
                if not any(t.values()):
                    raise AnswerError(label, "해야 하는 일의 개수를 입력하거나 '없음'을 골라 주세요.")
                page["tasks"] = t
        elif kind == "conditions":
            if a == "none":
                page["conditions"] = []
            elif a == "confirmed":
                # 조건은 수만 적는다: 페이지의 문장 원문을 답에 넣지 않음
                conds = [{"type": None, "text": f"직접 확인한 조건 {i + 1} (원문 없음)"} for i in range(condition_count(q, answers))]
                if not conds:
                    raise AnswerError(label, "조건의 개수를 입력해 주세요. 조건이 없으면 '없음'을 골라 주세요.")
                page["conditions"] = conds
        elif q["id"] == "modal":
            if a == "none":
                page["modal_checked"] = True
        elif kind == "invite":
            if a == "none":
                page["invite"] = {"share_required": False, "invite_count": 0, "invitee_action": None}
            elif a == "share":
                page["invite"] = {"share_required": True, "invite_count": 0, "invitee_action": None}
            elif a == "invite":
                count = _int(answers.get("invite_count"), label)
                if count <= 0:
                    raise AnswerError(label, "초대해야 하는 인원을 1명 이상으로 입력해 주세요.")
                page["invite"] = {"share_required": None, "invite_count": count, "invitee_action": None}
        elif q["id"] == "payout":
            if a != UNKNOWN:
                for eid in q["element_ids"]:
                    elements.setdefault(eid, {})["benefit"] = {"paid_after_hours": int(a)}
    if not page and not elements and not picked and not dropped and not (record and qs):
        return None
    patch: dict[str, Any] = {"schema_version": "facts-patch-v1", "note": note or "앱의 사실 확인 화면에서 사람이 답한 내용"}
    if dropped:
        patch["not_cta_elements"] = list(dropped)
    if picked:
        patch["cta_elements"] = list(picked)
    if page:
        patch["page"] = page
    if elements:
        patch["elements"] = elements
    if record:
        patch["answers"] = summary(qs, answers)
    return patch


def _names(items: list, limit: int = 12) -> str:
    names = [str(x) for x in items]
    return ", ".join(names[:limit]) + (f" 외 {len(names) - limit}개" if len(names) > limit else "")


def summary(qs: list[dict], answers: Mapping[str, Any]) -> list[dict]:
    """질문과 고른 답을 사람이 읽는 글로 (리포트의 "직접 확인한 사실" 표). [{question, answer, answered}].

    "모르겠어요"로 둔 질문도 answered=False로 넣는다. 입력 칸은 단계 묶음마다 한 줄. 답이 형식에 안 맞으면 AnswerError.
    """
    rows: list[dict] = []

    def add(question: str, answer: str | None) -> None:
        rows.append({"question": question, "answer": answer or UNKNOWN_LABEL, "answered": answer is not None})

    for q in qs:
        a, kind, title = answers.get(q["id"], UNKNOWN), q["kind"], q.get("title") or q["label"]
        names = dict(q.get("options") or [])
        if kind == "cta_pick":
            if not q["items"]:
                continue                    # 후보가 없으면 답할 것이 없음
            got = [it["label"] for it in q["items"] if it["element_id"] in cta_picks(q, answers)]
            if got or not q.get("found"):   # 참여 버튼을 찾은 페이지의 후보는 켠 것이 있을 때만 적음 (그대로 둔 것은 답이 아님)
                add(title, f"직접 고름 {len(got)}개: {_names(got)}" if got else CTA_NONE_LABEL if answers.get(CTA_NONE) is True else None)
        elif kind == "cta_check":
            got = [it["label"] for it in q["items"] if it["element_id"] in cta_drops(q, answers)]
            if got:                         # 표시한 것이 있을 때만 적음 (그대로 둔 것은 답이 아님)
                add(title, f"{NOT_CTA_LABEL} {len(got)}개: {_names(got)}")
        elif kind == "fields":
            for g in q["groups"]:
                got = {v: [it["name"] for it in g["items"] if field_answer(q, g, it, answers) == v]
                       for v in ("required", "optional", UNKNOWN)}
                parts = ([f"필수 {len(got['required'])}개: {_names(got['required'])}"] if got["required"] else []) \
                    + ([f"선택 {len(got['optional'])}개: {_names(got['optional'])}"] if got["optional"] else [])
                if parts and got[UNKNOWN]:
                    parts.append(f"모르겠어요 {len(got[UNKNOWN])}개: {_names(got[UNKNOWN])}")
                add(f"{title} ({g['label']})", " / ".join(parts) or None)
        elif kind == "context":
            got: dict[str, list] = {}
            for it in q["items"]:
                got.setdefault(context_answer(q, it, answers), []).append(it["label"])
            parts = [f"{names[v]} {len(got[v])}개: {_names(got[v])}" for v, _ in q["options"] if got.get(v)]
            if parts and got.get(UNKNOWN):
                parts.append(f"모르겠어요 {len(got[UNKNOWN])}개: {_names(got[UNKNOWN])}")
            add(title, " / ".join(parts) or None)
        elif kind == "min_spend":
            add(title, "없음" if a == "none" else f"{_int(answers.get('min_spend_amount'), q['label']):,}원" if a == "amount" else None)
        elif kind == "tasks":
            if a == "some":
                t = {k: _int(answers.get(f"tasks_{k}", 0), q["label"]) for k, _ in TASK_KO}
                add(title, ", ".join(f"{ko} {t[k]}개" for k, ko in TASK_KO if t[k]) or None)
            else:
                add(title, "없음" if a == "none" else None)
        elif kind == "conditions":
            if a == "confirmed":
                count = condition_count(q, answers)
                add(title, f"{count}개" if count else None)
            else:
                add(title, "없음" if a == "none" else None)
        elif kind == "invite":
            add(title, f"친구 초대 {_int(answers.get('invite_count'), q['label'])}명" if a == "invite" else names.get(a))
        else:
            add(title, names.get(a))
    return rows


def progress(qs: list[dict], answers: Mapping[str, Any]) -> tuple[int, int]:
    """(답한 질문 수, 질문 수). 입력 칸은 단계 묶음마다 질문 하나로 센다. 형식이 안 맞는 답은 답한 것으로 센다."""
    done = total = 0
    for q in qs:
        if q["kind"] == "cta_pick":
            if not q["items"] or q.get("found"):
                continue                    # 참여 버튼을 찾은 페이지의 후보: 꺼 둔 채가 기본이라 질문 수에 세지 않음
            total += 1
            done += bool(cta_picks(q, answers)) or answers.get(CTA_NONE) is True
        elif q["kind"] == "cta_check":
            continue                        # 확인만 하는 목록: 그대로 두는 것이 기본이라 질문 수에 세지 않음
        elif q["kind"] == "fields":
            for g in q["groups"]:
                total += 1
                done += any(field_answer(q, g, it, answers) != UNKNOWN for it in g["items"])
        elif q["kind"] == "context":
            total += 1
            done += any(context_answer(q, it, answers) != UNKNOWN for it in q["items"])
        else:
            total += 1
            done += answers.get(q["id"], UNKNOWN) != UNKNOWN
    return done, total


_DEPENDENT_KEYS = frozenset({"min_spend_amount", "tasks_simple", "tasks_short_text", "tasks_long_text",
                             "conditions_extra", "invite_count"})


def match_answers(qs: list[dict], answers: Mapping[str, Any]) -> tuple[dict, int]:
    """저장해 둔 답 가운데 지금 질문에 맞는 것만. (맞는 답, 못 불러온 답 수).

    질문 목록이 달라졌을 때(하네스 버전이 바뀌어 요소·칸 이름이 달라짐) 없는 질문의 답은 버린다 (추측해 옮기지 않음).
    못 불러온 수에는 "모르겠어요"가 아닌 답만 센다.
    """
    allowed: dict[str, set | None] = {}
    for q in qs:
        kind = q["kind"]
        if kind == "cta_pick":
            allowed[CTA_NONE] = {True, False}
            for it in q["items"]:
                allowed[it["id"]] = {True, False}
        elif kind == "cta_check":
            for it in q["items"]:
                allowed[it["id"]] = {True, False}
        elif kind == "fields":
            for g in q["groups"]:
                allowed[g["id"]] = {v for v, _ in GROUP_OPTIONS}
                for it in g["items"]:
                    allowed[it["id"]] = {"required", "optional"}
        elif kind == "context":
            allowed[CONTEXT_ALL] = {"same_tab"}
            for it in q["items"]:
                allowed[it["id"]] = {v for v, _ in q["options"]}
        else:
            allowed[q["id"]] = {v for v, _ in q["options"]}
            for extra in {"min_spend": ("min_spend_amount",), "tasks": ("tasks_simple", "tasks_short_text", "tasks_long_text"),
                          "conditions": ("conditions_extra",), "invite": ("invite_count",)}.get(kind, ()):
                allowed[extra] = None
    kept, dropped = {}, 0
    for key, value in answers.items():
        ok = allowed.get(key, False)
        if ok is None or (ok and (value in ok or value == UNKNOWN)):
            kept[key] = value
        elif value not in (UNKNOWN, None, False, 0, "") and key not in _DEPENDENT_KEYS:
            dropped += 1                    # 딸린 값(금액·개수)은 그 질문의 답과 함께 한 번만 셈
    return kept, dropped


def answers_from_patch(qs: list[dict], patch: Mapping[str, Any]) -> tuple[dict, list[str], list[str]]:
    """답 파일(facts_patch_v1) -> 이 페이지의 답. (답, 이 페이지와 안 맞는 점, 알림). 안 맞는 항목은 답에 넣지 않는다.

    조건은 수만 옮긴다. 옛 형식의 답 파일에 조건 문장 원문이 있어도 문장은 버리고 개수만 센다 (알림에 적음).
    """
    validate_patch(dict(patch))
    by_id = {q["id"]: q for q in qs}
    answers: dict[str, Any] = {}
    problems: list[str] = []
    notes: list[str] = []
    page = dict(patch.get("page") or {})

    def ask(qid: str, what: str) -> dict | None:
        if qid not in by_id:
            problems.append(f"{what}: 이 페이지에서는 묻지 않는 항목이라 불러오지 않음")
        return by_id.get(qid)

    for key, value in page.items():
        if key == "min_spend_krw" and (q := ask("min_spend", "최소 지출")):
            answers["min_spend"] = "none" if not value else "amount"
            if value:
                answers["min_spend_amount"] = int(value)
        elif key == "auth" and (q := ask("auth", "로그인·본인확인")):
            kind = (value or {}).get("type")
            if kind in dict(q["options"]):
                answers["auth"] = kind
            else:
                problems.append(f"로그인·본인확인: 고를 수 없는 값 {kind!r}")
        elif key == "tasks" and (q := ask("tasks", "입력 말고 해야 하는 일")):
            counts = {k: int((value or {}).get(k) or 0) for k, _ in TASK_KO}
            answers["tasks"] = "some" if any(counts.values()) else "none"
            answers.update({f"tasks_{k}": n for k, n in counts.items() if any(counts.values())})
        elif key == "conditions" and (q := ask("conditions", "참여 조건의 수")):
            conds = list(value or [])
            answers["conditions"] = "confirmed" if conds else "none"
            if conds:
                answers["conditions_extra"] = len(conds)
            written = sum(1 for c in conds if "(원문 없음)" not in str((c or {}).get("text") or ""))
            if written:
                notes.append(f"옛 형식의 답 파일: 조건 문장 {written}개는 문장을 옮기지 않고 조건 수({len(conds)}개)로만 옮겼습니다.")
        elif key == "modal_checked" and (q := ask("modal", "팝업")):
            if value is True:
                answers["modal"] = "none"
        elif key == "invite" and (q := ask("invite", "친구 초대·공유")):
            count = int((value or {}).get("invite_count") or 0)
            answers["invite"] = "invite" if count else "share" if (value or {}).get("share_required") else "none"
            if count:
                answers["invite_count"] = count
        elif key not in ("min_spend_krw", "auth", "tasks", "conditions", "modal_checked", "invite"):
            problems.append(f"{key}: 사실 확인 화면에서 다루지 않는 항목이라 불러오지 않음")
    pick_ids = {it["element_id"]: it["id"] for it in (by_id.get(CTA_PICK) or {}).get("items") or []}
    for eid in patch.get("cta_elements") or []:
        if eid in pick_ids:
            answers[pick_ids[eid]] = True
        else:
            problems.append(f"참여 버튼 ({eid}): 이 페이지에서는 고를 수 없는 요소")
    drop_ids = {it["element_id"]: it["id"] for it in (by_id.get(CTA_CHECK) or {}).get("items") or []}
    for eid in patch.get("not_cta_elements") or []:
        if eid in drop_ids:
            answers[drop_ids[eid]] = True
        else:
            problems.append(f"참여 버튼 확인 ({eid}): 이 페이지에서 찾은 참여 버튼이 아님")
    fq, cq, pq = by_id.get("fields"), by_id.get("context"), by_id.get("payout")
    field_ids = {it["id"]: g for g in (fq["groups"] if fq else []) for it in g["items"]}
    ctx_ids = {it["id"] for it in (cq["items"] if cq else [])}
    for eid, add in (patch.get("elements") or {}).items():
        for key, value in add.items():
            if key == "fields":
                for f in value:
                    iid = f"field:{eid}:{f.get('name')}"
                    if iid not in field_ids:
                        problems.append(f"입력 칸 '{f.get('name')}': 이 페이지에 없거나 묻지 않는 칸")
                    elif isinstance(f.get("required"), bool):
                        answers[iid] = "required" if f["required"] else "optional"
                        answers[field_ids[iid]["id"]] = "each"
            elif key == "context_switch":
                if f"ctx:{eid}" in ctx_ids and value in CONTEXT_LEVEL:
                    answers[f"ctx:{eid}"] = value
                else:
                    problems.append(f"버튼 이동 ({eid}): 이 페이지에 없거나 묻지 않는 버튼")
            elif key == "benefit" and set(value) == {"paid_after_hours"}:
                if pq and eid in pq["element_ids"] and str(value["paid_after_hours"]) in dict(pq["options"]):
                    answers["payout"] = str(value["paid_after_hours"])
                else:
                    problems.append(f"혜택을 받는 시점 ({eid}): 이 페이지에 없거나 묻지 않는 항목")
            else:
                problems.append(f"{eid}.{key}: 사실 확인 화면에서 다루지 않는 항목이라 불러오지 않음")
    # 묶음의 칸이 모두 같은 답이면 한 번에 고른 것으로 보여 줌
    for g in (fq["groups"] if fq else []):
        got = {answers.get(it["id"], UNKNOWN) for it in g["items"]}
        if got == {"required"} or got == {"optional"}:
            answers[g["id"]] = "all_required" if got == {"required"} else "all_optional"
            for it in g["items"]:
                answers.pop(it["id"], None)
    return answers, list(dict.fromkeys(problems)), notes


# 검증 오류의 경로 -> 질문 (형식 검증에 걸렸을 때 어느 질문인지 알려 줌)
_PATH_QUESTION = (("참여 버튼", CTA_PICK), ("min_spend_krw", "min_spend"), ("auth", "auth"), ("fields", "fields"), ("context_switch", "context"),
                  ("tasks", "tasks"), ("conditions", "conditions"), ("modal_checked", "modal"), ("invite", "invite"),
                  ("benefit", "payout"))


def check_patch(facts: Mapping[str, Any], patch: dict | None, qs: list[dict]) -> tuple[int, list[str]]:
    """(덧붙는 사실 수, 쉬운 말 오류 목록). 형식(facts_patch_v1)과 덧붙인 뒤의 요소 사실(page_facts_v1)을 둘 다 검사."""
    if patch is None:
        return 0, []
    from pipo.harness_adapter import schema_errors
    labels = {q["id"]: q["label"] for q in qs}

    def explain(text: str) -> str:
        for key, qid in _PATH_QUESTION:
            if key in text and qid in labels:
                return f"「{labels[qid]}」의 답을 저장할 수 없습니다. 답을 다시 확인해 주세요."
        return "답을 저장할 수 없습니다. 답을 다시 확인해 주세요."

    try:
        validate_patch(patch)
        merged, n = apply_patch(facts, patch)
    except FactsPatchError as exc:
        return 0, [explain(str(exc))]
    errors = list(dict.fromkeys(explain(path) for path, _ in schema_errors(merged)))
    return n, errors


def auto_read(facts: Mapping[str, Any]) -> list[tuple[str, str]]:
    """자동으로 읽은 내용 (읽기 전용 표시용). (항목, 읽은 값). 못 읽은 것은 "읽지 못함"."""
    els = [e for e in facts.get("elements") or [] if isinstance(e, dict)]
    none = "읽지 못함"
    rows = [("분석한 페이지 수", f"{len(facts.get('sources') or []) or 1}장"), ("찾은 요소 수", f"{len(els)}개")]
    buttons = [e for e in els if e.get("kind") in PARTICIPATION_KINDS]
    rows.append(("참여 버튼", ", ".join(f"{_label(e, 20)} ({_where(e)})" for e in buttons[:12]) or "찾지 못함"))
    spend = facts.get("min_spend_krw")
    rows.append(("최소 지출", none if spend is None else ("없음" if spend == 0 else f"{spend:,.0f}원")))
    auth = (facts.get("auth") or {}).get("type")
    rows.append(("로그인·본인확인", dict(AUTH_OPTIONS).get(auth, none)))
    fields = [(e, f) for e in els for f in e.get("fields") or [] if isinstance(f, dict)]
    req = {True: "필수", False: "선택", None: "필수 여부 읽지 못함"}
    rows.append(("입력 칸", ", ".join(f"{f.get('name')} ({req.get(f.get('required'), none)})" for _, f in fields[:20])
                 + (f" 외 {len(fields) - 20}개" if len(fields) > 20 else "") if fields else "없음"))
    known = [dict(CONTEXT_OPTIONS)[e["context_switch"]] for e in buttons if e.get("context_switch") in CONTEXT_LEVEL]
    rows.append(("버튼을 누른 뒤의 화면 이동", ", ".join(sorted(set(known))) or none))
    conds = facts.get("conditions")
    rows.append(("참여 조건", f"{len(conds)}개" if isinstance(conds, list) else
                 f"{none} (조건으로 보이는 문장 {len(facts.get('x_condition_candidates') or [])}개)"))
    modals = sum(1 for e in els if e.get("kind") == "modal")
    rows.append(("팝업", f"{modals}개" if modals else ("없음" if facts.get("modal_checked") is True else none)))
    inv = facts.get("invite")
    if isinstance(inv, dict):
        n = inv.get("invite_count")
        rows.append(("친구 초대·공유", f"초대 {n}명" if n else ("공유 필요" if inv.get("share_required") else "필요 없음")))
    else:
        rows.append(("친구 초대·공유", none))
    benefits = [e["benefit"] for e in els if isinstance(e.get("benefit"), dict)]
    amounts = [b["amount_krw"] for b in benefits if isinstance(b.get("amount_krw"), (int, float))]
    rates = [b["rate_pct"] for b in benefits if isinstance(b.get("rate_pct"), (int, float))]
    parts = ([f"최대 {max(amounts):,.0f}원"] if amounts else []) + ([f"최대 {max(rates):g}%"] if rates else [])
    rows.append(("혜택", ", ".join(parts) or none))
    return rows
