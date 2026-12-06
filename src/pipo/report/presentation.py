"""저장된 봇 기록의 사용자용 집계. 확률 또는 개선 효과 추정 제외."""
from collections import Counter
import re
from pipo.engine.walk import PAGE_ELEMENT
from pipo.report.slot_names import SLOT_NAMES, with_names

TOPICS = {"beauty": "뷰티", "shopping": "쇼핑", "food": "음식", "travel": "여행",
          "game": "게임", "health": "건강", "tech": "기술", "video": "영상",
          "music": "음악", "sports": "스포츠", "reading": "독서", "home": "생활",
          "culture": "문화", "outdoor": "야외 활동", "finance": "금융", "none": "해당 주제 없음"}
KINDS = {"hero": "첫 화면 안내", "benefit": "혜택 안내", "cta": "참여 버튼",
         "button": "버튼", "link": "연결 링크", "text": "본문 안내", "notice": "유의사항",
         "terms": "약관", "guide": "이용 안내", "info": "추가 안내", "form": "정보 입력",
         "input": "정보 입력", "auth": "로그인 및 인증", "app_install": "앱 설치 및 실행",
         "roulette": "룰렛 참여", "mission": "미션 수행", "quiz": "퀴즈 참여",
         "modal": "팝업 안내", "image": "이미지", "decor": "장식 요소", "other": "페이지 요소"}
FIELDS = {"face": "얼굴 정보", "payment_card": "결제 카드", "phone": "전화번호",
          "tel": "전화번호", "address": "주소", "email": "이메일", "password": "비밀번호",
          "id_card": "신분증", "name": "이름"}
REASONS = {"exit_intent": "참여 의향 감소", "exit_patience": "진행 부담 누적",
           "unseen": "참여 버튼 미도달", "deferred": "참여 보류"}


def is_conversion(session):
    return bool(session.get('submitted')) or session.get('end_type') in ('convert_click','convert_submit')


def is_unconfirmed(session):
    return session.get('end_type')=='pass_partial' and not is_conversion(session)


NAME_LIMIT = 46        # 요소 이름의 길이 한도 (글자). 넘으면 줄임표
NAME_LIMIT_LONG = 90   # 줄인 이름이 다른 요소와 같아질 때 쓰는 한도 (visuals.collect)


def full_text(element) -> str:
    """요소의 원래 글 (빈칸만 정리). 리포트에서 마우스를 올리면 보이는 글."""
    return " ".join(str(element.get("label") or element.get("text") or "").split())


def squeeze(text: str) -> str:
    """바로 이어서 되풀이되는 말을 한 번만 남김. "카드정보선택 카드정보선택 브랜드" -> "카드정보선택 브랜드".
    띄어 쓴 낱말 단위로, 같은 낱말 묶음이 곧바로 다시 나올 때만 지운다 (떨어져 다시 나오는 말은 뜻이 다를 수 있어 둠)."""
    words = text.split()
    i = 0
    while i < len(words):
        for size in range((len(words) - i) // 2, 0, -1):
            if words[i:i + size] == words[i + size:i + 2 * size]:
                del words[i + size:i + 2 * size]
                break
        else:
            i += 1
    return " ".join(words)


def element_name(element, limit: int = NAME_LIMIT):
    label = element.get("label") or element.get("text")
    if label and label.strip():
        text = squeeze(" ".join(label.split()))
        return text[:limit] + ("…" if len(text) > limit else "")
    names = []
    for field in element.get("fields") or []:
        name = FIELDS.get(field.get("type")) or FIELDS.get(field.get("name"))
        if name and name not in names:
            names.append(name)
    if names:
        return ", ".join(names) + " 입력"
    return KINDS.get(element.get("kind"), "페이지 요소")


def position(element, facts):
    if element.get("phase") == "funnel":
        return f"참여 절차 {element.get('step_no') or '?'}단계"
    if element.get("sticky"):
        return "화면 고정 영역"
    bbox = element.get("bbox")
    if bbox and facts.get("page_height_px"):
        ratio = bbox[1] / facts["page_height_px"]
        return "페이지 상단" if ratio < .3 else "페이지 중간" if ratio < .7 else "페이지 하단"
    return "페이지 내 위치 미확인"


def review_action(element, reason):
    if reason == "unseen":
        return "참여 버튼 위치와 앞선 콘텐츠 길이 비교 검토"
    kind = element.get("kind")
    if kind == "auth":
        return "로그인 필요 시점과 인증 단계 수 비교 검토"
    if kind == "app_install":
        return "앱 이동 전 혜택 안내와 설치 절차 비교 검토"
    if any(f.get("required") for f in element.get("fields") or []):
        return "필수 입력 항목 축소와 단계 분리 비교 검토"
    if kind in ("text", "notice", "terms", "guide"):
        return "안내 분량과 핵심 혜택의 배치 순서 비교 검토"
    return "앞선 요소와 해당 구간의 모의 행동 기록 확인"


IMAGE_NOTE_MIN = 3     # 이미지 안내를 보여 주는 최소 장수 (설계 가정: 그보다 적으면 안내하지 않음)


def image_note(facts) -> str | None:
    """이미지 안의 글은 읽지 않는다는 안내 한 줄. 내용 영역의 이미지(하네스 image_stats)가 적거나 기록이 없으면 None."""
    pages = (facts.get("image_stats") or {}).get("pages") or []
    n = sum(int(p.get("count") or 0) for p in pages if isinstance(p, dict))
    if n < IMAGE_NOTE_MIN:
        return None
    return f"이 페이지에는 이미지가 {n:,}장 있습니다. 이미지 안에 적힌 글은 읽지 않습니다."


def style_note(facts) -> str | None:
    """화면 모양 정보가 일부 빠진 저장본이라는 안내 한 줄 (하네스 x_style, 판정 warn인 장이 있을 때). 없으면 None.
    표시만 한다: 판정은 하네스가 잰 값과 정해 둔 기준(설계 가정)으로 이미 했고, 계산에는 쓰지 않는다."""
    pages = [p for p in (facts.get("x_style") or {}).get("pages") or [] if isinstance(p, dict) and p.get("verdict") == "warn"]
    if not pages:
        return None
    where = ", ".join(f"{int(p.get('page_index') or 0) + 1}번째 장 {round(100 * int(p.get('lost') or 0) / max(1, int(p.get('classed') or 0)))}%" for p in pages)
    return (f"이 저장본에는 화면 모양 정보가 일부 빠져 있습니다 (스타일 규칙에 걸리지 않고 기본 모양 그대로인 요소: {where}). "
            "그 부분의 버튼 크기·위치·색은 원래 페이지와 다를 수 있습니다.")


DOMINANT_SHARE = 0.8   # 요소 하나가 첫 페이지 높이에서 차지하는 비율이 이 값 이상이면 안내 (설계 가정: "대부분" = 5분의 4)


def dominant_note(facts) -> str | None:
    """첫 페이지의 요소 하나가 페이지 높이의 대부분이면 요소별 숫자가 나뉘지 않는다는 안내 한 줄. 아니면 None.
    표시만 한다 (숨기거나 막지 않음). 잰 상자와 페이지 높이만 보고, 사람이 참여 버튼으로 고른 묶음은 잰 묶음 상자(x_group_bbox)로 본다."""
    try:
        height = float(facts.get("page_height_px") or 0)
    except (TypeError, ValueError):
        return None
    if height <= 0:
        return None
    for e in facts.get("elements") or []:
        if not isinstance(e, dict) or e.get("phase", "landing") != "landing":
            continue
        box = e.get("bbox") or e.get("x_group_bbox")
        if not (isinstance(box, (list, tuple)) and len(box) == 4 and isinstance(box[3], (int, float)) and not isinstance(box[3], bool)):
            continue
        if box[3] / height >= DOMINANT_SHARE:
            what = "반복되는 묶음 하나" if isinstance(e.get("x_repeat"), dict) else "요소 하나"
            return f"이 페이지는 {what}가 대부분이라 요소별 숫자가 나뉘지 않습니다 (첫 페이지 높이의 {round(100 * box[3] / height)}%)."
    return None


# 찾은 참여 버튼이 전부 이 화면 수보다 더 스크롤해야 닿는 곳에만 있으면 알린다 (설계 가정).
# 새로 정한 값이 아니라 규칙표 S04(참여 버튼까지의 거리)의 가장 낮은 단계 경계와 같은 값이다: "3화면 초과 = 1단계".
# 재는 방법도 S04와 같다 (pipo.slots.element_slot_facts 의 scroll_screens: 버튼 아래 끝이 보이려면 필요한 스크롤 ÷ 화면 높이).
CTA_LOW_SCREENS = 3.0
CTA_LOW_NOTE = "참여 버튼이 페이지 아래쪽에서만 찾아졌습니다. 위쪽에 참여 버튼이 더 있는지 확인해 주세요."


def cta_low_note(facts, picks=(), drops=()) -> str | None:
    """참여 버튼이 틀렸을 가능성을 알리는 한 줄. 판단이 아니라 잰 자리로만 정한다. 아니면 None. 알리기만 하고 막지 않는다.

    조건 (둘 다): ① 첫 페이지의 참여 버튼(kind cta)이 전부 CTA_LOW_SCREENS 화면보다 더 스크롤해야 닿는 곳에 있다.
    ② 그 가운데 가장 위의 것보다 위에 참여 버튼 후보(x_cta_candidates, 첫 페이지)가 있다.
    자리를 못 잰 참여 버튼(사람이 고른 반복 묶음 등)이 하나라도 있으면 "전부 아래쪽"이라고 할 수 없어 알리지 않는다.
    picks·drops: 사실 확인 화면에서 지금 켠 후보와 끈 버튼 (요소 사실을 복사하지 않고 반영). 리포트는 이미 반영된 사실을 넘긴다."""
    from pipo.slots import element_slot_facts
    try:
        vh = float((facts.get("viewport") or {}).get("h") or 0)
    except (TypeError, ValueError):
        return None
    if vh <= 0:
        return None
    picks, drops = set(picks), set(drops)
    els = [e for e in facts.get("elements") or [] if isinstance(e, dict) and e.get("phase", "landing") == "landing"]
    ctas = [e for e in els if (e.get("kind") == "cta" and e.get("element_id") not in drops) or e.get("element_id") in picks]
    if not ctas:
        return None
    tops = []
    for e in ctas:
        depth = element_slot_facts(e, vh).get("scroll_screens")
        if depth is None or depth <= CTA_LOW_SCREENS:
            return None
        tops.append(float(e["bbox"][1]))
    live = {e.get("element_id") for e in ctas}
    for c in facts.get("x_cta_candidates") or []:
        if not isinstance(c, dict) or int(c.get("page_index") or 0) != 0 or c.get("element_id") in live:
            continue
        box = c.get("bbox")
        if isinstance(box, (list, tuple)) and len(box) == 4 and isinstance(box[1], (int, float)) and box[1] < min(tops):
            return CTA_LOW_NOTE
    return None


NO_CTA_TITLE = "참여 버튼을 찾지 못해 참여 완료를 계산할 수 없습니다"
NO_CTA_BODY = ("가상 사용자 전원이 이탈했다는 뜻이 아닙니다. 첫 페이지에서 참여 버튼이 정해지지 않아 버튼을 누르는 행동을 계산하지 못했습니다. "
               "아래 숫자 가운데 읽기와 스크롤 기록만 참고하세요. 사실 확인 화면에서 참여 버튼을 고르면 참여 완료가 계산됩니다.")


NO_CTA_SPLIT = "참여 버튼이 없어 이탈 사유를 나누지 않았습니다."


def no_cta(facts) -> bool:
    """첫 페이지에 참여 버튼(cta·auth·app_install)이 하나도 없는가 (사람이 고른 것 포함해서). 요소 사실이 비어 있으면 False."""
    els = [x for x in facts.get("elements") or [] if isinstance(x, dict)]
    return bool(els) and not any(x.get("kind") in ("cta", "auth", "app_install") and x.get("phase", "landing") == "landing" for x in els)


def disabled_note(facts) -> str | None:
    """꺼진 상태로 저장된 참여 버튼의 색 대비는 재지 못했다는 안내 한 줄 (하네스 disabled 사실). 없으면 None.
    표시만 한다: 대비 값을 사람에게 묻지 않고, 계산에도 쓰지 않는다 (그 버튼의 색 대비는 미확인으로 남음)."""
    n = sum(1 for e in facts.get("elements") or [] if isinstance(e, dict) and e.get("disabled") is True
            and e.get("kind") in ("cta", "auth", "app_install"))
    if not n:
        return None
    return f"꺼진 상태로 저장된 버튼 {n:,}개의 색 대비는 재지 못했습니다. 입력을 채우기 전의 색이라 누를 수 있을 때의 색과 다를 수 있습니다."


def build_report(facts, sessions, run, group="전체 집단"):
    sessions = list(sessions)
    n = len(sessions)
    clicked = sum(bool(s.get("clicked")) for s in sessions)
    completed = sum(is_conversion(s) for s in sessions)
    unconfirmed = sum(is_unconfirmed(s) for s in sessions)
    stopped = [s for s in sessions if not is_conversion(s) and not is_unconfirmed(s)]
    elements = {e["element_id"]: e for e in facts.get("elements") or []}
    groups = {}
    for session in stopped:
        eid = session.get("end_element_id")
        if session.get("end_type") == "unseen":
            eid = "__unseen"
        elif eid is None:
            eid = "__unlocated"
        groups.setdefault(eid, []).append(session)
    locations = []
    for eid, rows in groups.items():
        element = elements.get(eid, {})
        reasons = Counter(s.get("end_type") for s in rows)
        reason = reasons.most_common(1)[0][0]
        if eid == "__unseen":
            title, where = "참여 버튼 도달 전 이탈", "정확한 이탈 위치 미기록"
        elif eid == "__unlocated":
            title, where = "위치 기록 없이 종료", "특정 종료 위치 미확인"
        elif eid == PAGE_ELEMENT:
            # 페이지 단위 기록: 클릭 전이면 첫인상, 클릭 뒤면 참여를 마치기 직전의 판단 (참여 절차를 걷지 않은 페이지, D20)
            after = sum(bool(s.get("clicked")) for s in rows) * 2 > len(rows)
            title, where = ("참여 버튼을 누른 뒤", "특정 요소가 아닌 페이지 단위 기록") if after else ("페이지 첫인상", "페이지 전체")
        elif not element:
            title, where = "종료 지점 정보 부족", "페이지 요소 대조 필요"
        else:
            title, where = element_name(element), position(element, facts)
        locations.append({"id": eid, "name": title, "position": where, "count": len(rows),
                          "rate": len(rows) / n if n else None,"kind":element.get('kind'),
                          "clicked_before_exit":sum(bool(s.get('clicked')) for s in rows),
                          "reason": REASONS.get(reason, "기타 종료"),
                          "action": review_action(element, reason),
                          "text": element.get("text") or element.get("label") or "텍스트 기록 없음",
                          "full": full_text(element) if element else "",
                          "reasons": [{"name": REASONS.get(k, "기타 종료"), "count": v}
                                      for k, v in reasons.most_common()]})
    locations.sort(key=lambda x: (-x["count"], str(x["id"])))
    counts = Counter(s.get("end_type") for s in stopped)
    outcomes = [{"name": "참여 완료", "count": completed}]
    outcomes += [{"name": REASONS.get(k, "기타 종료"), "count": v} for k, v in counts.most_common()]
    if unconfirmed:outcomes.append({'name':'후속 경로 미확인','count':unconfirmed})
    at = Counter(s.get("end_element_id") for s in stopped)
    page_map = [{"name": element_name(e), "position": position(e, facts),
                 "count": at.get(e["element_id"], 0), "id": e["element_id"]}
                for e in sorted(elements.values(), key=lambda e: (e.get("phase") == "funnel",
                                                                 e.get("step_no") or 0, e.get("order_idx", 0)))]
    total = int(run.get("n_bots") or len(sessions))
    cfg = run.get("config") or {}
    raw_warnings = cfg.get("warnings") or []
    warnings = [with_names(w) for w in raw_warnings]     # 보여 줄 때만 슬롯 번호 옆에 쉬운 이름 (저장된 문구는 그대로)
    # 계산에서 빠진 미확인 항목: 실행 기록의 engine_info, 없으면(옛 실행) 경고 문구에서 읽음
    slots = (cfg.get("engine_info") or {}).get("unconfirmed_slots")
    if slots is None:
        slots = [s for w in raw_warnings if "미확인 슬롯" in str(w) for s in re.findall(r"\bS\d\d\b", str(w))]
    unconfirmed_names = [SLOT_NAMES.get(s, s) for s in dict.fromkeys(slots)]
    manual = str(facts.get("harness_version") or "").startswith("manual")
    # 사람이 확인해 덧붙인 사실 수: facts_patch.apply_patch가 경고에 남긴 문구에서 읽음
    confirmed = next((int(m.group(1)) for m in (re.search(r"사람이 입력한 사실 (\d+)개", str(w)) for w in raw_warnings) if m), 0)
    # 무엇을 답했는지: 사실 확인 화면이 남긴 기록 (facts_patch의 answers -> x_confirmed_answers). 옛 실행에는 없음(None)
    # 실행에 붙은 기록이 먼저 (2026-12-06부터). 같은 페이지를 다른 답으로 다시 돌려도 그 실행의 답이 나온다. 옛 실행은 페이지의 기록
    record = cfg.get("confirmed_answers") if "confirmed_answers" in cfg else facts.get("x_confirmed_answers")
    answers = [r for r in record if isinstance(r, dict) and r.get("question")] if isinstance(record, list) else None
    heading = next((e.get("text") for e in elements.values() if e.get("kind") == "hero" and e.get("text")), None)
    return {"n": n, "total": total, "clicked": clicked, "completed": completed,"unconfirmed":unconfirmed,"exited":len(stopped),
            "reach_exited":sum(s.get('end_type')=='unseen' for s in stopped),
            "before_click": sum(not s.get("clicked") for s in stopped),
            "after_click": sum(bool(s.get("clicked")) for s in stopped),
            "rate": completed / n if n else None, "group": group,
            "locations": locations, "outcomes": outcomes, "page_map": page_map,
            "topic": TOPICS.get(run.get("topic"), run.get("topic") or "미설정"),
            "age": f"{run.get('age_lo', '?')}-{run.get('age_hi', '?')}세",
            "page": str(facts.get("page_id") or "분석 페이지").split("@")[0],
            "title": " ".join(heading.split())[:72] if heading else "입력 페이지",
            "seed": run.get("seed"), "run_id": run.get("run_id"),
            "completion_label": "참여 완료" if any(e.get("phase")=="funnel" for e in elements.values()) else "참여 버튼 클릭 전환",
            "placeholder": bool(run.get("has_placeholder")),
            "placeholder_keys": list(run.get("placeholder_keys") or []),
            "unscored": list(cfg.get("unscored_axes") or []), "warnings": warnings,
            "manual": manual, "small": n < 30, "confirmed_facts": confirmed, "confirmed_answers": answers, "image_note": image_note(facts), "style_note": style_note(facts), "dominant_note": dominant_note(facts), "cta_low_note": cta_low_note(facts), "disabled_note": disabled_note(facts), "no_cta": no_cta(facts), "unconfirmed_names": unconfirmed_names,
            "steps": [{"name": "페이지 방문", "count": n},
                      {"name": "참여 버튼 클릭", "count": clicked},
                      {"name": "참여 완료", "count": completed}]}
