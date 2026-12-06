"""PIPO 마케터 화면 (Streamlit 로컬 앱).

실행: python -I -X utf8 -m pipo app
      (저장소 안에서는 python -I -X utf8 -m streamlit run app/streamlit_app.py 도 됨 — 이 파일을 부르는 얇은 진입 파일)

이 파일은 패키지 안(`pipo.app.streamlit_app`)에 있어 `pip install` 설치본에서도 찾는다.
streamlit이 이 파일을 직접 돌리면 `__name__ == "__main__"`이라 맨 아래에서 `main()`을 부르고,
진입 파일(app/streamlit_app.py)은 import 뒤 `main()`을 부른다 (rerun마다 다시 그리도록 함수로 둠).

규칙
- 실행은 `pipo.pipeline.run_simulation()` 한 번. 읽기는 `pipo.store` Repository 읽기 함수만
- 표 계산은 `pipo.report.tables`·`pipo.report.multiseed`의 순수 함수만. 이 파일 안에서 확률·등급을 계산하지 않는다
- 리포트는 같은 페이지 버전의 실제 캡처와 요소별 로그를 표시. 이미지는 엔진 점수 판단에 사용하지 않음
- 무채색·평면, 강조색 하나 (ACCENT)
"""

from __future__ import annotations

import hashlib
import logging
import os
import secrets
from importlib import import_module
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from pipo.contracts import PageSource, RunRequest
from pipo.env import getenv
from pipo.harness_adapter import FactsValidationError, HarnessUnavailableError
from pipo.params import ParamsTBDError
from pipo.pipeline import PipelineError, run_simulation
from pipo.report import multiseed as M
from pipo.report import tables as T
from pipo.paths import default_db_path
from pipo.resources import repo_root
from pipo.store import StoreError, open_store

# 저장소에서 돌면 PIPO 폴더, 설치본이면 현재 폴더 (상대경로·fixtures/ 목록의 기준)
ROOT = repo_root() or Path.cwd()
# 색: 강조색 하나 + 무채색 (dataviz 검증: 강조색↔진회색 CVD ΔE 21.3)
ACCENT = "#171717"
INK = "#171717"
INK_2 = "#555555"
INK_3 = "#777777"
GRID = "#dddddd"
SURFACE = "#fafafa"
END_COLOR = {"exit_intent": ACCENT, "exit_patience": INK_2, "deferred": INK_3}
EXIT_KO = {"exit_intent": "의향 이탈", "exit_patience": "인내 이탈", "deferred": "미룸"}

# ---------------------------------------------------------------- 공통

def _pct(x) -> str:
    return "—" if x is None else f"{x * 100:.1f}%"


def _pp(x) -> str:
    return "—" if x is None else f"{x * 100:+.1f}%p"


def _axis_theme(chart: alt.Chart) -> alt.Chart:
    return (chart.configure_view(strokeWidth=0)
            .configure_axis(gridColor=GRID, domainColor=GRID, tickColor=GRID, labelColor=INK_2,
                            titleColor=INK_2, labelFontSize=11, titleFontSize=11, titleFontWeight="normal")
            .configure_legend(labelColor=INK_2, titleColor=INK_2, orient="top", labelFontSize=11,
                              titleFontSize=11, titleFontWeight="normal", symbolType="square")
            .configure(background=SURFACE))


@st.cache_data(show_spinner=False)
def db_status(db: str) -> dict:
    p = Path(db)
    if not p.exists():
        return {"exists": False, "pools": [], "error": None}
    try:
        repo = open_store(p)
        try:
            pools = repo.list_pools()
        finally:
            repo.close()
    except Exception as e:  # noqa: BLE001 — 화면에 그대로 보여 줌
        return {"exists": True, "pools": [], "error": str(e)}
    return {"exists": True, "pools": [{k: m.get(k) for k in ("pool_version", "row_count", "axes", "topics")}
                                       for m in pools], "error": None}


@st.cache_data(show_spinner=False)
def load_run(db: str, run_id: str) -> dict:
    """실행 하나의 저장 행을 모두 읽는다 (실행은 바뀌지 않으므로 캐시)."""
    repo = open_store(db)
    try:
        run = repo.get_run(run_id)
        if run is None:
            raise StoreError(f"실행이 없음: {run_id}")
        facts = repo.get_page(run["page_id"])
        grades = repo.get_grades(run["page_id"], rulebook_version=run.get("rulebook_version"))
        bots = repo.get_bots(run_id)
        sessions = repo.get_sessions(run_id)
        sv = (run.get("config") or {}).get("sampling") or {}
        cands = (run.get("config") or {}).get("cohort_snapshot")
        if cands is None:
            cands = repo.candidates((run["age_lo"], run["age_hi"]), sigma=float(sv.get("age_sigma", 5)),
                                    k=float(sv.get("candidate_range_sigma", 3)), pool_version=run["pool_version"],
                                    topic=run.get("topic"))
    finally:
        repo.close()
    return {"run": run, "facts": facts, "grades": grades, "bots": bots, "sessions": sessions,
            "attrs": T.bot_attrs(bots, cands)}


@st.cache_data(show_spinner=False)
def rule_texts(path: str) -> dict[str, str]:
    """규칙 번호 -> 규칙표 근거 문장 (화면에 근거로 보여 주기만 함, 등급은 다시 매기지 않음)."""
    from pipo.page import load_rulebook
    try:
        return {r.rule_id: r.rationale.removeprefix("설계 가정: ") for r in load_rulebook(path)}
    except OSError:
        return {}


def _rulebook_path(run: dict) -> str:
    p = (((run.get("config") or {}).get("inputs") or {}).get("rulebook") or {}).get("path")
    if p and Path(p).exists():
        return p
    return str(ROOT / "config" / "element_rulebook_v1.csv")


@st.cache_data(show_spinner=False)
def load_run_row(db: str, run_id: str) -> dict:
    """여러 seed 요약용: 실행 행과 요소 사실만 (봇·세션은 읽지 않음)."""
    repo = open_store(db)
    try:
        run = repo.get_run(run_id)
        if run is None:
            raise StoreError(f"실행이 없음: {run_id}")
        return {"run": run, "facts": repo.get_page(run["page_id"])}
    finally:
        repo.close()


@st.cache_data(show_spinner=False)
def load_events(db: str, run_id: str) -> list[dict]:
    repo = open_store(db)
    try:
        return repo.get_events(run_id)
    finally:
        repo.close()


@st.cache_data(show_spinner=False, ttl=5)
def load_run_list(db: str) -> list[dict]:
    repo = open_store(db)
    try:
        runs=[r for r in repo.list_runs() if (r.get('config') or {}).get('role') not in
              ('validation_baseline','validation_revision','imported_baseline')]
        return T.run_choices(runs)
    finally:
        repo.close()


# ---------------------------------------------------------------- 입력

def _app_seed() -> int:
    """분석마다 새 seed (실행 기록에 보관). PIPO_APP_SEED가 있으면 그 값 고정."""
    fixed = getenv("PIPO_APP_SEED")
    return int(fixed) if fixed else secrets.randbelow(2**31 - 1) + 1


def past_runs() -> None:
    """저장된 분석 다시 열기. 주소 ?run=<run_id>(&variant=<run_id>)로도 열 수 있음."""
    db = st.session_state.get("db") or str(default_db_path())
    qp = st.query_params
    if qp.get("run") and not st.session_state.get("view"):
        st.session_state["view"] = {"db": db, "run_id": qp["run"], "variant_run_id": qp.get("variant")}
    try:
        runs = load_run_list(db)
    except (StoreError, OSError):
        return
    if not runs:
        return
    with st.expander("지난 리포트 열기"):
        def lab(i: int) -> str:
            r = runs[i]
            date=(r['created_at'] or '')[:16].replace('T',' ')
            return f"{date}, {TOPIC_LABELS.get(r['topic'],r['topic'])}, {r['age']}세, {r['n_bots']:,}명 분석"
        c1, c2 = st.columns([5, 1])
        idx = c1.selectbox("지난 분석", range(len(runs)), format_func=lab, label_visibility="collapsed",
                           key="past_pick")
        if c2.button("열기", width="stretch"):
            r = runs[idx]
            st.session_state.pop("error", None)
            st.session_state["view"] = {"db": db, "run_id": r["run_id"], "variant_run_id": r["variant_run_id"]}
            st.query_params.clear()
            st.query_params["run"] = r["run_id"]
            if r["variant_run_id"]:
                st.query_params["variant"] = r["variant_run_id"]


TOPIC_LABELS = {
    "game": "게임", "beauty": "뷰티", "shopping": "쇼핑", "food": "음식",
    "travel": "여행", "health": "건강", "tech": "기술", "video": "영상",
    "music": "음악", "sports": "스포츠", "reading": "독서", "home": "생활",
    "culture": "문화", "outdoor": "야외 활동", "none": "해당 주제 없음",
}


def input_form(workspace=None) -> None:
    from pipo.app.analysis_input import show
    show(default_db_path(), db_status, load_run_list.clear, _app_seed,workspace=workspace)



def banner(run: dict) -> None:
    b = T.run_banner(run)
    parts = []
    if b["has_placeholder"]:
        parts.append(f"<b>임시값 {b['placeholder_count']}개 사용</b> — 정하지 않은 설계 가정 숫자를 임시값으로 채움 "
                     f"(<span class='pipo-muted'>{', '.join(b['placeholder_keys'])}</span>)")
    if b["unscored_axes"]:
        parts.append(f"<b>미채점 축 {', '.join(b['unscored_axes'])}</b> — 봇마다 다르게 채점되지 않은 축 "
                     "(성향 축은 3단계 고정, INT는 '관심 확인 안 됨' 시작값). 필터에서 회색")
    for w in b["short"]:
        parts.append(f"<b>봇 부족</b> — {w}")
    for w in b["other"]:
        parts.append(w)
    if b["harness"]:
        parts.append(f"하네스 경고 {len(b['harness'])}개 (아래 펼쳐 보기)")
    if parts:
        st.markdown("<div class='pipo-band'>" + "<br>".join(parts) + "</div>", unsafe_allow_html=True)
    if b["harness"]:
        with st.expander(f"하네스 경고 {len(b['harness'])}개"):
            st.text(chr(10).join(f"- {w}" for w in b["harness"]))


def filters(data: dict) -> dict:
    run = data["run"]
    unscored = set(T.run_banner(run)["unscored_axes"])
    sexes = sorted({a["sex"] for a in data["attrs"].values() if a["sex"]})
    st.markdown("##### 필터")
    c = st.columns([1.2, 1.6, 2])
    tgt = c[0].selectbox("타깃", ["전체", "타깃 안", "타깃 밖"], key="f_target")
    sx = c[1].multiselect("성별", sexes, key="f_sex", placeholder="전체")
    c[2].caption("축별 단계는 서술로 추정한 설정값(1~5). 미채점 축은 회색으로 고를 수 없음.")
    c = st.columns(len(T.AXES))
    levels = {}
    for i, ax in enumerate(T.AXES):
        off = ax in unscored
        levels[ax] = c[i].multiselect(
            f"{ax}{' (미채점)' if off else ''}", [1, 2, 3, 4, 5], key=f"f_{ax}", disabled=off,
            placeholder="전체", help=T.AXIS_KO[ax] + (" — 미채점이라 고를 수 없음" if off else " 단계 (1~5)"))
    sel = T.filter_sessions(data["sessions"], data["attrs"],
                            target={"전체": None, "타깃 안": "in", "타깃 밖": "out"}[tgt],
                            sexes=sx or None, levels=levels, unscored_axes=unscored)
    active = tgt != "전체" or bool(sx) or any(levels.values())
    return {"sessions": sel, "active": active}


def headline(block: dict, data: dict, active: bool) -> None:
    m = T.metric_tiles(block)
    run = data["run"]
    c1, c2, c3 = st.columns([1.4, 1, 1])
    with c1:
        st.markdown("<div class='pipo-hero-sub'>제출 전환 (기본 지표)</div>"
                    f"<div class='pipo-hero'>{_pct(m['submit_rate'])}</div>"
                    f"<div class='pipo-hero-sub'>{m['submit_count']} / {m['n']}명이 참여 마지막 단계까지</div>",
                    unsafe_allow_html=True)
    c2.metric("참여 CTA 클릭 (보조)", _pct(m["click_rate"]), help="funnel로 들어간 봇 포함. 제출과 함께 봐야 함")
    c3.metric("봇", f"{m['n']}명", help="필터 적용 후" if active else f"타깃 안 {run['n_in_target']}명")
    st.caption(f"페이지 {run['page_id']} · {run['age_lo']}-{run['age_hi']}세 · 주제 {run['topic']} · "
               f"seed {run['seed']} · 봇 집단 {run['pool_version']} · run_id {run['run_id'][:8]}… — "
               "숫자는 서술로 추정한 설정값으로 봇을 돌린 결과이며, 같은 봇 집단 안에서 비교하는 용도")


def end_chart(block: dict) -> None:
    rows = T.end_rows(block)
    df = pd.DataFrame(rows)
    df["강조"] = df["end_type"].eq("convert_submit")
    df["rate_pct"] = df["rate"].fillna(0) * 100
    base = alt.Chart(df).encode(
        y=alt.Y("label:N", sort=list(df["label"]), title=None, axis=alt.Axis(labelLimit=200, labelOverlap=False)),
        x=alt.X("count:Q", title="봇 수", axis=alt.Axis(tickMinStep=1)),
        tooltip=[alt.Tooltip("label:N", title="끝 종류"), alt.Tooltip("count:Q", title="봇 수"),
                 alt.Tooltip("rate_pct:Q", title="비율(%)", format=".1f")])
    bars = base.mark_bar(cornerRadiusEnd=4, height=14).encode(
        color=alt.condition("datum.강조", alt.value(ACCENT), alt.value(INK_3)))
    text = base.mark_text(align="left", dx=4, color=INK_2, fontSize=11).encode(text=alt.Text("count:Q"))
    st.altair_chart(_axis_theme((bars + text).properties(height=34 * len(df))), width="stretch")


def fix_section(view: dict, data: dict, block: dict) -> None:
    rows = T.fix_list(data["facts"], data["grades"], rule_texts(_rulebook_path(data["run"])), block,
                      load_events(view["db"], view["run_id"]))
    st.markdown("##### 고칠 곳 요약")
    st.caption("이탈에 가장 크게 기여한 곳부터. 사실과 그 사실에 붙은 규칙 근거, 그 때문에 봇에게 생긴 일. "
               "이탈 기여 = 이탈한 봇마다 계기판을 깎은 몫을 요소별로 나눠 더한 값(봇 수 단위).")
    if not rows:
        st.write("두드러진 이탈 지점 없음")
        return
    import html as _h
    items = []
    for r in rows:
        items.append(
            "<div class='pipo-fix'>"
            f"<div class='pipo-fix-where'>{_h.escape(r['where'])}</div>"
            f"<div><span class='pipo-fix-k'>사실</span>{_h.escape(r['problem'])}</div>"
            f"<div><span class='pipo-fix-k'>봇에게 생긴 일</span><b>{_h.escape(r['effect'])}</b></div>"
            f"<div class='pipo-muted'><span class='pipo-fix-k'>근거</span>{_h.escape(r['basis'])}</div>"
            "</div>")
    st.markdown("".join(items), unsafe_allow_html=True)


def element_section(data: dict, block: dict, sessions: list[dict]) -> None:
    rows = T.element_rows(data["facts"], block, sessions)
    st.markdown("##### 이탈 지점 — 요소 목록 (위→아래)")
    st.caption("요소마다 그 자리에서 끝난 봇 수. 의향 이탈 = 참여할 마음이 0 밑으로, 인내 이탈 = 견딜 힘이 0 밑으로, "
               "미룸 = 참여 CTA를 보고도 누르지 않고 끝까지 감. 위치는 페이지 맨 위 기준 px와 몇 번째 화면인지.")
    long = []
    for r in rows:
        lab = f"{r['order_idx']:02d} {r['element_id']} · {T.position_label(r)}"
        for k in ("exit_intent", "exit_patience", "deferred"):
            long.append({"요소": lab, "끝 종류": EXIT_KO[k], "봇 수": r[k], "종류": r["kind"],
                         "이유 축": r["exit_axes_text"] or "—", "클릭": r["clicks"], "구분": r["phase"]})
    df = pd.DataFrame(long)
    order = [f"{r['order_idx']:02d} {r['element_id']} · {T.position_label(r)}" for r in rows]
    chart = alt.Chart(df).mark_bar(height=13, stroke=SURFACE, strokeWidth=1).encode(
        y=alt.Y("요소:N", sort=order, title=None,
                axis=alt.Axis(labelLimit=340, labelFontSize=11, labelOverlap=False)),
        x=alt.X("sum(봇 수):Q", title="그 요소에서 끝난 봇 수", axis=alt.Axis(tickMinStep=1)),
        color=alt.Color("끝 종류:N", scale=alt.Scale(domain=list(EXIT_KO.values()),
                                                   range=[END_COLOR[k] for k in EXIT_KO]),
                        legend=alt.Legend(title=None, orient="top")),
        order=alt.Order("끝 종류:N", sort="descending"),
        tooltip=["요소:N", "구분:N", "종류:N", "끝 종류:N", "봇 수:Q", "이유 축:N", "클릭:Q"],
    ).properties(height=24 * len(rows) + 30)
    st.altair_chart(_axis_theme(chart), width="stretch")

    tbl = pd.DataFrame([{
        "순서": r["order_idx"], "요소": r["element_id"], "구분": r["phase"], "종류": r["kind"],
        "위치": T.position_label(r), "목적지": r["destination"] or "",
        "누른 봇": r["clicks"], "끝난 봇": r["ended_here"], "의향 이탈": r["exit_intent"],
        "인내 이탈": r["exit_patience"], "미룸": r["deferred"], "이유 축": r["exit_axes_text"],
    } for r in rows])
    with st.expander("요소 목록 표 보기", expanded=False):
        st.dataframe(tbl, hide_index=True, width="stretch", column_config={
            "끝난 봇": st.column_config.ProgressColumn("끝난 봇", format="%d", min_value=0,
                                                     max_value=max(1, int(tbl["끝난 봇"].max()))),
        })


def funnel_section(data: dict, sessions: list[dict]) -> None:
    rows = T.funnel_rows(data["facts"], sessions)
    st.markdown("##### 참여 단계 (funnel)")
    if not rows:
        st.info("이 페이지에는 funnel 단계 요소가 없음 (제출 전환은 계산되지 않음)")
        return
    start = rows[0]["entered"]
    done = rows[-1]["passed"]
    df = pd.DataFrame([{"단계": f"{r['step_no']}. {r['element_id']}", "종류": r["kind"],
                        "들어온 봇": r["entered"], "그 단계에서 끝남": r["entered"] - r["passed"],
                        "지나간 봇": r["passed"], "이유 축": r["axes_text"]} for r in rows]
                      + [{"단계": "제출 완료", "종류": "", "들어온 봇": done, "그 단계에서 끝남": 0,
                          "지나간 봇": done, "이유 축": ""}])
    st.dataframe(df, hide_index=True, width="stretch", column_config={
        "들어온 봇": st.column_config.ProgressColumn("들어온 봇", format="%d", min_value=0, max_value=max(1, start)),
    })
    st.caption(f"참여 CTA를 누른 {start}명이 1단계로 들어옴. 막대 길이 = 그 단계에 들어온 봇 수.")


def small_group(data: dict, sessions: list[dict]) -> None:
    st.warning(f"고른 집단이 {len(sessions)}명으로 {T.MIN_GROUP}명보다 적어 비율 대신 봇마다 이탈 경로를 보여 줌.")
    rows = T.exit_paths(sessions, data["attrs"])
    if not rows:
        return
    st.dataframe(pd.DataFrame([{
        "봇": r["persona_uuid"][:8], "성별": r["sex"], "나이": r["age"],
        "타깃": "안" if r["in_target"] else "밖", "누른 CTA": r["click_element_id"] or "",
        "끝": r["end_label"], "끝난 요소": r["end_element_id"] or "", "이유 축": r["end_axis"] or "",
        "이탈에 기여한 요소": r["share_text"],
    } for r in rows]), hide_index=True, width="stretch")


def compare_section(data: dict, vdata: dict, sel: list[dict], active: bool) -> None:
    st.markdown("##### 원본 vs 변형 — 같은 봇 집단으로 변형 전후 비교")
    st.caption("두 실행은 같은 봇(같은 persona_uuid)과 같은 seed로 돌림. 차이는 페이지 변형에서만 나옴."
               + (" 위 필터에 맞는 봇만 짝지어 비교." if active else ""))
    uids = {s["persona_uuid"] for s in sel}
    cmp = T.compare_runs(sel, [s for s in vdata["sessions"] if s["persona_uuid"] in uids],
                         data["facts"], vdata["facts"], data["attrs"])
    a = cmp["all"]
    c = st.columns(4)
    c[0].metric("제출 전환 원본", _pct(a["submit_base"]))
    c[1].metric("제출 전환 변형", _pct(a["submit_variant"]), delta=_pp(a["delta"]))
    it = cmp.get("in_target") or {}
    c[2].metric("타깃 안 Δ", _pp(it.get("delta")), help=f"타깃 안 {it.get('n')}명")
    c[3].metric("결과가 바뀐 봇", f"{cmp['outcome_changed']}명",
                help="끝 종류나 끝난 요소가 바뀐 봇")
    st.markdown(f"<span class='pipo-muted'>봇 {cmp['n_pairs']}명 짝지음 · 제출 새로 함 {cmp['submit_gained']}명 · "
                f"제출 안 하게 됨 {cmp['submit_lost']}명 · 끝 종류 바뀜 {cmp['end_changed']}명 · "
                f"변형 페이지 {data['run']['variant_page_id'] or vdata['run']['page_id']}</span>",
                unsafe_allow_html=True)
    if cmp["n_pairs"] < T.MIN_GROUP:
        st.warning(f"짝지은 봇이 {cmp['n_pairs']}명뿐이라 비율 차이는 참고만.")

    left, right = st.columns([1.3, 1])
    with left:
        diff = [r for r in cmp["elements"]]
        df = pd.DataFrame([{"요소": f"{r['element_id']}" + (f" ({r['only_in']}만)" if r["only_in"] else ""),
                            "Δ": r["delta"], "원본": r["ended_base"], "변형": r["ended_variant"],
                            "원본 위치": r["position_base"], "변형 위치": r["position_variant"]} for r in diff])
        chart = alt.Chart(df).mark_bar(height=12, color=ACCENT).encode(
            y=alt.Y("요소:N", sort=list(df["요소"]), title=None,
                    axis=alt.Axis(labelLimit=260, labelFontSize=11, labelOverlap=False)),
            x=alt.X("Δ:Q", title="그 요소에서 끝난 봇 수 차이 (변형 − 원본)", axis=alt.Axis(tickMinStep=1)),
            tooltip=["요소:N", "원본:Q", "변형:Q", "Δ:Q", "원본 위치:N", "변형 위치:N"],
        ).properties(height=24 * len(df) + 30)
        rule = alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(color=INK_2).encode(x="x:Q")
        st.altair_chart(_axis_theme(chart + rule), width="stretch")
    with right:
        st.markdown("<span class='pipo-muted'>끝 종류가 바뀐 봇</span>", unsafe_allow_html=True)
        if cmp["transitions"]:
            st.dataframe(pd.DataFrame([{"원본": t["from_label"], "변형": t["to_label"], "봇 수": t["count"]}
                                       for t in cmp["transitions"]]), hide_index=True, width="stretch")
        else:
            st.write("없음")
        with st.expander("요소별 차이 표"):
            st.dataframe(df[df["Δ"].ne(0) | df["요소"].str.contains("만\\)")], hide_index=True,
                         width="stretch")


def trace_section(view: dict, data: dict, sessions: list[dict]) -> None:
    st.markdown("##### 봇 한 명의 흐름 (이벤트 장부)")
    if not sessions:
        st.info("고른 집단에 봇이 없음")
        return
    labels = {s["persona_uuid"]: f"{s['persona_uuid'][:8]} · {T.END_KO.get(s['end_type'], s['end_type'])}"
                                 f" @ {s.get('end_element_id') or '—'}" for s in sessions}
    uid = st.selectbox("봇", list(labels), format_func=labels.get, key="trace_bot")
    a = data["attrs"].get(uid) or {}
    st.caption(f"{a.get('sex')} · {a.get('age')}세 · 타깃 {'안' if a.get('in_target') else '밖'} · 단계 "
               + " ".join(f"{k}={v}" for k, v in (a.get("levels") or {}).items()))
    trace = T.bot_trace(load_events(view["db"], view["run_id"]), uid)
    if not trace:
        st.info("이 봇의 이벤트가 없음")
        return
    by_el = T.bot_trace_by_element(trace)
    long = []
    for i, r in enumerate(by_el):
        lab = f"{i:02d} {r['element_id'] or '(끝)'}"
        long += [{"i": i, "요소": lab, "계기판": "의향 M", "값": r["M_after"]},
                 {"i": i, "요소": lab, "계기판": "인내 P", "값": r["P_after"]}]
    df = pd.DataFrame(long)
    color = alt.Color("계기판:N", scale=alt.Scale(domain=["의향 M", "인내 P"], range=[ACCENT, INK_2]),
                      legend=alt.Legend(title=None))
    base = alt.Chart(df).encode(x=alt.X("i:Q", title="지나간 요소 순서", axis=alt.Axis(tickMinStep=1)),
                                y=alt.Y("값:Q", title="지난 뒤 값"), color=color,
                                tooltip=["요소:N", "계기판:N", alt.Tooltip("값:Q", format=".3f")])
    zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color=INK_3).encode(y="y:Q")
    chart = (base.mark_line(strokeWidth=2) + base.mark_point(size=40, filled=True) + zero).properties(height=240)
    st.altair_chart(_axis_theme(chart), width="stretch")
    st.dataframe(pd.DataFrame([{"요소": r["element_id"] or "(끝)", "구분": r["phase"],
                                "ΔM": round(r["dM"], 4), "ΔP": round(r["dP"], 4),
                                "M 뒤": None if r["M_after"] is None else round(r["M_after"], 4),
                                "P 뒤": None if r["P_after"] is None else round(r["P_after"], 4),
                                "결정": r["decision"] or "", "일어난 일": r["outcomes"]} for r in by_el]),
                 hide_index=True, width="stretch")
    with st.expander("이벤트 장부 원본 줄"):
        st.dataframe(pd.DataFrame(trace), hide_index=True, width="stretch")


def seed_line(seeds: list[int], variant: bool) -> None:
    """결과 맨 위 seed 표시. 이 번호를 직접 입력하면 같은 봇 집단을 다시 부를 수 있음."""
    same = " · 원본·변형 같은 seed" if variant else ""
    if len(seeds) == 1:
        txt = f"seed <b>{seeds[0]}</b> (이 번호로 같은 봇 집단을 다시 부를 수 있음){same}"
    else:
        txt = (f"seed {len(seeds)}개 <b>{', '.join(str(x) for x in seeds)}</b> "
               f"(번호마다 같은 봇 집단을 다시 부를 수 있음){same}")
    st.markdown(f"<div class='pipo-seed'>{txt}</div>", unsafe_allow_html=True)


def results(view: dict, show_seed: bool = True) -> None:
    from pipo.app.visual_report import show
    show(view, load_run, load_events)


# ---------------------------------------------------------------- 여러 seed

def _range_text(r: dict) -> str:
    if r["mean"] is None:
        return "—"
    if r["n"] == 1:
        return _pct(r["mean"])
    return f"평균 {_pct(r['mean'])} (범위 {_pct(r['min'])}~{_pct(r['max'])}, seed {r['n']}개)"


def _num(x: float | None) -> str:
    return "—" if x is None else f"{x:.1f}"


def multi_headline(agg: dict, label: str, small: bool) -> None:
    c1, c2, c3 = st.columns([1.6, 1, 1])
    sub, clk = agg["submit"], agg["click"]
    with c1:
        if small:
            st.markdown(f"<div class='pipo-hero-sub'>{label} (기본 지표)</div>"
                        f"<div class='pipo-hero-sub'>봇이 {T.MIN_GROUP}명보다 적어 비율 범위는 보여 주지 않음 — "
                        "seed별 결과 탭에서 이탈 경로를 보세요</div>", unsafe_allow_html=True)
        else:
            st.markdown(f"<div class='pipo-hero-sub'>{label} (기본 지표) · seed {agg['n_seeds']}개 평균</div>"
                        f"<div class='pipo-hero'>{_pct(sub['mean'])}</div>"
                        f"<div class='pipo-hero-sub'>범위 {_pct(sub['min'])}~{_pct(sub['max'])} "
                        f"(흔들림 {sub['spread'] * 100:.1f}%p)</div>",
                        unsafe_allow_html=True)
    if not small:
        c2.metric("참여 CTA 클릭 (보조)", _pct(clk["mean"]),
                  help=f"seed 평균. 범위 {_pct(clk['min'])}~{_pct(clk['max'])}")
    nb = agg["n_bots"]
    c3.metric("봇 (seed마다)", f"{nb['min']:.0f}명" if nb["min"] == nb["max"] else f"{nb['min']:.0f}~{nb['max']:.0f}명")
    if not small:
        st.caption(f"{label}: {_range_text(sub)}. 같은 페이지를 seed만 바꿔 다른 봇 집단으로 돌린 결과. "
                   "범위는 seed에 따른 흔들림이며, 같은 봇 집단으로 비교하는 용도 (숫자는 서술로 추정한 설정값으로 계산)")


def seed_strip(rows: list[dict], value: str, title: str, zero: bool = False, fmt: str = ".1%") -> None:
    """seed마다 점 하나 + 평균 세로선. 범위가 한눈에 보이게."""
    df = pd.DataFrame([{"seed": str(r["seed"]), "값": r[value]} for r in rows if r[value] is not None])
    if df.empty:
        return
    base = alt.Chart(df)
    pts = base.mark_point(size=90, filled=True, color=ACCENT, stroke=SURFACE, strokeWidth=2, opacity=1).encode(
        x=alt.X("값:Q", title=title, axis=alt.Axis(format=fmt, tickCount=5, labelOverlap=True),
              scale=alt.Scale(zero=zero, nice=True, padding=12)),
        tooltip=[alt.Tooltip("seed:N"), alt.Tooltip("값:Q", format=fmt)])
    mean = base.mark_rule(color=INK_2, strokeWidth=2).encode(
        x="mean(값):Q",
        tooltip=[alt.Tooltip("mean(값):Q", title="평균", format=fmt)])
    layers = [mean, pts]
    if zero:
        layers.insert(0, alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(color=INK_3, strokeDash=[3, 3]).encode(
            x="x:Q"))
    st.altair_chart(_axis_theme(alt.layer(*layers).properties(
        height=84, autosize=alt.AutoSizeParams(type="fit", contains="padding"))), width="stretch")
    st.caption("점 = seed 하나, 세로선 = 평균" + (", 점선 = 0" if zero else ""))


def multi_elements(facts: dict, summaries: list[dict]) -> None:
    rows = M.mean_element_rows(facts, summaries)
    st.markdown("##### 이탈 지점 — 요소 목록 (위→아래), seed별 평균")
    st.caption("막대 = seed마다 그 요소에서 끝난 봇 수의 평균 (끝 종류별). 가는 선 = seed 사이 최솟값~최댓값 "
               "(seed에 따른 흔들림). 위치는 페이지 맨 위 기준 px와 몇 번째 화면인지.")
    order = [f"{r['order_idx']:02d} {r['element_id']} · {r['position']}" for r in rows]
    long, rng = [], []
    for lab, r in zip(order, rows):
        for k in EXIT_KO:
            long.append({"요소": lab, "끝 종류": EXIT_KO[k], "평균 봇 수": r[k]["mean"] or 0.0,
                         "이유 축(평균)": r["exit_axes_text"] or "—"})
        e = r["ended_here"]
        rng.append({"요소": lab, "최소": e["min"], "최대": e["max"], "평균": e["mean"],
                    "seed별": ", ".join(str(x) for x in r["per_seed_ended"])})
    y = alt.Y("요소:N", sort=order, title=None, axis=alt.Axis(labelLimit=340, labelFontSize=11, labelOverlap=False))
    bars = alt.Chart(pd.DataFrame(long)).mark_bar(height=13, stroke=SURFACE, strokeWidth=1).encode(
        y=y, x=alt.X("sum(평균 봇 수):Q", title="그 요소에서 끝난 봇 수 (seed 평균)"),
        color=alt.Color("끝 종류:N", scale=alt.Scale(domain=list(EXIT_KO.values()),
                                                   range=[END_COLOR[k] for k in EXIT_KO]),
                        legend=alt.Legend(title=None, orient="top")),
        order=alt.Order("끝 종류:N", sort="descending"),
        tooltip=["요소:N", "끝 종류:N", alt.Tooltip("평균 봇 수:Q", format=".1f"), "이유 축(평균):N"])
    whisk = alt.Chart(pd.DataFrame(rng)).mark_rule(color=INK, strokeWidth=1.5).encode(
        y=y, x="최소:Q", x2="최대:Q",
        tooltip=["요소:N", alt.Tooltip("평균:Q", format=".1f"), "최소:Q", "최대:Q", "seed별:N"])
    st.altair_chart(_axis_theme((bars + whisk).properties(height=24 * len(rows) + 30)), width="stretch")
    tbl = pd.DataFrame([{
        "순서": r["order_idx"], "요소": r["element_id"], "구분": r["phase"], "종류": r["kind"],
        "위치": r["position"], "끝난 봇 평균": round(r["ended_here"]["mean"] or 0, 1),
        "최소": r["ended_here"]["min"], "최대": r["ended_here"]["max"],
        "의향 이탈 평균": _num(r["exit_intent"]["mean"]), "인내 이탈 평균": _num(r["exit_patience"]["mean"]),
        "미룸 평균": _num(r["deferred"]["mean"]), "seed별 끝난 봇": ", ".join(map(str, r["per_seed_ended"])),
        "이유 축(평균)": r["exit_axes_text"],
    } for r in rows])
    with st.expander("요소 목록 표 보기 (seed별 평균)", expanded=False):
        st.dataframe(tbl, hide_index=True, width="stretch")


def multi_compare(base_facts: dict, var_facts: dict, pairs: list[dict], label: str, small: bool) -> None:
    st.markdown("##### 원본 vs 변형 — 같은 봇 집단으로 비교, seed마다 Δ")
    st.caption("seed마다 원본·변형을 같은 seed(같은 봇)로 돌려 Δ = 변형 − 원본을 내고, Δ의 평균과 범위를 봄.")
    c = M.compare_seeds(pairs)
    d = c["delta"]
    vlabel = M.primary_label(var_facts)
    if vlabel != label:
        st.warning(f"원본 기본 지표는 {label}, 변형은 {vlabel}이라 지표 뜻이 다름 — Δ는 참고만.")
    if small:
        st.warning(f"봇이 {T.MIN_GROUP}명보다 적어 비율 차이는 보여 주지 않음. seed별 결과에서 이탈 경로를 보세요.")
    else:
        cols = st.columns(3)
        cols[0].metric("원본 평균", _pct(c["base"]["mean"]),
                       help=f"{label}. 범위 {_pct(c['base']['min'])}~{_pct(c['base']['max'])}")
        cols[1].metric("변형 평균", _pct(c["variant"]["mean"]),
                       help=f"{vlabel}. 범위 {_pct(c['variant']['min'])}~{_pct(c['variant']['max'])}")
        cols[2].metric("Δ 평균 (변형 − 원본)", _pp(d["mean"]))
        if c["all_zero"]:
            note = "모든 seed에서 Δ = 0 (차이 없음)"
        elif c["flips"]:
            note = "<b>차이가 seed에 따라 뒤집힘</b> — 어떤 seed에서는 변형이 높고 어떤 seed에서는 낮음"
        else:
            note = "모든 seed에서 같은 방향"
        st.markdown(f"<div class='pipo-band'>Δ 범위 {_pp(d['min'])} ~ {_pp(d['max'])} "
                    f"(seed {d['n']}개, seed에 따른 흔들림) · {note}</div>", unsafe_allow_html=True)
        seed_strip(c["per_seed"], "delta", "seed별 Δ (변형 − 원본)", zero=True, fmt="+.1%")

    ed = M.element_delta_seeds(base_facts, var_facts, pairs)
    df = pd.DataFrame([{
        "요소": e["element_id"] + (f" ({e['only_in']}만)" if e["only_in"] else ""),
        "Δ 평균": e["delta"]["mean"], "Δ 최소": e["delta"]["min"], "Δ 최대": e["delta"]["max"],
        "뒤집힘": "seed에 따라 뒤집힘" if e["flips"] else "",
        "원본 평균": e["ended_base"]["mean"], "변형 평균": e["ended_variant"]["mean"],
        "seed별 Δ": ", ".join(f"{x:+d}" for x in e["per_seed_delta"]),
        "원본 위치": e["position_base"], "변형 위치": e["position_variant"],
    } for e in ed])
    if df.empty:
        return
    st.markdown("<span class='pipo-muted'>요소별 그 자리에서 끝난 봇 수 Δ (막대 = seed 평균, 가는 선 = seed 사이 범위)"
                "</span>", unsafe_allow_html=True)
    y = alt.Y("요소:N", sort=list(df["요소"]), title=None,
              axis=alt.Axis(labelLimit=260, labelFontSize=11, labelOverlap=False))
    bars = alt.Chart(df).mark_bar(height=12, color=ACCENT).encode(
        y=y, x=alt.X("Δ 평균:Q", title="그 요소에서 끝난 봇 수 차이 (변형 − 원본, seed 평균)"),
        tooltip=["요소:N", alt.Tooltip("Δ 평균:Q", format="+.1f"), "Δ 최소:Q", "Δ 최대:Q", "seed별 Δ:N",
                 "뒤집힘:N", "원본 위치:N", "변형 위치:N"])
    whisk = alt.Chart(df).mark_rule(color=INK, strokeWidth=1.5).encode(y=y, x="Δ 최소:Q", x2="Δ 최대:Q")
    rule = alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(color=INK_2).encode(x="x:Q")
    st.altair_chart(_axis_theme((bars + whisk + rule).properties(height=24 * len(df) + 30)), width="stretch")
    with st.expander("요소별 Δ 표 (seed별)"):
        st.dataframe(df, hide_index=True, width="stretch")
    with st.expander("seed별 원본·변형 표"):
        st.dataframe(pd.DataFrame([{"seed": r["seed"], "봇": r["n"], f"{label} 원본": _pct(r["base"]),
                                    f"{label} 변형": _pct(r["variant"]), "Δ": _pp(r["delta"])}
                                   for r in c["per_seed"]]), hide_index=True, width="stretch")


def multi_results(view: dict) -> None:
    db, batch = view["db"], view["batch"]
    try:
        rows = [load_run_row(db, b["run_id"]) for b in batch]
        vrows = [load_run_row(db, b["variant_run_id"]) if b.get("variant_run_id") else None for b in batch]
    except (StoreError, FileNotFoundError) as e:
        st.error(str(e))
        return
    has_var = bool(vrows) and all(v is not None for v in vrows)
    seed_line([b["seed"] for b in batch], has_var)
    banner(rows[0]["run"])                       # 같은 설정이라 경고(임시값·미채점 축)는 같음
    facts = rows[0]["facts"]
    label = M.primary_label(facts)
    runs = [{"seed": b["seed"], "run_id": b["run_id"], "summary": r["run"]["summary"]} for b, r in zip(batch, rows)]
    agg = M.aggregate(runs)
    small = T.is_small(agg["min_n"])
    st.divider()
    multi_headline(agg, label, small)
    if not small:
        seed_strip(agg["per_seed"], "submit_rate", f"seed별 {label}")

    tabs = st.tabs(["이탈 지점", "원본 vs 변형", "seed별 결과"])
    with tabs[0]:
        if small:
            st.caption("집단이 작아 seed별 결과 탭의 이탈 경로 목록으로 대신함")
        else:
            multi_elements(facts, [r["summary"] for r in runs])
    with tabs[1]:
        if not has_var:
            st.info("비교용 변형 없이 돌린 실행. 왼쪽에서 비교용 변형 JSON을 고르면 seed마다 같은 봇으로 비교함.")
        else:
            pairs = [{"seed": b["seed"], "base_summary": r["run"]["summary"], "variant_summary": v["run"]["summary"]}
                     for b, r, v in zip(batch, rows, vrows)]
            multi_compare(facts, vrows[0]["facts"], pairs, label, small)
    with tabs[2]:
        with st.expander(f"seed별 요약 표 ({len(batch)}개)", expanded=True):
            st.dataframe(pd.DataFrame([{
                "seed": r["seed"], "봇": r["n"], label: _pct(r["submit_rate"]), "전환 봇": r["submit_count"],
                "참여 CTA 클릭": _pct(r["click_rate"]), "run_id": (r["run_id"] or "")[:8],
            } for r in agg["per_seed"]]), hide_index=True, width="stretch")

    # 탭 밖에 둔다: 탭 안 위젯을 바꾸면 rerun 때 첫 탭으로 돌아가기 때문
    st.divider()
    st.markdown("##### seed 하나 자세히 보기")
    c1, c2 = st.columns([1, 2])
    idx = c1.selectbox("seed", range(len(batch)), format_func=lambda i: f"seed {batch[i]['seed']}",
                       key="batch_pick", label_visibility="collapsed")
    if c2.toggle("이 seed의 필터·봇 흐름·이탈 경로 열기", key="batch_detail"):
        results({"db": db, **batch[idx]})


# ---------------------------------------------------------------- 시작

def _page_setup() -> None:
    from pipo.app.shell import setup
    setup()


def main() -> None:
    _page_setup()
    # 이전 비교 진입 링크는 단일 분석 첫 화면으로 정리.
    if st.query_params.get('mode')=='compare':
        st.session_state.pop('view',None)
        st.query_params.clear()
    if st.query_params.get("run") and not st.session_state.get("view"):
        st.session_state["view"] = {"db": str(default_db_path()), "run_id": st.query_params["run"],
                                    "variant_run_id": st.query_params.get("variant")}
    view = st.session_state.get("view")
    pending=st.session_state.get('analysis_job')
    from pipo.app.shell import header,introduction
    from pipo.app import confirm_facts
    confirm = None if (pending or view) else confirm_facts.current(str(default_db_path()))
    header(report=bool(view) or bool(pending) or bool(confirm))
    if pending:
        from pipo.app.analysis_input import run_pending
        run_pending(load_run_list.clear)
        return
    if view:
        if view.get("batch"):
            multi_results(view)
        else:
            results(view, show_seed=False)
        return
    if confirm:
        confirm_facts.show(confirm)
        return
    workspace=st.empty()
    with workspace.container():
        introduction()
        input_form(workspace=workspace)
        with st.container(key="analysis_history"):
            past_runs()
        st.html('<p class="pipo-app-note">가상 사용자의 모의 행동을 분석합니다. 실제 방문자의 반응과 다를 수 있습니다.</p>')
        if st.session_state.get("error"):
            st.error(st.session_state["error"])
        elif st.session_state.get("view"):
            st.rerun()


if __name__ == "__main__":
    main()
