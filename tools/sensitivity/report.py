"""민감도 측정 결과 CSV -> summary.md와 그림(SVG). 계산을 새로 하지 않고 표에 있는 값만 옮긴다.

    python -I -X utf8 tools/sensitivity/report.py [결과 폴더]

그림은 그림 라이브러리 없이 SVG를 직접 쓴다 (같은 입력이면 바이트 동일, 한글 글꼴 문제를 피하려고 라벨은 영문·기호).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import core  # noqa: E402
import pages  # noqa: E402

PAGE_KO = pages.PAGE_KO
CLASS_ORDER = {"지배적": 0, "민감": 1, "둔감": 2}
END_KO = {"convert_click": "클릭 전환", "convert_submit": "제출 전환", "pass_partial": "수집 구간 통과",
          "exit_intent": "의향 이탈", "exit_patience": "인내 이탈", "unseen": "못 봄", "deferred": "미룸"}


def f(x, nd=2, sign=False) -> str:
    if x in ("", None):
        return "-"
    if x == "inf":
        return "∞"
    v = float(x)
    return f"{v:+.{nd}f}" if sign else f"{v:.{nd}f}"


def table(head: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def load(out: Path, name: str) -> list[dict]:
    p = out / name
    return core.read_csv(p) if p.is_file() else []


# ---------------------------------------------------------------- 그림 (SVG)

def _svg(w: int, h: int, body: list[str]) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            'font-family="Arial, Helvetica, sans-serif" font-size="12">\n'
            f'<rect width="{w}" height="{h}" fill="#ffffff"/>\n' + "\n".join(body) + "\n</svg>\n")


def fig_params(out: Path, rows: list[dict], page: str) -> None:
    mine = [r for r in rows if r["exp"] == "E1" and r["page"] == page]
    by: dict[str, dict[str, float]] = {}
    cls = {}
    for r in mine:
        by.setdefault(r["param"], {})[r["variant"]] = float(r["delta_pp"])
        cls[r["param"]] = r["class"]
    order = sorted(by, key=lambda k: (-max(abs(v) for v in by[k].values()), k))
    if not order:
        return
    lim = max(1.0, max(abs(v) for k in order for v in by[k].values()))
    left, mid_w, row_h, top = 190, 300, 22, 60
    w, h = left + 2 * mid_w + 90, top + row_h * len(order) + 40
    cx = left + mid_w
    color = {"x0.8": "#4c78a8", "x1.2": "#f58518"}
    body = [f'<text x="16" y="22" font-size="15" font-weight="bold">E1 conversion change by parameter - page: {page}</text>',
            f'<text x="16" y="42" fill="#555">submit conversion change in %p vs base run (sorted by larger |change|). '
            'blue = x0.8, orange = x1.2. class: D = dominant, S = sensitive, I = insensitive</text>',
            f'<line x1="{cx}" y1="{top - 6}" x2="{cx}" y2="{h - 34}" stroke="#333"/>']
    for t in (-1.0, -0.5, 0.5, 1.0):
        x = cx + t * mid_w
        body.append(f'<line x1="{x:.1f}" y1="{top - 6}" x2="{x:.1f}" y2="{h - 34}" stroke="#ddd"/>')
        body.append(f'<text x="{x:.1f}" y="{h - 16}" text-anchor="middle" fill="#555">{t * lim:+.1f}</text>')
    body.append(f'<text x="{cx}" y="{h - 16}" text-anchor="middle" fill="#555">0</text>')
    tag = {"지배적": "D", "민감": "S", "둔감": "I"}
    for i, k in enumerate(order):
        y = top + i * row_h
        body.append(f'<text x="{left - 8}" y="{y + 14}" text-anchor="end">{k} [{tag.get(cls[k], "?")}]</text>')
        for j, var in enumerate(("x0.8", "x1.2")):
            v = by[k].get(var, 0.0)
            bw = abs(v) / lim * mid_w
            x = cx if v >= 0 else cx - bw
            body.append(f'<rect x="{x:.1f}" y="{y + 2 + j * 9}" width="{bw:.1f}" height="8" fill="{color[var]}"/>')
        big = max(by[k].values(), key=abs)
        body.append(f'<text x="{w - 82}" y="{y + 14}" fill="#333">{big:+.2f}</text>')
    (out / f"fig_params_delta_{page}.svg").write_text(_svg(w, h, body), encoding="utf-8", newline="\n")


def fig_convergence(out: Path, rows: list[dict]) -> None:
    if not rows:
        return
    sizes = sorted({int(r["n_bots"]) for r in rows})
    w, h, left, top, pw, ph, gap = 980, 330, 60, 70, 250, 190, 60
    colors = {"light": "#54a24b", "mid": "#4c78a8", "heavy": "#e45756"}
    body = ['<text x="16" y="22" font-size="15" font-weight="bold">E0 convergence: submit conversion across 5 seeds by number of bots</text>',
            '<text x="16" y="42" fill="#555">dot = mean of seeds 42-46, bar = min to max, label = sample std (%p). x axis: number of bots</text>']
    for pi, page in enumerate(pages.PAGES):
        mine = sorted((r for r in rows if r["page"] == page), key=lambda r: int(r["n_bots"]))
        lo = min(float(r["min_pct"]) for r in mine)
        hi = max(float(r["max_pct"]) for r in mine)
        lo, hi = lo - 1.0, hi + 1.0
        x0 = left + pi * (pw + gap)
        body.append(f'<rect x="{x0}" y="{top}" width="{pw}" height="{ph}" fill="none" stroke="#999"/>')
        body.append(f'<text x="{x0 + pw / 2:.0f}" y="{top - 8}" text-anchor="middle" font-weight="bold">{page}</text>')
        body.append(f'<text x="{x0 - 6}" y="{top + 10}" text-anchor="end" fill="#555">{hi:.1f}%</text>')
        body.append(f'<text x="{x0 - 6}" y="{top + ph}" text-anchor="end" fill="#555">{lo:.1f}%</text>')
        for i, r in enumerate(mine):
            x = x0 + (i + 0.5) * pw / len(sizes)
            def yy(v):
                return top + ph - (float(v) - lo) / (hi - lo) * ph
            body.append(f'<line x1="{x:.1f}" y1="{yy(r["min_pct"]):.1f}" x2="{x:.1f}" y2="{yy(r["max_pct"]):.1f}" '
                        f'stroke="{colors[page]}" stroke-width="3"/>')
            body.append(f'<circle cx="{x:.1f}" cy="{yy(r["mean_pct"]):.1f}" r="4" fill="{colors[page]}"/>')
            body.append(f'<text x="{x:.1f}" y="{top + ph + 16}" text-anchor="middle">{int(r["n_bots"]):,}</text>')
            body.append(f'<text x="{x:.1f}" y="{top + ph + 32}" text-anchor="middle" fill="#555">{float(r["std_pp"]):.2f}</text>')
        body.append(f'<text x="{x0 - 6}" y="{top + ph + 32}" text-anchor="end" fill="#555">std</text>')
    (out / "fig_convergence.svg").write_text(_svg(w, h, body), encoding="utf-8", newline="\n")


def fig_t4t5(out: Path, rows: list[dict]) -> None:
    if not rows:
        return
    cell, left, top, gap = 56, 70, 90, 70
    w, h = left + 3 * (5 * cell + gap), top + 5 * cell + 50
    body = ['<text x="16" y="22" font-size="15" font-weight="bold">E5 submit conversion (%) by T4 level x T5 level (base run)</text>',
            '<text x="16" y="42" fill="#555">rows: T4 (procedure-burden sensitivity) 1-5, columns: T5 (impulsivity) 1-5. '
            'small number = bots in cell, * = fewer than 30 bots</text>']
    for pi, page in enumerate(pages.PAGES):
        x0 = left + pi * (5 * cell + gap)
        body.append(f'<text x="{x0 + 2.5 * cell:.0f}" y="{top - 26}" text-anchor="middle" font-weight="bold">{page}</text>')
        for t5 in range(1, 6):
            body.append(f'<text x="{x0 + (t5 - 0.5) * cell:.0f}" y="{top - 8}" text-anchor="middle" fill="#555">T5={t5}</text>')
        for r in (r for r in rows if r["page"] == page):
            t4, t5 = int(r["T4"]), int(r["T5"])
            x, y = x0 + (t5 - 1) * cell, top + (t4 - 1) * cell
            if t5 == 1:
                body.append(f'<text x="{x0 - 6}" y="{y + cell / 2 + 4:.0f}" text-anchor="end" fill="#555">T4={t4}</text>')
            if r["conv_pct"] == "":
                body.append(f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" fill="#eeeeee" stroke="#fff"/>')
                continue
            v = float(r["conv_pct"])
            shade = int(255 - v / 100.0 * 170)
            body.append(f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" fill="rgb({shade},{shade + (255 - shade) // 3},255)" stroke="#fff"/>')
            star = "*" if r["under_30"] == "yes" else ""
            body.append(f'<text x="{x + cell / 2:.0f}" y="{y + 26}" text-anchor="middle" font-size="13">{v:.1f}{star}</text>')
            body.append(f'<text x="{x + cell / 2:.0f}" y="{y + 44}" text-anchor="middle" font-size="10" fill="#444">n={int(r["n"])}</text>')
    (out / "fig_t4t5_conversion.svg").write_text(_svg(w, h, body), encoding="utf-8", newline="\n")


# ---------------------------------------------------------------- summary.md

def _param_rows(rows: list[dict]):
    by: dict[str, list[dict]] = {}
    for r in rows:
        if r["exp"] == "E1":
            by.setdefault(r["param"], []).append(r)
    order = sorted(by, key=lambda k: (CLASS_ORDER.get(by[k][0]["class"], 9),
                                      -max(abs(float(r["delta_pp"])) for r in by[k]), k))
    return by, order


def _grid_facts(rows: list[dict], page: str) -> list[str]:
    """25칸 표에 보이는 사실 (해석이 아님). 30명 미만 칸은 비교에서 뺀다."""
    cell = {(int(r["T4"]), int(r["T5"])): r for r in rows if r["page"] == page}

    def conv(a, b):
        r = cell[a, b]
        return None if r["under_30"] == "yes" or r["conv_pct"] == "" else float(r["conv_pct"])

    up_rows = down_cols = n_rows = n_cols = 0
    for t4 in range(1, 6):
        xs = [conv(t4, t5) for t5 in range(1, 6)]
        xs = [x for x in xs if x is not None]
        if len(xs) >= 2:
            n_rows += 1
            up_rows += xs[-1] > xs[0]
    for t5 in range(1, 6):
        xs = [conv(t4, t5) for t4 in range(1, 6)]
        xs = [x for x in xs if x is not None]
        if len(xs) >= 2:
            n_cols += 1
            down_cols += xs[-1] < xs[0]
    ok = [(v, k) for k in cell if (v := conv(*k)) is not None]
    if not ok:
        return ["30명 이상인 칸이 없음"]
    hi, lo = max(ok), min(ok)
    diag = [conv(i, i) for i in range(1, 6)]
    return [f"T4가 같은 줄에서 T5가 가장 낮은 칸보다 가장 높은 칸의 전환율이 높은 줄: {up_rows}/{n_rows}",
            f"T5가 같은 칸에서 T4가 가장 낮은 칸보다 가장 높은 칸의 전환율이 낮은 열: {down_cols}/{n_cols}",
            f"가장 높은 칸 T4={hi[1][0]}·T5={hi[1][1]} {hi[0]:.1f}%, 가장 낮은 칸 T4={lo[1][0]}·T5={lo[1][1]} {lo[0]:.1f}%",
            "T4와 T5가 같은 대각선(1·1 → 5·5): " + " → ".join("-" if d is None else f"{d:.1f}%" for d in diag)]


def build(out: Path) -> None:
    out = Path(out)
    meta = json.loads((out / "run_meta.json").read_text(encoding="utf-8"))
    conv, params = load(out, "convergence.csv"), load(out, "params_summary.csv")
    w23, axes, levels = load(out, "w23.csv"), load(out, "axes_summary.csv"), load(out, "axes_levels.csv")
    grid, pool, grades = load(out, "t4t5_grid.csv"), load(out, "pool_compare.csv"), load(out, "pages_grades.csv")
    n_bots = int(meta["n_bots"])
    for page in pages.PAGES:
        fig_params(out, params, page)
    fig_convergence(out, conv)
    fig_t4t5(out, grid)

    L: list[str] = []
    A = L.append
    A("# 엔진 민감도 측정 v1 (설계 D17)\n")
    A("이 문서는 `tools/sensitivity/report.py`가 결과 표(CSV)에서 만든다. 손으로 고치지 않는다.\n")
    A("## 전제와 한계\n")
    A("- 가상 집단의 모의 행동을 잰 것이다. 엔진 숫자는 전부 설계 가정이고 임시값(placeholder)으로 돌렸다. 아래 전환율은 "
      "합성 페이지에서 나온 값이라 **절대값(몇 %)은 해석하지 않는다.** 읽을 것은 숫자·축을 바꿨을 때의 차이다.")
    A("- 이 측정은 숫자를 고치지 않는다. 결과를 보고 숫자·식·분류 기준·페이지 구성을 바꾸지 않았다 (엔진_패치노트.md D9, 8절).")
    A("- 설계(실험, 분류 기준, 봇 수 규칙)는 결과를 내기 전에 `docs/design/엔진_패치노트.md` 8절에 적어 따로 커밋했다.")
    A("- 페이지는 합성 한 장(`fixtures/synthetic/s1_slots_base.json`)의 변형 세 가지다. 실제 페이지에서는 다른 숫자가 지배적일 수 있다.")
    A("- 숫자를 하나씩만 흔들었다. 숫자끼리 맞물리는 효과는 보지 못한다. ±20%라는 폭에 근거가 없다.")
    A("- 주제 하나(shopping), 전 연령(19~99세) 한 가지 조건, 봇 v0.9다.")
    A("- 분류의 선(잡음의 2배, 5%p)은 근거가 있는 값이 아니라 결과를 본 뒤 옮기지 않으려고 미리 정한 선이다.")
    A("- 잡음 기준은 seed를 바꿨을 때의 흔들림이다. 숫자를 바꾼 실행은 같은 봇·같은 주사위로 돌리므로 그 차이 자체의 흔들림은 이보다 작다.\n")
    A("## 고정 조건\n")
    A(f"- 봇: 로컬 DB의 봇 v0.9, 주제 {meta['topic']}, 연령 {meta['age_range'][0]}~{meta['age_range'][1]}세, "
      f"저장소의 `sample_bots` 그대로. 기준 seed {meta['base_seed']}, 잡음 seed {meta['noise_seeds']}")
    A(f"- 본 실험의 봇 수: **{n_bots:,}명** (E0에서 정함)")
    A("- 페이지 세 가지의 실제 등급 (요소 슬롯은 랜딩의 해당 요소 기준. 전체는 `pages_grades.csv`)\n")
    show = {}
    for r in grades:
        if r["level"] == "":
            continue
        key = (r["slot"], r["page"])
        if key not in show or r["element_id"] in ("@page", "cta_join", "benefit_main", "social", "deadline", "s1_progress"):
            show[key] = r["level"]
    slots = sorted({r["slot"] for r in grades})
    A(table(["슬롯", *[PAGE_KO[p] for p in pages.PAGES]],
            [[s, *[show.get((s, p), "-") for p in pages.PAGES]] for s in slots]))
    miss = [r for r in grades if r["match"] == "no"]
    A("")
    A("- 목표 등급을 만들지 못한 슬롯: " + (", ".join(f"{r['page']} {r['slot']}({r['element_id']}) 목표 {r['target']} → {r['level'] or '없음'}"
                                           for r in miss) if miss else "없음 (세 페이지 모두 목표대로 매겨짐)"))
    A("- S04는 계산에 쓰이지 않아 s1의 CTA 위치 그대로다. 가벼움 페이지의 S08 4단계는 혜택 요소를 첫 화면 아래로 걸치게 옮겨 만든 것이다.\n")

    # ---- E0
    A("## E0. 수렴 검사\n")
    A(f"봇 수마다 seed 다섯 개의 제출 전환율. 표준편차는 표본 표준편차(%p). 규칙: 세 페이지 모두 표준편차 "
      f"{meta['std_limit_pp']}%p 이하이고 이탈 사유 1위가 다섯 seed 모두 같은 가장 작은 봇 수.\n")
    rows = []
    for n in sorted({int(r["n_bots"]) for r in conv}):
        row = [f"{n:,}"]
        ok = True
        for p in pages.PAGES:
            r = next(x for x in conv if x["page"] == p and int(x["n_bots"]) == n)
            row += [f(r["std_pp"]), f"{f(r['min_pct'], 1)}~{f(r['max_pct'], 1)}",
                    "같음 " + r["top1_by_seed"].split("|")[0] if r["top1_same"] == "yes" else "다름 " + r["top1_by_seed"]]
            ok = ok and r["meets_rule"] == "yes"
        rows.append(row + ["충족" if ok else "-"])
    head = ["봇 수"]
    for p in pages.PAGES:
        head += [f"{PAGE_KO[p]} 표준편차", f"{PAGE_KO[p]} 최소~최대(%)", f"{PAGE_KO[p]} 이탈 사유 1위"]
    A(table(head + ["규칙"], rows))
    A("")
    A(f"- 정한 봇 수: **{n_bots:,}명**" + ("" if meta["rule_met"] else " (규칙을 충족하는 봇 수가 없어 가장 큰 값을 씀)"))
    A("- 잡음 기준(그 봇 수에서의 전환율 표준편차): " +
      ", ".join(f"{PAGE_KO[p]} {meta['noise_pp'][p]:.2f}%p" for p in pages.PAGES))
    floor = [p for p in pages.PAGES
             if all(float(r["max_pct"]) == 0.0 for r in conv if r["page"] == p)]
    if floor:
        A("- **" + ", ".join(PAGE_KO[p] for p in floor) + " 페이지는 모든 봇 수·모든 seed에서 제출 전환율이 0%였다.** "
          "그래서 이 페이지의 잡음 기준이 0이고, 이 페이지에서는 전환율 변화로 숫자를 구분할 수 없다 "
          "(이탈 사유 1위가 바뀌는지만 잡힌다). 설계에서 정한 페이지 구성이라 바꾸지 않았다.")
    A("- 그림: `fig_convergence.svg`\n")

    # ---- E1
    by, order = _param_rows(params)
    counts = {c: sum(1 for k in order if by[k][0]["class"] == c) for c in CLASS_ORDER}
    A("## E1. 숫자 하나씩 (0.8배, 1.2배)\n")
    A(f"엔진이 읽는 숫자 {len(order)}개. 분류: 지배적 {counts['지배적']}개, 민감 {counts['민감']}개, 둔감 {counts['둔감']}개.\n")
    big5 = [k for k in order if by[k][0]["class"] == "지배적" and any(abs(float(r["delta_pp"])) >= 5 for r in by[k])]
    flip_only = [k for k in order if by[k][0]["class"] == "지배적" and k not in big5]
    flips = sorted({f"{PAGE_KO[r['page']]} {r['top1_base']}→{r['top1']}" for k in order for r in by[k]
                    if r["top_changed"] == "yes"})
    A(f"- 지배적 {counts['지배적']}개 가운데 전환율이 5%p 이상 움직인 것은 {len(big5)}개, "
      f"전환율 변화는 5%p 미만인데 이탈 사유 1위가 바뀌어서 지배적이 된 것은 {len(flip_only)}개다.")
    A("- 이탈 사유 1위가 바뀐 경우의 종류: " + (", ".join(flips) if flips else "없음") + "\n")
    A("값은 기준 실행 대비 제출 전환율 변화(%p), `0.8배 / 1.2배` 순. 굵은 글씨는 5%p 이상. "
      "‡는 그 페이지에서 이탈 사유 1위가 바뀐 것.\n")
    rows = []
    for k in order:
        row = [f"`{k}`", by[k][0]["class"]]
        worst = 0.0
        for p in pages.PAGES:
            cellv = []
            for var in ("x0.8", "x1.2"):
                r = next((x for x in by[k] if x["page"] == p and x["variant"] == var), None)
                if r is None:
                    cellv.append("-")
                    continue
                d = float(r["delta_pp"])
                worst = max(worst, 0.0 if r["ratio"] == "inf" else float(r["ratio"]))
                s = f(d, 2, True)
                if abs(d) >= 5:
                    s = f"**{s}**"
                if r["top_changed"] == "yes":
                    s += f"‡({r['top1_base']}→{r['top1']})"
                cellv.append(s)
            row.append(" / ".join(cellv))
        note = next((x["note"] for x in by[k] if x["note"]), "")
        rows.append(row + [f(worst, 2), note])
    A(table(["숫자", "분류", *[PAGE_KO[p] for p in pages.PAGES], "잡음 대비(최대)", "메모"], rows))
    A("")
    A("- 그림: `fig_params_delta_light.svg`, `fig_params_delta_mid.svg`, `fig_params_delta_heavy.svg`")
    A("- 전체 값(상위 3개 사유 포함): `params_summary.csv`\n")

    # ---- E2
    e2 = [r for r in params if r["exp"] == "E2"]
    A("## E2. 클릭 기울기 (`click_tau`)\n")
    A("0.1이 기준 실행이다. 값은 제출 전환율(%)과 기준 대비 변화(%p), 이탈 사유 1위.\n")
    A(table(["click_tau", *[PAGE_KO[p] for p in pages.PAGES]],
            [[v.lstrip("="), *[next(f"{f(r['conv_pct'], 1)}% ({f(r['delta_pp'], 2, True)}) {r['top1']}"
                                    for r in e2 if r["variant"] == v and r["page"] == p) for p in pages.PAGES]]
             for v in dict.fromkeys(r["variant"] for r in e2)]))
    A("")

    # ---- E3
    A("## E3. S23의 T3 조절 (`w23`)\n")
    A("중간 페이지에서 S23만 4단계·2단계로 바꾼 두 가지. 값은 제출 전환율(%) / 의향 이탈 비율(%).\n")
    groups = ["all", *[f"T3={i}" for i in range(1, 6)]]
    rows = []
    for s23 in dict.fromkeys(r["s23_target"] for r in w23):
        for w in dict.fromkeys(r["w23"] for r in w23):
            mine = {r["group"]: r for r in w23 if r["s23_target"] == s23 and r["w23"] == w}
            rows.append([f"{s23}단계 (실제 {mine['all']['s23_level']})", w,
                         *[f"{f(mine[g]['conv_pct'], 1)} / {f(mine[g]['exit_intent_pct'], 1)}" for g in groups],
                         mine["all"]["top1"]])
    A(table(["S23", "w23", "전체", *[f"T3 {i}단계" for i in range(1, 6)], "이탈 사유 1위"], rows))
    A("")

    # ---- E4
    A("## E4. 축별 민감도\n")
    A("(가) 단계별: 기준 실행에서 그 축 1단계와 5단계 봇의 제출 전환율(%). "
      "(나) 고정: 모든 봇의 그 축을 3단계로 바꿨을 때 전체 전환율 변화(%p). 분류는 (나)로 한다.\n")
    rows = []
    ax_cls = {}
    for ax in core.AXIS_KEYS:
        mine = {r["page"]: r for r in axes if r["axis"] == ax}
        if not mine:
            continue
        ax_cls[ax] = next(iter(mine.values()))["class"]
        row = [ax, ax_cls[ax]]
        for p in pages.PAGES:
            r = mine[p]
            d = f(r["delta_pp"], 2, True)
            if abs(float(r["delta_pp"])) >= 5:
                d = f"**{d}**"
            if r["top_changed"] == "yes":
                d += f"‡({r['top1_base']}→{r['top1']})"
            row.append(f"{f(r['level1_conv_pct'], 1)} → {f(r['level5_conv_pct'], 1)} ; 고정 {d} (잡음 대비 {f(r['ratio'], 2)})")
        rows.append(row)
    A(table(["축", "분류", *[f"{PAGE_KO[p]}: 1단계 → 5단계 ; 3으로 고정" for p in pages.PAGES]], rows))
    A("")
    A("- 단계별 결말 분포와 단계별 이탈 사유 1위: `axes_levels.csv`. 봇 v0.9는 축끼리 상관이 있어(T4–T5 +0.525) "
      "단계별 차이에는 다른 축의 몫이 섞여 있다. (나)는 그 축 하나만 바꾼 것이다.")
    A("- T7은 v0.9에서 대부분 개인 난수라 봇을 T7로 나눠도 다른 축과 거의 무관하다.\n")

    # ---- E5
    A("## E5. T4 × T5 조합\n")
    A("기준 실행의 봇을 T4 단계(세로) × T5 단계(가로)로 나눈 제출 전환율(%)과 봇 수. `*`는 30명 미만. "
      "인내 이탈·미룸 비율은 `t4t5_grid.csv`.\n")
    for p in pages.PAGES:
        cell = {(int(r["T4"]), int(r["T5"])): r for r in grid if r["page"] == p}
        if not cell:
            continue
        A(f"**{PAGE_KO[p]}**\n")
        A(table(["T4 \\ T5", *[f"T5 {i}" for i in range(1, 6)]],
                [[f"T4 {a}", *[f"{f(cell[a, b]['conv_pct'], 1)}{'*' if cell[a, b]['under_30'] == 'yes' else ''} "
                               f"(n={cell[a, b]['n']})" for b in range(1, 6)]] for a in range(1, 6)]))
        A("")
        A("표에 보이는 사실 (30명 미만 칸 제외):")
        for line in _grid_facts(grid, p):
            A(f"- {line}")
        A("")
    A("- 그림: `fig_t4t5_conversion.svg`\n")

    # ---- E6
    A("## E6. 봇 v0.8 대 v0.9\n")
    if pool:
        A(f"봇 집단만 바꾸고 같은 seed·봇 수·페이지. 뽑힌 사람의 persona_uuid 일치율 {f(pool[0]['uuid_match_pct'], 1)}% "
          f"(순서까지 같음: {'예' if pool[0]['same_order'] == 'yes' else '아니오'}).\n")
        A("같은 사람의 단계가 두 집단에서 같은 비율(%): " +
          ", ".join(f"{ax} {f(pool[0][f'same_{ax}_pct'], 1)}" for ax in core.AXIS_KEYS) + "\n")
        rows = []
        for p in pages.PAGES:
            for ver in ("v0.9", "v0.8"):
                r = next(x for x in pool if x["page"] == p and x["pool"] == ver)
                rows.append([PAGE_KO[p], ver, f(r["conv_pct"], 1), f(r["delta_pp_vs_v0.9"], 2, True) if ver == "v0.8" else "기준",
                             f(r["exit_intent_pct"], 1), f(r["exit_patience_pct"], 1), f(r["unseen_pct"], 1),
                             f(r["deferred_pct"], 1), r["top3"]])
        A(table(["페이지", "봇", "제출 전환(%)", "v0.9 대비(%p)", "의향 이탈(%)", "인내 이탈(%)", "못 봄(%)", "미룸(%)",
                 "이탈 사유 상위 3"], rows))
        A("")
        A("- 잡음 기준: " + ", ".join(f"{PAGE_KO[p]} {meta['noise_pp'][p]:.2f}%p" for p in pages.PAGES) + "\n")
    else:
        A("봇 집단 v0.8이 DB에 없어 건너뜀.\n")

    # ---- 목록
    A("## 두 목록\n")
    A("목록만 만든다. 이 측정으로 숫자를 고치거나 지우지 않는다.\n")
    dom = [k for k in order if by[k][0]["class"] == "지배적"]
    ins = [k for k in order if by[k][0]["class"] == "둔감"]
    sen = [k for k in order if by[k][0]["class"] == "민감"]
    A(f"**근거 필요 (지배적인 숫자 {len(dom)}개)**: ±20%로 흔들면 어느 페이지에서든 전환율이 5%p 이상 움직이거나 이탈 사유 1위가 바뀐다.\n")
    for k in dom:
        big = max(by[k], key=lambda r: abs(float(r["delta_pp"])))
        flip = sorted({f"{PAGE_KO[r['page']]} {r['variant']} {r['top1_base']}→{r['top1']}" for r in by[k] if r["top_changed"] == "yes"})
        A(f"- `{k}`: 가장 큰 변화 {f(big['delta_pp'], 2, True)}%p ({PAGE_KO[big['page']]}, {big['variant']})"
          + (f". 이탈 사유 1위 바뀜: {', '.join(flip)}" if flip else ""))
    if not dom:
        A("- 없음")
    A("")
    A(f"**고정·삭제 후보 (둔감한 숫자 {len(ins)}개)**: ±20%로 흔들어도 세 페이지 모두에서 변화가 잡음의 2배 미만이고 이탈 사유 1위가 그대로다. "
      "이 세 페이지에서 그렇다는 것이고, 그 숫자가 쓰이는 상황이 페이지에 없어서일 수도 있다.\n")
    A(", ".join(f"`{k}`" for k in ins) if ins else "없음")
    A("")
    A(f"**민감 (영향은 있지만 결론은 그대로, {len(sen)}개)**: " + (", ".join(f"`{k}`" for k in sen) if sen else "없음") + "\n")
    if ax_cls:
        A("**축**: " + ", ".join(f"{ax} {c}" for ax, c in ax_cls.items()) + "\n")

    A("## 설계대로 하지 못했거나 설계에 없던 것\n")
    A("- 그림은 그림 라이브러리(matplotlib)가 개발 환경에 없어 SVG를 직접 썼다. 라벨은 영문·기호다.")
    A("- 이탈 사유의 슬롯별 비율: 엔진의 `exit_share`는 요소별이다. 같은 식을 이벤트의 슬롯 번호로 묶어 계산했다 (엔진_패치노트.md 8-9에 미리 적음).")
    A("- E1의 대상에서 `t2_reach_depth_pct`를 뺐다. 깊이 단위가 화면 수라 엔진이 읽지 않는다.")
    A("- 설계의 산출물 목록에 없는 파일을 더했다: `axes_levels.csv`(E4 (가) 단계별 표), `run_meta.json`(정한 봇 수와 잡음 기준).")
    A("- 0~1로 자른 숫자와 그대로 둔 글자 값은 E1 표의 메모 칸에 있다.\n")
    A("## 다시 돌리기\n")
    A("```\npython -I -X utf8 tools/sensitivity/run.py --exp all\n```\n")
    A("같은 명령을 두 번 돌리면 이 폴더의 파일이 바이트 단위로 같다. 실행별 원자료는 `data/sensitivity/`(git 제외)에 있다.")
    (out / "summary.md").write_text("\n".join(L) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else pages.ROOT / "docs" / "validation" / "sensitivity_v1")
    print("summary.md와 그림을 다시 만듦")
