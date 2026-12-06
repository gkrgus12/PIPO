"""장부: 이탈 누적 지분 (명세 3-6)과 실행 요약. 순수 계산."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Iterable, Mapping


def exit_share(events: Iterable[dict], end_type: str | None) -> dict[str, float]:
    """이탈 봇: 0을 넘긴 계기판(M 또는 P)의 감소량을 요소별로 나눈 비율. 이탈이 아니면 빈 dict.

    감소(음수)만 셈. 혜택으로 오른 양은 지분에 넣지 않는다.
    """
    key = {"exit_intent": "dM", "exit_patience": "dP"}.get(end_type or "")
    if key is None:
        return {}
    neg: dict[str, float] = defaultdict(float)
    for e in events:
        d = e[key]
        if d < 0 and e["element_id"] is not None:
            neg[e["element_id"]] += -d
    total = sum(neg.values())
    if total <= 0:
        return {}
    return {k: v / total for k, v in neg.items()}


def summarize(sessions: list[dict], bots: Mapping[str, Mapping] | None = None) -> dict:
    """끝 종류별 비율, 제출·클릭 전환율, 요소별 이탈 수와 이유 축. bots가 있으면 in_target으로 나눠서도.

    기본 전환 지표 = 제출 (결정 D4): primary_metric = "submit", primary_rate = submit_rate.
    - submit_rate: 전환한 비율. funnel이 있으면 마지막 단계 통과(convert_submit), 없으면 참여 CTA 클릭(convert_click).
      경로가 중간까지만 수집된 페이지의 pass_partial(수집 구간 통과)은 넣지 않음
    - participation_click_rate (= click_rate, 옛 키): 참여 CTA를 누른 비율. funnel로 들어간 봇도 포함하므로
      funnel이 있는 페이지에서는 end_counts.convert_click이 0이어도 1.0일 수 있다 (convert_click은 funnel 없는
      페이지에서 클릭으로 끝난 봇만 셈). 보조 지표
    """
    def block(ss: list[dict]) -> dict:
        n = len(ss)
        ends = Counter(s["end_type"] for s in ss)
        per_el: dict[str, dict] = {}
        for s in ss:
            el = s["end_element_id"]
            if s["end_type"] in ("exit_intent", "exit_patience", "deferred") and el is not None:
                d = per_el.setdefault(el, {"exit_intent": 0, "exit_patience": 0, "deferred": 0, "axes": Counter(),
                                           "share_sum": Counter()})
                d[s["end_type"]] += 1
                if s["end_axis"]:
                    d["axes"][s["end_axis"]] += 1
            for k, v in s["exit_share"].items():
                d2 = per_el.setdefault(k, {"exit_intent": 0, "exit_patience": 0, "deferred": 0, "axes": Counter(),
                                           "share_sum": Counter()})
                d2["share_sum"]["exit"] += v
        elements = {}
        for k in sorted(per_el):
            d = per_el[k]
            elements[k] = {
                "exit_intent": d["exit_intent"],
                "exit_patience": d["exit_patience"],
                "deferred": d["deferred"],
                "exit_axes": dict(sorted(d["axes"].items())),
                "exit_share_sum": d["share_sum"].get("exit", 0.0),
            }
        click = (sum(1 for s in ss if s["clicked"]) / n) if n else None
        submit = (sum(1 for s in ss if s["submitted"]) / n) if n else None
        return {
            "n": n,
            "primary_metric": PRIMARY_METRIC,
            "primary_rate": submit,
            "end_counts": {k: ends.get(k, 0) for k in END_ORDER},
            "end_rates": {k: (ends.get(k, 0) / n if n else None) for k in END_ORDER},
            "click_rate": click,                  # 옛 키. participation_click_rate와 같은 값
            "participation_click_rate": click,
            "submit_rate": submit,
            "elements": elements,
        }

    out = {"all": block(sessions)}
    if bots is not None:
        out["in_target"] = block([s for s in sessions if bots[s["persona_uuid"]].get("in_target")])
        out["out_target"] = block([s for s in sessions if not bots[s["persona_uuid"]].get("in_target")])
    return out


PRIMARY_METRIC = "submit"   # 결정 D4 (2026-11-29). 지표 이름이라 숫자 파라미터가 아님
# pass_partial(수집 구간 통과)은 전환이 아님: submit_rate에 들어가지 않는다 (엔진_패치노트.md D11)
END_ORDER = ("convert_click", "convert_submit", "pass_partial", "exit_intent", "exit_patience", "unseen", "deferred")
