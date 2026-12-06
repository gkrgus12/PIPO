"""스크린샷 위 이탈 지점 그림 + 요소별 이탈표 (run 폴더 → PNG, Markdown).

사용: python -I -X utf8 -m pipo.report.overlay <run_dir> <fixture.json> <screenshot.png> [out_prefix]

- 왼쪽: 스크린샷. landing 요소마다 그 요소에서 끝난 봇 수(이탈·미룸)와 클릭 수를 표시
- 오른쪽: CTA 클릭 뒤 참여 단계(funnel)별 남은 봇 수와 이탈 수
- 결과 숫자는 임시값(placeholder)이 들어간 실행이면 제목에 표시
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from PIL import Image  # noqa: E402

from matplotlib import font_manager  # noqa: E402

_have = {f.name for f in font_manager.fontManager.ttflist}
plt.rcParams["font.family"] = next((f for f in ("Malgun Gothic", "AppleGothic", "NanumGothic") if f in _have), "sans-serif")
plt.rcParams["axes.unicode_minus"] = False

END_KO = {"exit_intent": "의향 이탈", "exit_patience": "인내 이탈", "deferred": "미룸", "unseen": "못 봄",
          "convert_click": "클릭 전환", "convert_submit": "제출 전환"}


def _read_jsonl(p: Path) -> list[dict]:
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def tables(run_dir: Path, fixture: dict) -> tuple[list[dict], list[dict], dict]:
    sessions = _read_jsonl(run_dir / "sessions.jsonl")
    n = len(sessions)
    ends = collections.Counter((s["end_type"], s["end_element_id"]) for s in sessions)
    clicks = collections.Counter(s["click_element_id"] for s in sessions if s.get("clicked"))
    axes = collections.defaultdict(collections.Counter)
    for s in sessions:
        if s["end_type"] in ("exit_intent", "exit_patience"):
            axes[s["end_element_id"]][s.get("end_axis")] += 1
    share = collections.Counter()
    for s in sessions:
        for k, v in (s.get("exit_share") or {}).items():
            share[k] += v
    els = sorted(fixture["elements"], key=lambda e: (e.get("phase") != "landing", e.get("step_no") or 0,
                                                     e.get("order_idx", 0)))
    landing, funnel = [], []
    remaining = sum(clicks.values())
    for e in els:
        eid = e["element_id"]
        row = dict(element_id=eid, kind=e.get("kind"), y=(e.get("bbox") or [0, 0, 0, 0])[1],
                   sticky=bool(e.get("sticky")), clicks=clicks.get(eid, 0),
                   exit_intent=ends.get(("exit_intent", eid), 0), exit_patience=ends.get(("exit_patience", eid), 0),
                   deferred=ends.get(("deferred", eid), 0), unseen=ends.get(("unseen", eid), 0),
                   submit=ends.get(("convert_submit", eid), 0), axes=dict(axes.get(eid, {})),
                   share=round(share.get(eid, 0.0), 1))
        if e.get("phase") == "funnel":
            row["entered"] = remaining
            remaining -= row["exit_intent"] + row["exit_patience"]
            funnel.append(row)
        else:
            landing.append(row)
    totals = dict(n=n, clicked=sum(clicks.values()), submitted=sum(1 for s in sessions if s.get("submitted")),
                  ends=dict(collections.Counter(s["end_type"] for s in sessions)))
    return landing, funnel, totals


def draw(run_dir: Path, fixture: dict, shot: Path, out_png: Path) -> None:
    cfg = json.loads((run_dir / "run_config.json").read_text(encoding="utf-8"))
    landing, funnel, tot = tables(run_dir, fixture)
    img = Image.open(shot)
    W, H = img.size
    fig = plt.figure(figsize=(11, 15), dpi=110)
    ax = fig.add_axes([0.03, 0.03, 0.42, 0.90])
    ax.imshow(img, extent=(0, W, H, 0))
    ax.set_xlim(0, W + 260)
    ax.set_ylim(H, 0)
    ax.axis("off")
    for r in landing:
        y = r["y"] if not r["sticky"] else 740
        lost = r["exit_intent"] + r["exit_patience"] + r["deferred"] + r["unseen"]
        if not (lost or r["clicks"]):
            continue
        txt = []
        if r["clicks"]:
            txt.append(f"클릭 {r['clicks']}")
        if lost:
            txt.append(f"끝남 {lost}")
        ax.plot([W - 6, W + 8], [y, y], color="black", lw=1.2)
        ax.text(W + 12, y, f"{r['element_id']}{' (고정)' if r['sticky'] else ''}\n" + " · ".join(txt),
                va="center", fontsize=7.5)
    # funnel 패널
    fx = fig.add_axes([0.55, 0.40, 0.42, 0.45])
    names = [r["element_id"] for r in funnel]
    entered = [r["entered"] for r in funnel]
    exits = [r["exit_intent"] + r["exit_patience"] for r in funnel]
    ypos = list(range(len(funnel)))[::-1]
    fx.barh(ypos, entered, color="#d9d9d9", label="도착한 봇")
    fx.barh(ypos, exits, color="#404040", label="여기서 이탈")
    for yp, r in zip(ypos, funnel):
        ax_txt = ", ".join(f"{k} {v}" for k, v in r["axes"].items()) or "-"
        fx.text(max(r["entered"], 1) + 1, yp, f"도착 {r['entered']} / 이탈 {r['exit_intent'] + r['exit_patience']}"
                f" ({ax_txt})", va="center", fontsize=8)
    fx.set_yticks(ypos, names, fontsize=8)
    fx.set_xlim(0, max(entered + [1]) * 1.6)
    fx.set_xlabel("봇 수")
    fx.set_title("CTA 클릭 뒤 참여 단계 (손으로 적은 단계)", fontsize=10)
    fx.legend(fontsize=8, loc="lower right", frameon=False)
    for s in ("top", "right"):
        fx.spines[s].set_visible(False)
    tx = fig.add_axes([0.55, 0.05, 0.42, 0.30])
    tx.axis("off")
    ends = tot["ends"]
    lines = [f"봇 {tot['n']}명 · 타깃 {cfg['age_range']}세 · seed {cfg['seed']} · 엔진 {cfg['engine_version']}",
             f"CTA 클릭 {tot['clicked']}명 · 참여 완료 {tot['submitted']}명", ""]
    lines += [f"{END_KO.get(k, k)}: {v}" for k, v in sorted(ends.items(), key=lambda kv: -kv[1])]
    lines += ["", f"임시값(TBD) {len(cfg.get('placeholder_keys') or [])}개 사용" if cfg.get("has_placeholder") else "",
              f"미채점 축(3단계 고정): {', '.join(cfg.get('unscored_axes') or [])}, INT",
              "절대 전환율이 아니라 같은 봇 집단의 변형 전후 비교용"]
    tx.text(0, 1, "\n".join(lines), va="top", fontsize=9)
    fig.suptitle(f"{cfg['page_id']}: 봇이 끝난 지점" + (" [임시값 실행]" if cfg.get("has_placeholder") else ""),
                 fontsize=13, x=0.03, ha="left")
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png)
    plt.close(fig)


def markdown(run_dir: Path, fixture: dict) -> str:
    landing, funnel, tot = tables(run_dir, fixture)
    out = ["| 요소 | 종류 | 클릭 | 의향 이탈 | 인내 이탈 | 미룸 | 못 봄 | 누적 지분 합 |", "|---|---|---|---|---|---|---|---|"]
    for r in landing:
        if any(r[k] for k in ("clicks", "exit_intent", "exit_patience", "deferred", "unseen")) or r["share"]:
            out.append(f"| {r['element_id']} | {r['kind']} | {r['clicks']} | {r['exit_intent']} | {r['exit_patience']} "
                       f"| {r['deferred']} | {r['unseen']} | {r['share']} |")
    out += ["", "| 참여 단계 | 도착 | 의향 이탈 | 인내 이탈 | 이탈 축 | 누적 지분 합 |", "|---|---|---|---|---|---|"]
    for r in funnel:
        out.append(f"| {r['element_id']} | {r['entered']} | {r['exit_intent']} | {r['exit_patience']} "
                   f"| {r['axes'] or '-'} | {r['share']} |")
    return "\n".join(out)


def main() -> None:
    run_dir, fx, shot = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    prefix = Path(sys.argv[4]) if len(sys.argv) > 4 else run_dir / "figures" / "overlay"
    fixture = json.loads(fx.read_text(encoding="utf-8"))
    draw(run_dir, fixture, shot, prefix.with_suffix(".png"))
    prefix.with_suffix(".md").write_text(markdown(run_dir, fixture) + "\n", encoding="utf-8")
    print(f"-> {prefix.with_suffix('.png').as_posix()}, {prefix.with_suffix('.md').as_posix()}")


if __name__ == "__main__":
    main()
