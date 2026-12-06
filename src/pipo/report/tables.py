"""리포트 표 (순수 함수). 화면(Streamlit)·나중의 웹 화면이 같은 표를 쓰게 여기에 모은다.

- 입력: Repository 읽기 함수가 돌려준 행 (get_run, get_page, get_bots, get_sessions, get_events, candidates)
- 출력: dict 목록 (표 한 줄 = dict 하나). pandas·Streamlit·DB를 import하지 않는다
- 확률·등급은 새로 계산하지 않는다. 엔진이 남긴 세션·이벤트를 세고 묶기만 한다
  (필터 집계는 엔진 장부의 `summarize`를 그대로 다시 부른다)
- 스크린샷은 쓰지 않는다. 이탈 지점은 요소 목록(위→아래 order_idx, 위치 px, 화면 수) 위에 표시한다
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Mapping, Sequence

from pipo.engine.ledger import END_ORDER, summarize
from pipo.engine.types import SLOTS_HIGHER_BETTER
from pipo.engine.walk import PAGE_ELEMENT as PAGE_ROW_ID   # ⓪ 첫인상 이벤트의 element_id

AXES: tuple[str, ...] = ("T1", "T2", "T3", "T4", "T5", "T6", "T7")
MIN_GROUP = 30            # 이 수보다 적은 봇 집단은 비율 대신 이탈 경로 목록
EXIT_TYPES = ("exit_intent", "exit_patience", "deferred")

END_KO = {
    "convert_submit": "제출 전환",
    "convert_click": "클릭 전환 (funnel 없음)",
    "pass_partial": "수집 구간 통과 (전환 아님)",
    "exit_intent": "의향 이탈",
    "exit_patience": "인내 이탈",
    "unseen": "참여 CTA 못 봄",
    "deferred": "미룸",
}
AXIS_KO = {
    "T1": "디지털 숙련도", "T2": "정보 처리 깊이", "T3": "변화 수용도", "T4": "절차 부담 민감도",
    "T5": "충동성", "T6": "혜택 민감도", "T7": "개인정보 우려 성향", "INT": "주제 관심도",
}


# ---------------------------------------------------------------- 실행 머리말

def run_banner(run: Mapping[str, Any]) -> dict[str, Any]:
    """실행 행(get_run) -> 맨 위 경고 띠 내용. 경고 문구는 파이프라인이 남긴 것 그대로 나눠 담는다."""
    cfg = run.get("config") or {}
    warnings = list(cfg.get("warnings") or [])
    keys = list(run.get("placeholder_keys") or [])
    return {
        "has_placeholder": bool(run.get("has_placeholder")),
        "placeholder_count": len(keys),
        "placeholder_keys": keys,
        "unscored_axes": list(cfg.get("unscored_axes") or []),
        "harness": [w for w in warnings if "하네스" in w],
        "short": [w for w in warnings if w.startswith("봇 부족")],
        "other": [w for w in warnings if "하네스" not in w and not w.startswith("봇 부족")],
        "sample_info": cfg.get("sample_info") or {},
    }


def metric_tiles(block: Mapping[str, Any]) -> dict[str, Any]:
    """summarize 블록 -> 기본 지표(제출)·보조 지표(참여 CTA 클릭) 숫자."""
    n = block.get("n") or 0
    sr = block.get("submit_rate")
    cr = block.get("participation_click_rate", block.get("click_rate"))
    return {
        "n": n,
        "submit_rate": sr,
        "submit_count": round(sr * n) if sr is not None else 0,
        "click_rate": cr,
        "click_count": round(cr * n) if cr is not None else 0,
    }


def end_rows(block: Mapping[str, Any]) -> list[dict[str, Any]]:
    """끝 종류 분포 (END_ORDER 순서, 0명인 종류도 포함)."""
    n = block.get("n") or 0
    ends = block.get("end_counts") or {}
    return [{"end_type": k, "label": END_KO[k], "count": int(ends.get(k, 0)),
             "rate": (ends.get(k, 0) / n) if n else None} for k in END_ORDER]


# ---------------------------------------------------------------- 요소 목록

def _screen(y: float | None, vh: float) -> float | None:
    """위치 px -> 몇 번째 화면인지 (1부터, 소수). 첫 화면 맨 위 = 1.0."""
    if y is None or not vh:
        return None
    return 1.0 + float(y) / float(vh)


def element_rows(facts: Mapping[str, Any], block: Mapping[str, Any],
                 sessions: Sequence[Mapping[str, Any]] = ()) -> list[dict[str, Any]]:
    """요소 사실 + summarize 블록 -> 요소 목록 (landing 위→아래, 그다음 funnel 단계 순).

    줄마다 위치(px, 화면 수), 그 요소에서 끝난 봇 수(의향 이탈·인내 이탈·미룸)와 이유 축, 그 요소를 누른 봇 수.
    """
    vh = float((facts.get("viewport") or {}).get("h") or 0)
    per_el = block.get("elements") or {}
    clicks = Counter(s.get("click_element_id") for s in sessions if s.get("clicked"))
    els = sorted(facts.get("elements") or [],
                 key=lambda e: (0 if e.get("phase") == "landing" else 1,
                                e.get("step_no") or 0, e.get("order_idx", 0)))
    rows = []
    if PAGE_ROW_ID in per_el:
        # ⓪ 첫인상(페이지 결함)에서 끝난 봇: 요소가 아니라 페이지 전체 줄로 맨 위에 둠
        els = [{"element_id": PAGE_ROW_ID, "order_idx": -1, "phase": "landing", "kind": "page", "bbox": None}] + els
    for e in els:
        eid = e["element_id"]
        d = per_el.get(eid) or {}
        bbox = e.get("bbox")
        y = bbox[1] if bbox else None
        axes = d.get("exit_axes") or {}
        ex_i, ex_p, de = int(d.get("exit_intent", 0)), int(d.get("exit_patience", 0)), int(d.get("deferred", 0))
        rows.append({
            "order_idx": e.get("order_idx"),
            "element_id": eid,
            "phase": e.get("phase"),
            "step_no": e.get("step_no"),
            "kind": e.get("kind"),
            "sticky": bool(e.get("sticky")),
            "destination": e.get("destination"),
            "y_px": y,
            "height_px": bbox[3] if bbox else None,
            "screen": None if e.get("sticky") else _screen(y, vh),
            "exit_intent": ex_i,
            "exit_patience": ex_p,
            "deferred": de,
            "ended_here": ex_i + ex_p + de,
            "exit_axes": dict(axes),
            "exit_axes_text": axis_text(axes),
            "exit_share_sum": float(d.get("exit_share_sum", 0.0)),
            "clicks": int(clicks.get(eid, 0)),
        })
    return rows


def axis_text(axes: Mapping[str, int]) -> str:
    """{'T4': 280, 'T2': 3} -> 'T4 280 · T2 3' (많은 순)."""
    return " · ".join(f"{k} {v}" for k, v in sorted(axes.items(), key=lambda kv: (-kv[1], kv[0])))


def position_label(row: Mapping[str, Any]) -> str:
    """요소 목록의 위치 칸 문자열."""
    if row.get("element_id") == PAGE_ROW_ID:
        return "페이지 전체 (첫인상)"
    if row.get("phase") == "funnel":
        return f"참여 {row.get('step_no')}단계"
    if row.get("sticky"):
        return "고정 (모든 화면)"
    if row.get("y_px") is None:
        return "위치 없음"
    return f"{row['y_px']:.0f}px · 화면 {row['screen']:.1f}"


def funnel_rows(facts: Mapping[str, Any], sessions: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """참여 단계(funnel)별 들어온 봇·그 단계에서 끝난 봇·지나간 봇. 들어온 수 = 참여 CTA를 누른 봇."""
    steps = sorted((e for e in facts.get("elements") or [] if e.get("phase") == "funnel"),
                   key=lambda e: (e.get("step_no") or 0, e.get("order_idx", 0)))
    if not steps:
        return []
    entered = sum(1 for s in sessions if s.get("clicked"))
    start = entered
    rows = []
    for e in steps:
        eid = e["element_id"]
        here = [s for s in sessions if s.get("clicked") and s.get("end_element_id") == eid
                and s.get("end_type") in EXIT_TYPES]
        ends = Counter(s["end_type"] for s in here)
        out = len(here)
        rows.append({
            "step_no": e.get("step_no"),
            "element_id": eid,
            "kind": e.get("kind"),
            "entered": entered,
            "exit_intent": ends.get("exit_intent", 0),
            "exit_patience": ends.get("exit_patience", 0),
            "deferred": ends.get("deferred", 0),
            "passed": entered - out,
            "entered_rate": (entered / start) if start else None,
            "axes_text": axis_text(Counter(s["end_axis"] for s in here if s.get("end_axis"))),
        })
        entered -= out
    return rows


# ---------------------------------------------------------------- 필터

def bot_attrs(bots: Sequence[Mapping[str, Any]],
              candidates: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """실행의 봇 행(get_bots) + 봇 집단 후보(candidates) -> persona_uuid별 필터 속성."""
    cand = {c["persona_uuid"]: c for c in candidates}
    out = {}
    for b in bots:
        c = cand.get(b["persona_uuid"]) or {}
        out[b["persona_uuid"]] = {
            "in_target": bool(b.get("in_target")),
            "sex": c.get("sex"),
            "age": c.get("age"),
            "levels": dict(c.get("levels") or {}),
            "trait_status": dict(c.get("trait_status") or {}),
        }
    return out


def filter_sessions(sessions: Sequence[Mapping[str, Any]], attrs: Mapping[str, Mapping[str, Any]], *,
                    target: str | None = None, sexes: Iterable[str] | None = None,
                    levels: Mapping[str, Iterable[int]] | None = None,
                    unscored_axes: Iterable[str] = ()) -> list[dict[str, Any]]:
    """조건에 맞는 세션만. target: None|'in'|'out'. levels: {축: 고른 단계}. 미채점 축 조건은 무시."""
    skip = set(unscored_axes)
    sx = set(sexes) if sexes else None
    lv = {ax: set(v) for ax, v in (levels or {}).items() if v and ax not in skip}
    out = []
    for s in sessions:
        a = attrs.get(s["persona_uuid"])
        if a is None:
            continue
        if target == "in" and not a["in_target"]:
            continue
        if target == "out" and a["in_target"]:
            continue
        if sx is not None and a["sex"] not in sx:
            continue
        if any(a["levels"].get(ax) not in want for ax, want in lv.items()):
            continue
        out.append(dict(s))
    return out


def group_block(sessions: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """필터한 세션의 요약 (엔진 장부 summarize의 all 블록 그대로)."""
    return summarize(list(sessions))["all"]


def is_small(n: int) -> bool:
    return n < MIN_GROUP


def exit_paths(sessions: Sequence[Mapping[str, Any]], attrs: Mapping[str, Mapping[str, Any]] | None = None,
               ) -> list[dict[str, Any]]:
    """작은 집단용: 봇마다 누른 CTA → 끝난 요소, 끝 종류, 이유 축, 이탈에 기여한 요소(지분 큰 순)."""
    rows = []
    for s in sessions:
        share = s.get("exit_share") or {}
        top = sorted(share.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
        a = (attrs or {}).get(s["persona_uuid"]) or {}
        rows.append({
            "persona_uuid": s["persona_uuid"],
            "sex": a.get("sex"),
            "age": a.get("age"),
            "in_target": a.get("in_target"),
            "click_element_id": s.get("click_element_id"),
            "end_type": s.get("end_type"),
            "end_label": END_KO.get(s.get("end_type"), s.get("end_type")),
            "end_element_id": s.get("end_element_id"),
            "end_axis": s.get("end_axis"),
            "share_text": " · ".join(f"{k} {v:.0%}" for k, v in top),
            "depth_px": s.get("depth_px"),
        })
    rows.sort(key=lambda r: (END_ORDER.index(r["end_type"]) if r["end_type"] in END_ORDER else 99,
                             r["end_element_id"] or "", r["persona_uuid"]))
    return rows


# ---------------------------------------------------------------- 원본 vs 변형

def compare_runs(base_sessions: Sequence[Mapping[str, Any]], var_sessions: Sequence[Mapping[str, Any]],
                 base_facts: Mapping[str, Any], var_facts: Mapping[str, Any],
                 attrs: Mapping[str, Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """같은 봇 집단으로 변형 전후 비교. 봇은 persona_uuid로 짝짓는다 (두 실행 모두에 있는 봇만)."""
    vb = {s["persona_uuid"]: s for s in var_sessions}
    pairs = [(b, vb[b["persona_uuid"]]) for b in base_sessions if b["persona_uuid"] in vb]
    n = len(pairs)

    def rate(xs: list[bool]) -> float | None:
        return (sum(xs) / len(xs)) if xs else None

    def part(sel) -> dict[str, Any]:
        ps = [(b, v) for b, v in pairs if sel(b["persona_uuid"])]
        sb = rate([bool(b.get("submitted")) for b, _ in ps])
        sv = rate([bool(v.get("submitted")) for _, v in ps])
        return {"n": len(ps), "submit_base": sb, "submit_variant": sv,
                "delta": (sv - sb) if sb is not None and sv is not None else None}

    trans = Counter((b["end_type"], v["end_type"]) for b, v in pairs if b["end_type"] != v["end_type"])
    out = {
        "n_pairs": n,
        "n_base_only": len(base_sessions) - n,
        "n_variant_only": len(var_sessions) - n,
        "all": part(lambda _: True),
        "submit_gained": sum(1 for b, v in pairs if not b.get("submitted") and v.get("submitted")),
        "submit_lost": sum(1 for b, v in pairs if b.get("submitted") and not v.get("submitted")),
        "end_changed": sum(1 for b, v in pairs if b["end_type"] != v["end_type"]),
        "outcome_changed": sum(1 for b, v in pairs
                               if (b["end_type"], b.get("end_element_id")) != (v["end_type"], v.get("end_element_id"))),
        "transitions": [{"from": a, "to": c, "from_label": END_KO.get(a, a), "to_label": END_KO.get(c, c),
                         "count": k} for (a, c), k in sorted(trans.items(), key=lambda kv: (-kv[1], kv[0]))],
    }
    if attrs is not None:
        out["in_target"] = part(lambda u: bool((attrs.get(u) or {}).get("in_target")))
        out["out_target"] = part(lambda u: not (attrs.get(u) or {}).get("in_target"))
    out["elements"] = element_diff(base_facts, summarize([b for b, _ in pairs])["all"],
                                   var_facts, summarize([v for _, v in pairs])["all"])
    return out


def element_diff(base_facts: Mapping[str, Any], base_block: Mapping[str, Any],
                 var_facts: Mapping[str, Any], var_block: Mapping[str, Any]) -> list[dict[str, Any]]:
    """요소별 그 자리에서 끝난 봇 수 차이. 원본 순서, 변형에만 있는 요소는 변형 순서로 뒤에."""
    base = {r["element_id"]: r for r in element_rows(base_facts, base_block)}
    var = {r["element_id"]: r for r in element_rows(var_facts, var_block)}
    order = list(base) + [k for k in var if k not in base]
    rows = []
    for eid in order:
        b, v = base.get(eid), var.get(eid)
        ref = b or v
        nb = b["ended_here"] if b else None
        nv = v["ended_here"] if v else None
        rows.append({
            "element_id": eid,
            "phase": ref["phase"],
            "kind": ref["kind"],
            "position_base": position_label(b) if b else "없음",
            "position_variant": position_label(v) if v else "없음",
            "moved": bool(b and v and (b["y_px"], b["step_no"]) != (v["y_px"], v["step_no"])),
            "only_in": None if (b and v) else ("원본" if b else "변형"),
            "ended_base": nb,
            "ended_variant": nv,
            "delta": (nv or 0) - (nb or 0),
        })
    return rows


# ---------------------------------------------------------------- 봇 한 명 흐름

def bot_trace(events: Iterable[Mapping[str, Any]], persona_uuid: str) -> list[dict[str, Any]]:
    """이벤트 장부에서 봇 한 명의 줄만 (seq 순). M·P는 엔진이 남긴 M_after·P_after 그대로."""
    keys = ("seq", "phase", "element_id", "step", "outcome", "dM", "dP", "M_after", "P_after",
            "axis", "p", "u", "rule_id", "grade_rule_id", "detail", "unknown")
    rows = [{k: e.get(k) for k in keys} for e in events if e.get("persona_uuid") == persona_uuid]
    rows.sort(key=lambda r: r["seq"])
    return rows


def bot_trace_by_element(trace: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """봇 흐름을 요소마다 한 줄로: 그 요소를 지난 뒤의 M·P, 변화량 합, 결정(5_decide·5_end 결과)."""
    rows: list[dict[str, Any]] = []
    for e in trace:
        eid = e.get("element_id")
        key = (e.get("phase"), eid)
        if not rows or (rows[-1]["phase"], rows[-1]["element_id"]) != key:
            rows.append({"phase": e.get("phase"), "element_id": eid, "dM": 0.0, "dP": 0.0,
                         "M_after": None, "P_after": None, "outcomes": [], "decision": None})
        r = rows[-1]
        r["dM"] += float(e.get("dM") or 0.0)
        r["dP"] += float(e.get("dP") or 0.0)
        r["M_after"], r["P_after"] = e.get("M_after"), e.get("P_after")
        if e.get("outcome"):
            r["outcomes"].append(e["outcome"])
        if e.get("step") in ("5_decide", "5_end"):
            r["decision"] = e.get("outcome")
    for r in rows:
        r["outcomes"] = " → ".join(r["outcomes"])
    return rows


# ---------------------------------------------------------------- 지난 실행 목록

def run_choices(runs: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """list_runs 행 -> 고를 수 있는 실행 목록 (최근 순). 변형 실행은 원본 줄에 붙인다."""
    variants: dict[str, Mapping[str, Any]] = {}
    for r in runs:
        if r.get("experiment_id") and (r.get("config") or {}).get("role") == "variant":
            variants[r["experiment_id"]] = r
    rows = []
    for r in runs:
        role = (r.get("config") or {}).get("role")
        if role == "variant":
            continue
        v = variants.get(r.get("experiment_id") or "")
        s = (r.get("summary") or {}).get("all") or {}
        vs = ((v or {}).get("summary") or {}).get("all") or {}
        rows.append({
            "run_id": r["run_id"],
            "variant_run_id": v["run_id"] if v else None,
            "created_at": r.get("created_at"),
            "page_id": r.get("page_id"),
            "variant_page_id": v.get("page_id") if v else None,
            "topic": r.get("topic"),
            "age": f"{r.get('age_lo')}-{r.get('age_hi')}",
            "n_bots": r.get("n_bots"),
            "seed": r.get("seed"),
            "has_placeholder": bool(r.get("has_placeholder")),
            "submit_rate": s.get("submit_rate"),
            "variant_submit_rate": vs.get("submit_rate") if v else None,
        })
    rows.sort(key=lambda x: (x["created_at"] or "", x["run_id"]), reverse=True)
    return rows


# ---------------------------------------------------------------- 고칠 곳 요약 (2026-12-01)

FIELD_BASIS = ("E3-FIELD·E4-FIELD: 필수 입력 항목마다 의향(T7 개인정보 우려 성향)과 인내(T4 절차 부담 민감도)가 줄고, "
               "민감 항목(전화번호·주소·신분증·금융·생체)은 의향 감소가 2배 (설계 가정, 축_정의.md T7)")
QUALITY_KO = {"broken_images": "깨진 이미지", "upscaled_images": "늘려서 흐린 이미지", "h_overflow": "가로 스크롤",
              "text_clipped": "잘린 글", "overlap_pairs": "겹친 글", "placeholder_text": "채우지 않은 글"}


def _problem_text(e: Mapping[str, Any] | None, g: Mapping[str, Mapping[str, Any]], facts: Mapping[str, Any]) -> list[str]:
    """요소 사실 중 등급이 낮은 것만 사람이 읽는 문장으로 (판단 없이 사실과 등급만)."""
    out: list[str] = []
    if e is None:                                   # 페이지 전체
        q = facts.get("quality") or {}
        bad = [f"{QUALITY_KO[k]} {v}개" if not isinstance(v, bool) else QUALITY_KO[k]
               for k, v in q.items() if k in QUALITY_KO and v]
        if bad:
            out.append("결함: " + ", ".join(bad))
        return out
    fields = e.get("fields") or []
    req = [f for f in fields if f.get("required")]
    if req:
        sens = [f["name"] for f in req if f.get("sensitive")]
        out.append(f"필수 입력 {len(req)}개" + (f" (민감 {len(sens)}개: {', '.join(sens)})" if sens else ""))
    ci = g.get("cta_ident")
    if ci and ci["level"] <= 2:
        bb = e.get("bbox")
        out.append(f"버튼 대비 {e.get('contrast')}" + (f", 높이 {bb[3]:.0f}px" if bb else "") + f" (식별성 {ci['level']}등급)")
    rd = g.get("readability")
    if rd and rd["level"] <= 2:
        out.append(f"글 대비 {e.get('contrast')}, 글자 {e.get('font_px')}px (읽기 {rd['level']}등급)")
    un = g.get("unfamiliar")
    if un:
        out.append(f"낯선 참여 방식 {e.get('kind')} ({un['level']}등급)")
    return out


def _low_is_bad(grade_id: str) -> bool:
    """"2등급 이하 = 나쁨"으로 읽어도 되는 등급인가. 24슬롯은 방향이 세 종류라 좋음 방향 슬롯
    (S01~S05, S08, S22)만 해당한다. 옛 6종 기록은 전과 같이 benefit만 뺀다 (엔진_패치노트.md 구현 기록)."""
    if grade_id in SLOTS_HIGHER_BETTER:
        return True
    return grade_id in ("cta_ident", "unfamiliar", "urgency", "readability", "defects")


def fix_list(facts: Mapping[str, Any], grades: Sequence[Mapping[str, Any]], rule_text: Mapping[str, str],
             block: Mapping[str, Any], events: Sequence[Mapping[str, Any]], *, top: int = 5) -> list[dict[str, Any]]:
    """고칠 곳 요약: 이탈 기여가 큰 요소 + 등급이 낮은 요소. 줄마다 사실·근거(규칙 설명)·봇에게 생긴 일.

    - 이탈 기여 = 이탈한 봇마다 계기판(M 또는 P)을 깎은 몫을 요소별로 나눠 더한 값 (exit_share 합, 봇 수 단위)
    - 판단을 새로 하지 않음: 등급은 저장된 element_grade, 근거는 규칙표 rationale 그대로
    """
    els = {e["element_id"]: e for e in facts.get("elements") or []}
    g: dict[str, dict[str, dict]] = {}
    for r in grades:
        g.setdefault(r["element_id"], {})[r["grade_id"]] = dict(r)
    per_el = block.get("elements") or {}
    opfail: Counter = Counter()
    first_hit = set()
    for ev in events:
        if ev.get("step") == "5_decide" and ev.get("outcome") == "cta_op_failed":
            opfail[ev.get("element_id")] += 1
        if ev.get("step") == "0_first" and (ev.get("dM") or 0) < 0:
            first_hit.add(ev.get("persona_uuid"))

    cand = set(per_el) | set(opfail) | {k for k, gg in g.items()
                                        if any(v["level"] <= 2 for gid, v in gg.items() if _low_is_bad(gid))}
    rows = []
    for eid in cand:
        e = els.get(eid)
        if eid != PAGE_ROW_ID and e is None:
            continue
        gg = g.get(eid, {})
        problems = _problem_text(None if eid == PAGE_ROW_ID else e, gg, facts)
        d = per_el.get(eid) or {}
        share = float(d.get("exit_share_sum", 0.0))
        ended = int(d.get("exit_intent", 0)) + int(d.get("exit_patience", 0))
        if not problems and share < 1 and not opfail.get(eid):
            continue
        basis = []
        for gid, v in sorted(gg.items()):
            if not _low_is_bad(gid) or v["level"] > 2:
                continue
            for rid in str(v["rule_id"]).split(";"):
                if rule_text.get(rid):
                    basis.append(f"{rid}: {rule_text[rid]}")
        if e is not None and any(f.get("required") for f in e.get("fields") or []):
            basis.append(FIELD_BASIS)
        effect = []
        if eid == PAGE_ROW_ID and first_hit:
            effect.append(f"봇 {len(first_hit)}명 첫인상에서 의향 감소")
        if share >= 1:
            effect.append(f"이탈 기여 약 {share:.0f}명")
        if ended:
            ax = axis_text(d.get("exit_axes") or {})
            effect.append(f"그 자리에서 끝남 {ended}명" + (f" ({ax})" if ax else ""))
        if opfail.get(eid):
            effect.append(f"버튼을 끝내 못 누른 봇 {opfail[eid]}명")
        where = ("페이지 전체 (첫인상)" if eid == PAGE_ROW_ID else
                 f"{eid} · " + (f"참여 {e.get('step_no')}단계" if e.get("phase") == "funnel" else
                                position_label({"phase": "landing", "y_px": (e.get('bbox') or [None, None])[1],
                                                "sticky": e.get("sticky"),
                                                "screen": _screen((e.get('bbox') or [None, None])[1],
                                                                  float((facts.get('viewport') or {}).get('h') or 0))})))
        rows.append({"element_id": eid, "where": where, "problem": " · ".join(problems) or "—",
                     "basis": " / ".join(basis) or "—", "effect": " · ".join(effect) or "—",
                     "weight": share + opfail.get(eid, 0)})
    rows.sort(key=lambda r: (-r["weight"], r["element_id"]))
    return rows[:top]
