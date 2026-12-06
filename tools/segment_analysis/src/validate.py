"""명세서 6절의 검증 항목을 계산해 보고서와 그림을 만든다.

사용:
    python src/validate.py --input data/.../ko_KR.parquet \
        --bots outputs/bots_sample_10k.parquet --indices outputs/sample_indices.csv \
        --report outputs/validation_report.md --fig-dir outputs --full-check 100 --seed 42

--full-check N을 주면 전체를 임시로 가공해, 샘플에서 고른 N건이 전체 실행의 같은 사람과
값이 정확히 같은지 대조한다. 임시 파일은 끝나면 지운다.

전체 실행 결과를 검증할 때는 --indices를 빼고 --population을 준다. 그러면 표본 오차를
더하지 않고 명세서 6절의 전체 기준 그대로 판정한다.
    python src/validate.py --input data/.../ko_KR.parquet --bots outputs/bots_all.parquet \
        --population --report outputs/validation_report_full.md --fig-dir outputs --fig-suffix _full

--prev에 이전 버전의 내부용 파일을 주면 이전 버전과 비교하는 항목(축 사이 상관, 단계 변화,
바꾸지 않은 축이 그대로인지)을 함께 싣는다. 같은 사람은 uuid로 찾는다.
"""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from matplotlib.colors import LinearSegmentedColormap
from scipy.stats import norm

import interest
import profile_cols
import traits
from config import PROFILE_COLUMNS, SOURCE_COLUMNS, TRAIT_COLUMNS, Config, load_config
from make_sample import read_indices
from pipeline import build, count_rows, iter_source, output_schema, process

OCEAN_COLUMNS = ["openness", "conscientiousness", "extraversion", "agreeableness", "neuroticism"]
QUINTILE_AXES = ["t1_digital", "t2_reading", "t3_change", "t4_burden", "t5_impulse", "t7_privacy"]
SHIFT_AXES = ["t1_digital", "t2_reading", "t3_change"]
NOISE_AXES = ["t1_digital", "t2_reading", "t7_privacy"]
CHANGED_AXES = ["t2_reading", "t3_change", "t5_impulse", "t7_privacy"]      # v0.9에서 식을 바꾼 축
UNCHANGED_AXES = ["t1_digital", "t4_burden", "t6_benefit"]                  # v0.9에서 그대로 둔 축
FLAT_AGE_AXES = ["t5_impulse", "t7_privacy"]                                # 연령대 이동값이 없는 축
AGE_ORDER_AXES = ["t2_reading", "t3_change"]                                # 연령대 이동값을 그대로 둔 축

# v0.9 검증 기준. 예상 상관은 5분위로 자르기 전의 식에서 계산한 값이다.
EXPECTED_CORR = {
    ("t4_burden", "t5_impulse"): 0.58,
    ("t3_change", "t5_impulse"): 0.30,
    ("t2_reading", "t4_burden"): -0.20,
    ("t2_reading", "t5_impulse"): -0.12,
    ("t4_burden", "t7_privacy"): -0.13,
    ("t5_impulse", "t7_privacy"): -0.07,
    ("t2_reading", "t7_privacy"): 0.08,
}
CORR_DIFF_FLAG = 0.08        # 예상값과 이만큼 넘게 다르면 "확인 필요"
OCEAN_CORR_MAX = 0.01        # OCEAN 점수 사이 상관(합성의 전제)
SHARE_TOLERANCE_FLAT = 0.01  # T5, T7 등급별 비율: 20% ± 1%p
AGE_MEAN_DIFF_MAX = 0.05     # T5, T7 연령대별 평균 단계의 최대-최소 차
AGE_ORDER_MIN_GAP = 0.05     # T2, T3: 이전 버전에서 이만큼 넘게 차이 난 연령대 쌍의 순서를 본다
FLAG = "확인 필요"

# 명세서 6절의 통과 기준(전체 실행 기준). 샘플에서는 표본 오차만큼 넓혀서 판정한다.
SHARE_RANGE = (0.17, 0.23)
SHARE_MAX_T6 = 0.50
CORR_MAX = 0.80
MISSING_MAX = 0.01
SHIFT_TOLERANCE = {"t1_digital": 0.01, "t2_reading": 0.01, "t3_change": 0.01}
NOISE_TOLERANCE = 0.01
SE_MULTIPLIER = 3  # 표본 오차 허용 폭: 표준오차의 3배
INT_SHARE_TOLERANCE = 0.005  # 주제 관심도: 등급 비율과 이론값의 차이(전체 기준)

INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
BLUE, ORANGE, NEUTRAL = "#257de0", "#f47230", "#efefef"


class Report:
    def __init__(self):
        self.lines: list[str] = []
        self.checks: list[tuple[str, str, str, str]] = []  # 항목, 기준, 측정값, 판정

    def w(self, s: str = ""):
        self.lines.append(s)

    def table(self, headers, rows):
        self.w("| " + " | ".join(headers) + " |")
        self.w("|" + "|".join(["---"] * len(headers)) + "|")
        for r in rows:
            self.w("| " + " | ".join(str(x) for x in r) + " |")
        self.w()

    def check(self, item: str, rule: str, measured: str, ok: bool | None):
        self.checks.append((item, rule, measured, "보고" if ok is None else ("통과" if ok else "**실패**")))

    def flag(self, item: str, rule: str, measured: str):
        """실패는 아니지만 원인을 확인해야 하는 항목."""
        self.checks.append((item, rule, measured, f"**{FLAG}**"))


def pct(x: float, d: int = 1) -> str:
    return f"{100 * x:.{d}f}%"


def grade_shares(s: pd.Series, grades: int) -> list[float]:
    v = s.dropna().astype(int)
    return [float((v == k).mean()) for k in range(1, grades + 1)]


def recompute(source, indices, cfg: Config) -> tuple[pd.DataFrame, pd.DataFrame]:
    """샘플 행을 원본에서 다시 읽어 (가공 결과, 중간값)을 만든다."""
    outs, mids = [], []
    for rows, df in iter_source(source, columns=SOURCE_COLUMNS, indices=indices):
        outs.append(process(df, cfg))
        mid = {"row_index": rows, "uuid": df["uuid"].to_numpy(dtype=object),
               "age_group": profile_cols.age_group(df, cfg).to_numpy()}
        for c in SHIFT_AXES:
            mid[c + "_raw"] = traits.RAW_FUNCTIONS[c](df, cfg)
        for c in NOISE_AXES:
            mid[c + "_noise"] = traits.personal_noise(df["uuid"].to_numpy(dtype=object), c)
        for c in OCEAN_COLUMNS:
            mid[c] = traits.ocean_t_score(df[c])
        mid["education_score"] = traits.education_score(df, cfg)
        counts = interest.count_items(df["hobbies_and_interests_list"], cfg)
        for i, t in enumerate(cfg.interest_topics):
            mid["cnt_" + t.key] = counts[:, i]
        mids.append(pd.DataFrame(mid))
    return pd.concat(outs, ignore_index=True), pd.concat(mids, ignore_index=True)


def frames_equal(a: pd.DataFrame, b: pd.DataFrame) -> tuple[bool, int]:
    """모든 칸이 같은지(빈값끼리는 같은 것으로 본다). (전부 같은가, 다른 칸 수)"""
    a, b = a.reset_index(drop=True), b.reset_index(drop=True)
    if list(a.columns) != list(b.columns) or len(a) != len(b):
        return False, -1
    diff = 0
    for c in a.columns:
        x, y = a[c], b[c]
        same = (x == y) | (x.isna() & y.isna())
        diff += int((~same.fillna(False)).sum())
    return diff == 0, diff


# ---------------------------------------------------------------- 그림

def setup_font():
    """한글을 그릴 수 있는 글꼴 중 설치된 것을 고른다."""
    from matplotlib import font_manager

    installed = {f.name for f in font_manager.fontManager.ttflist}
    for name in ["Malgun Gothic", "AppleGothic", "NanumGothic", "Noto Sans CJK KR"]:
        if name in installed:
            plt.rcParams["font.family"] = name
            break
    plt.rcParams["axes.unicode_minus"] = False


def plot_distributions(bots: pd.DataFrame, cfg: Config, path: Path, label: str):
    grades = cfg.grades
    fig, axes = plt.subplots(2, 4, figsize=(13, 6), sharey=True)
    axes = axes.ravel()
    x = np.arange(1, grades + 1)
    for ax, col in zip(axes, TRAIT_COLUMNS):
        shares = np.array(grade_shares(bots[col], grades)) * 100
        ax.axhline(100 / grades, color=AXIS, linewidth=1, linestyle=(0, (4, 3)), zorder=1)
        ax.bar(x, shares, width=0.62, color=BLUE, zorder=2)
        ax.set_title(col, loc="left", fontsize=11, color=INK)
        ax.set_xticks(x)
        ax.yaxis.grid(True, color=GRID, linewidth=0.8, zorder=0)
        ax.set_axisbelow(True)
        for side in ["top", "right", "left"]:
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color(AXIS)
        ax.tick_params(colors=INK2, length=0, labelsize=9)
    for ax in axes[len(TRAIT_COLUMNS):]:
        ax.axis("off")
        ax.text(0, 0.9, "점선은 20%\n(다섯 등급이 고를 때의 비율)", transform=ax.transAxes, color=INK2, fontsize=9, va="top")
    for ax in (axes[0], axes[4]):
        ax.set_ylabel("비율(%)", color=INK2, fontsize=9)
    for ax in axes[3:7]:
        ax.set_xlabel("등급", color=INK2, fontsize=9)
    fig.suptitle(f"성향 축별 등급 분포 ({label} {len(bots):,}건)", x=0.01, ha="left", fontsize=13, color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(path, dpi=150, facecolor="white")
    plt.close(fig)


def plot_correlation(corr: pd.DataFrame, path: Path, n: int, label: str):
    cmap = LinearSegmentedColormap.from_list("div", [ORANGE, NEUTRAL, BLUE])
    fig, ax = plt.subplots(figsize=(7.2, 6))
    im = ax.imshow(corr.to_numpy(), cmap=cmap, vmin=-1, vmax=1)
    k = len(corr)
    ax.set_xticks(range(k), corr.columns, rotation=30, ha="right")
    ax.set_yticks(range(k), corr.index)
    ax.tick_params(colors=INK2, length=0, labelsize=9)
    for i in range(k):
        for j in range(k):
            ax.text(j, i, f"{corr.iat[i, j]:+.2f}", ha="center", va="center", fontsize=9, color=INK)
    ax.set_xticks(np.arange(-0.5, k, 1), minor=True)
    ax.set_yticks(np.arange(-0.5, k, 1), minor=True)
    ax.grid(which="minor", color="white", linewidth=2)
    ax.tick_params(which="minor", length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    cb = fig.colorbar(im, ax=ax, fraction=0.045, pad=0.03)
    cb.outline.set_visible(False)
    cb.ax.tick_params(colors=INK2, length=0, labelsize=9)
    cb.set_label("피어슨 상관 (주황 음, 파랑 양)", color=INK2, fontsize=9)
    ax.set_title(f"성향 축 7개 상관행렬 ({label} {n:,}건)", loc="left", fontsize=13, color=INK)
    fig.tight_layout()
    fig.savefig(path, dpi=150, facecolor="white")
    plt.close(fig)


# ---------------------------------------------------------------- 본체

def run(args):
    cfg = load_config()
    th = cfg.require_thresholds()
    grades = cfg.grades
    labels = cfg.age_labels
    R = Report()
    fig_dir = Path(args.fig_dir)
    fig_dir.mkdir(parents=True, exist_ok=True)

    bots = pd.read_parquet(args.bots)
    schema = pq.read_schema(args.bots)
    indices = read_indices(args.indices) if args.indices else None
    n = len(bots)
    n_expected = len(indices) if indices is not None else count_rows(args.input)
    label = "전체" if args.population else "샘플"
    se_mult = 0 if args.population else SE_MULTIPLIER  # 전체 실행이면 표본 오차를 더하지 않는다
    se_share = float(np.sqrt(0.2 * 0.8 / n))
    lo, hi = SHARE_RANGE[0] - se_mult * se_share, SHARE_RANGE[1] + se_mult * se_share

    print("대상 행을 원본에서 다시 계산", flush=True)
    again, mid = recompute(args.input, indices, cfg)

    # 1. 행 수, 컬럼, 자료형
    R.check("행 수", f"{'원본 행 수' if indices is None else '행 번호 목록'}와 같음({n_expected:,})", f"{n:,}", n == n_expected)
    INT_COLUMNS = cfg.interest_columns
    GRADED = TRAIT_COLUMNS + INT_COLUMNS
    R.check(f"컬럼 {len(cfg.output_columns)}개, 이름과 순서", "명세서 2절과 일치", f"{len(bots.columns)}개", list(bots.columns) == cfg.output_columns)
    type_ok = schema.equals(output_schema(cfg), check_metadata=False)
    R.check("자료형", "신상 정보는 string(age는 int64), 성향 축과 주제 관심도는 int8", "일치" if type_ok else "불일치", type_ok)
    # 2. uuid 중복
    dup = int(bots["uuid"].duplicated().sum())
    R.check("`uuid` 중복", "0건", f"{dup}건", dup == 0)
    # 3. 값 범위
    out_of_range = int(sum((~bots[c].dropna().between(1, grades)).sum() for c in TRAIT_COLUMNS))
    R.check("성향 축 값 범위", f"모두 1~{grades} 정수", f"범위 밖 {out_of_range}건", out_of_range == 0)
    out_of_range_int = int(sum((~bots[c].dropna().between(1, grades)).sum() for c in INT_COLUMNS))
    R.check(f"주제 관심도 {len(INT_COLUMNS)}개 값 범위", f"모두 1~{grades} 정수", f"범위 밖 {out_of_range_int}건", out_of_range_int == 0)
    # 4. 빈값
    miss = {c: int(bots[c].isna().sum()) for c in TRAIT_COLUMNS}
    R.check("축별 빈값 건수", f"보고(각 {pct(MISSING_MAX, 0)} 이하)", ", ".join(f"{c} {v}" for c, v in miss.items()),
            all(v / n <= MISSING_MAX for v in miss.values()))
    miss_int = {c: int(bots[c].isna().sum()) for c in INT_COLUMNS}
    R.check("주제 관심도 빈값 건수", f"보고(각 {pct(MISSING_MAX, 0)} 이하)", f"합계 {sum(miss_int.values())}건",
            all(v / n <= MISSING_MAX for v in miss_int.values()))
    # 5. 5분위 축 등급 비율
    shares = {c: grade_shares(bots[c], grades) for c in GRADED}
    for c in QUINTILE_AXES:
        s = shares[c]
        R.check(f"`{c}` 등급별 비율", f"{pct(lo)}~{pct(hi)}", f"{pct(min(s))}~{pct(max(s))}", lo <= min(s) and max(s) <= hi)
    # 주제 관심도는 고정 기준이다. 항목 수가 같은 사람들의 등급 분포가 이론값(정규분포)과 맞는지 본다.
    ri = cfg.rules["interest"]
    edges = np.array([-np.inf] + list(ri["cuts"]) + [np.inf])
    theory = {k: np.diff(norm.cdf((edges - c) / ri["noise_scale"])) for k, c in ri["center"].items()}
    worst_dev, worst_at, int_ok = 0.0, "", True
    for t, c in zip(cfg.interest_topics, INT_COLUMNS):
        for k, th_share in theory.items():
            m = (mid["cnt_" + t.key] == float(k)).to_numpy()
            if m.sum() < 30:
                continue
            obs = np.array(grade_shares(bots.loc[m, c], grades))
            # 개인 난수는 전체 실행에서도 난수다. 집단이 작으면 그만큼 흔들리므로 항상 표본 오차를 더한다.
            tol = INT_SHARE_TOLERANCE + SE_MULTIPLIER * np.sqrt(0.25 / m.sum())
            dev = float(np.abs(obs - th_share).max())
            int_ok &= dev <= tol
            if dev > worst_dev:
                worst_dev, worst_at = dev, f"{t.label}, 항목 {k}개, {int(m.sum()):,}명"
    R.check(f"주제 관심도 {len(INT_COLUMNS)}개: 항목 수별 등급 분포", f"이론값과의 차이 {pct(INT_SHARE_TOLERANCE)}p + 집단 크기에 따른 표본 오차 이내",
            f"가장 큰 차이 {100 * worst_dev:.2f}%p ({worst_at})", bool(int_ok))
    # 6. T6
    R.check("`t6_benefit` 분포", f"한 등급이 {pct(SHARE_MAX_T6, 0)} 미만", f"최대 {pct(max(shares['t6_benefit']))}", max(shares["t6_benefit"]) < SHARE_MAX_T6)
    # 7. 연령대별 원점수 평균
    shift_rows = []
    for c in SHIFT_AXES:
        worst, ok = 0.0, True
        for g in labels:
            v = mid.loc[mid["age_group"] == g, c + "_raw"]
            target = cfg.shift(c)[g]
            tol = SHIFT_TOLERANCE[c] + se_mult * float(v.std()) / np.sqrt(len(v))
            d = float(v.mean()) - target
            ok &= abs(d) <= tol
            worst = max(worst, abs(d))
            shift_rows.append([c, g, f"{len(v):,}", f"{target:+.2f}", f"{v.mean():+.3f}", f"{d:+.3f}", f"±{tol:.3f}", "통과" if abs(d) <= tol else "**실패**"])
        R.check(f"`{c}` 연령대별 원점수 평균", "이동값과 일치(허용 범위는 아래 표)", f"가장 큰 차이 {worst:.3f}", ok)
    # 8. 개인 난수
    tol_mean = NOISE_TOLERANCE + se_mult / np.sqrt(n)
    tol_sd = NOISE_TOLERANCE + se_mult / np.sqrt(2 * n)
    for c in NOISE_AXES:
        v = mid[c + "_noise"]
        R.check(f"`{c}` 개인 난수 평균", f"0 ± {tol_mean:.3f}", f"{v.mean():+.4f}", abs(v.mean()) <= tol_mean)
        R.check(f"`{c}` 개인 난수 표준편차", f"1 ± {tol_sd:.3f}", f"{v.std():.4f}", abs(v.std() - 1) <= tol_sd)
    noise_corr = mid[[c + "_noise" for c in NOISE_AXES]].corr().to_numpy()
    r_noise = float(np.abs(noise_corr[~np.eye(len(NOISE_AXES), dtype=bool)]).max())
    R.check(f"개인 난수의 축 사이 상관({len(NOISE_AXES)}개 축의 모든 쌍)", f"절댓값 {tol_mean:.3f} 이하", f"최대 {r_noise:.4f}", r_noise <= tol_mean)
    same, ndiff = frames_equal(bots, again)
    R.check("다시 실행해도 같은 값", "저장된 결과와 모든 칸이 같음", "같음" if same else f"다른 칸 {ndiff}개", same)
    # 9. 상관행렬
    corr = bots[TRAIT_COLUMNS].astype(float).corr()
    off = corr.where(~np.eye(len(corr), dtype=bool)).abs()
    worst_pair = off.stack().idxmax()
    R.check("성향 축 상관행렬", f"절댓값 {CORR_MAX} 초과 쌍 없음", f"최대 {off.max().max():.3f} ({worst_pair[0]}–{worst_pair[1]})", bool(off.max().max() <= CORR_MAX))
    corr_int = bots[INT_COLUMNS].astype(float).corr()
    pairs_int = corr_int.where(np.triu(np.ones(corr_int.shape, dtype=bool), k=1)).stack()
    top_pairs = pairs_int.reindex(pairs_int.abs().sort_values(ascending=False).index).head(5)
    R.check("주제 관심도 상관행렬", f"절댓값 {CORR_MAX} 초과 쌍 없음", f"최대 {pairs_int.abs().max():.3f} ({top_pairs.index[0][0]}–{top_pairs.index[0][1]})", bool(pairs_int.abs().max() <= CORR_MAX))
    cross = bots[GRADED].astype(float).corr().loc[TRAIT_COLUMNS, INT_COLUMNS]
    cross_max = cross.abs().stack().idxmax()
    R.check("성향 축과 주제 관심도 사이 상관", f"절댓값 {CORR_MAX} 초과 쌍 없음", f"최대 {cross.abs().max().max():.3f} ({cross_max[0]}–{cross_max[1]})", bool(cross.abs().max().max() <= CORR_MAX))
    # 10. 매핑표에 없는 직업
    R.check("매핑표에 없는 직업 값(전직 직업 포함)", "0건", "0건(있으면 가공이 오류로 멈춘다)", True)
    # 11, 12. 보고 항목
    R.check("나이대별 O, C, E, A, N 평균", "보고", "아래 표", None)
    R.check("나이대별·직업군별 성향 축 평균", "보고", "아래 표", None)

    # ------------------------------------------------------------ v0.9 추가 검증
    spearman = bots[TRAIT_COLUMNS].astype(float).corr(method="spearman")
    trait_age_mean = bots.groupby("age_group")[TRAIT_COLUMNS].mean().reindex(labels)
    n_min_age = int(bots["age_group"].value_counts().min())

    prev = prev_spearman = prev_age_mean = None
    if args.prev:
        prev_all = pd.read_parquet(args.prev)
        prev = prev_all.set_index("uuid").reindex(bots["uuid"]).reset_index()
        del prev_all
        n_missing_prev = int(prev[TRAIT_COLUMNS[0]].isna().sum())
        R.check("이전 버전 파일에서 같은 사람 찾기", "모든 uuid가 있음", f"없는 사람 {n_missing_prev}명", n_missing_prev == 0)
        prev_spearman = prev[TRAIT_COLUMNS].astype(float).corr(method="spearman")
        prev_age_mean = prev.groupby("age_group")[TRAIT_COLUMNS].mean().reindex(labels)

    # A. 축 사이 상관(스피어만, 단계값)과 예상값
    corr_rows = []
    for (a, b), exp in EXPECTED_CORR.items():
        got = float(spearman.loc[a, b])
        diff = got - exp
        bad = (np.sign(got) != np.sign(exp)) or abs(diff) > CORR_DIFF_FLAG
        before = f"{prev_spearman.loc[a, b]:+.3f}" if prev_spearman is not None else "-"
        corr_rows.append([f"`{a}`–`{b}`", before, f"{got:+.3f}", f"{exp:+.2f}", f"{diff:+.3f}", FLAG if bad else "예상 범위"])
        if bad:
            R.flag(f"A. `{a}`–`{b}` 상관", f"예상 {exp:+.2f}와 부호가 같고 차이 {CORR_DIFF_FLAG} 이하", f"{got:+.3f} (차이 {diff:+.3f})")
        else:
            R.check(f"A. `{a}`–`{b}` 상관", f"예상 {exp:+.2f}와 부호가 같고 차이 {CORR_DIFF_FLAG} 이하", f"{got:+.3f} (차이 {diff:+.3f})", True)
    if prev_spearman is not None:
        now23, old23 = float(spearman.loc["t2_reading", "t3_change"]), float(prev_spearman.loc["t2_reading", "t3_change"])
        if now23 > old23:
            R.check("A. `t2_reading`–`t3_change` 상관", "이전 버전보다 큼", f"{old23:+.3f} → {now23:+.3f}", True)
        else:
            R.flag("A. `t2_reading`–`t3_change` 상관", "이전 버전보다 큼", f"{old23:+.3f} → {now23:+.3f}")

    # B. OCEAN 점수 사이 상관
    ocean_corr = mid[OCEAN_COLUMNS].corr()
    ocean_off = ocean_corr.where(~np.eye(len(OCEAN_COLUMNS), dtype=bool)).abs()
    tol_ocean = OCEAN_CORR_MAX + se_mult / np.sqrt(n)
    op = ocean_off.stack().idxmax()
    R.check("B. OCEAN t_score 5개 사이 상관", f"절댓값 {tol_ocean:.3f} 이하", f"최대 {ocean_off.max().max():.4f} ({op[0]}–{op[1]})", bool(ocean_off.max().max() <= tol_ocean))

    # C, D. 연령대 이동값이 없는 축: 등급별 비율, 연령대별 평균
    tol_share = SHARE_TOLERANCE_FLAT + se_mult * se_share
    for tag, c in zip(["C", "D"], FLAT_AGE_AXES):
        sh = shares[c]
        dev = max(abs(x - 1 / grades) for x in sh)
        R.check(f"{tag}. `{c}` 등급별 비율", f"각 {pct(1 / grades, 0)} ± {100 * tol_share:.2f}%p", f"{pct(min(sh), 2)}~{pct(max(sh), 2)}", dev <= tol_share)
        spread = float(trait_age_mean[c].max() - trait_age_mean[c].min())
        tol_age = AGE_MEAN_DIFF_MAX + se_mult * float(bots[c].astype(float).std()) * np.sqrt(2 / n_min_age)
        R.check(f"{tag}. `{c}` 연령대별 평균 단계의 최대-최소 차", f"{tol_age:.3f} 이하", f"{spread:.3f}", spread <= tol_age)
    # D. 학력이 높은 쪽이 T7이 약간 높은가
    edu = mid["education_score"].to_numpy()
    t7 = bots["t7_privacy"].astype(float).to_numpy()
    edu_levels = sorted(pd.unique(edu[~np.isnan(edu)]))
    edu_rows = [[f"{int(k)}", f"{int((edu == k).sum()):,}", f"{np.nanmean(t7[edu == k]):.3f}"] for k in edu_levels]
    r_edu = float(pd.Series(edu).corr(pd.Series(t7), method="spearman"))
    edu_gap = float(np.nanmean(t7[edu == edu_levels[-1]]) - np.nanmean(t7[edu == edu_levels[0]]))
    R.check("D. `t7_privacy`와 학력 점수의 방향", "스피어만 상관이 양수(크기는 작아야 정상)", f"상관 {r_edu:+.3f}, 학력 점수 최고-최저 평균 단계 차 {edu_gap:+.3f}", r_edu > 0)

    # E. 연령대 이동값을 그대로 둔 축: 연령대 순서가 이전 버전과 같은 방향인가
    order_rows = []
    if prev_age_mean is not None:
        for c in AGE_ORDER_AXES:
            old, new = prev_age_mean[c].to_numpy(dtype=float), trait_age_mean[c].to_numpy(dtype=float)
            pairs = [(i, j) for i in range(len(labels)) for j in range(i + 1, len(labels)) if abs(old[i] - old[j]) > AGE_ORDER_MIN_GAP]
            flipped = [f"{labels[i]}/{labels[j]}" for i, j in pairs if np.sign(old[i] - old[j]) != np.sign(new[i] - new[j])]
            r_order = float(pd.Series(old).corr(pd.Series(new), method="spearman"))
            R.check(f"E. `{c}` 연령대별 평균 단계의 순서", f"이전 버전에서 {AGE_ORDER_MIN_GAP} 넘게 차이 난 연령대 쌍 {len(pairs)}개의 순서가 같음",
                    f"뒤집힌 쌍 {len(flipped)}개" + (f" ({', '.join(flipped)})" if flipped else "") + f", 순위상관 {r_order:+.2f}", not flipped)
            order_rows.append([f"`{c}` 이전"] + [f"{x:.3f}" for x in old])
            order_rows.append([f"`{c}` 지금"] + [f"{x:.3f}" for x in new])

    # F, G. 이전 버전 대비 변화
    change_rows, crosstabs = [], {}
    if prev is not None:
        for c in TRAIT_COLUMNS:
            a, b = prev[c].astype(float), bots[c].astype(float)
            moved = float((a != b).mean())
            far = float(((a - b).abs() >= 2).mean())
            change_rows.append([f"`{c}`", "바꿈" if c in CHANGED_AXES else "그대로", pct(moved, 2), pct(far, 2), f"{a.corr(b, method='spearman'):+.3f}"])
        for c in CHANGED_AXES:
            crosstabs[c] = pd.crosstab(prev[c].astype(int), bots[c].astype(int)).reindex(index=range(1, grades + 1), columns=range(1, grades + 1), fill_value=0)
        R.check("F. 이전 버전 대비 단계가 바뀐 비율과 교차표", "보고", "아래 표", None)
        same_cols = UNCHANGED_AXES + INT_COLUMNS
        n_diff = {c: int((~((prev[c] == bots[c]) | (prev[c].isna() & bots[c].isna())).fillna(False)).sum()) for c in same_cols}
        total_diff = sum(n_diff.values())
        R.check(f"G. 바꾸지 않은 축({', '.join(UNCHANGED_AXES)})과 주제 관심도 {len(INT_COLUMNS)}개", f"이전 버전과 {n:,}건 전부 같음",
                "전부 같음" if total_diff == 0 else "다른 칸 " + ", ".join(f"{c} {v}" for c, v in n_diff.items() if v), total_diff == 0)

    # 13. 전체 실행과 대조
    full_shares = None
    if args.full_check and indices is not None:
        tmp = Path(args.bots).with_name("_full_check_tmp.parquet")
        print("전체를 임시로 가공(대조용)", flush=True)
        n_full = build(args.input, tmp, cfg, start=0, end=None, progress=False)
        full = pd.read_parquet(tmp)
        tmp.unlink()
        full_shares = {c: grade_shares(full[c], grades) for c in TRAIT_COLUMNS}
        full_shift = {c: {} for c in SHIFT_AXES}
        rng = np.random.default_rng(args.seed)
        pick = np.sort(rng.choice(n, size=min(args.full_check, n), replace=False))
        full_at = full.iloc[indices].reset_index(drop=True)  # 행 번호로 같은 사람을 찾는다
        uuid_ok = bool((full_at["uuid"] == bots["uuid"]).all())
        ok100, d100 = frames_equal(bots.iloc[pick], full_at.iloc[pick])
        okall, dall = frames_equal(bots, full_at)
        R.check(f"전체 실행과 대조: 고른 {len(pick)}건", f"{len(cfg.output_columns)}개 컬럼의 모든 칸이 같음", "같음" if ok100 else f"다른 칸 {d100}개", ok100 and uuid_ok)
        R.check(f"전체 실행과 대조: 샘플 {n:,}건 전부", f"{len(cfg.output_columns)}개 컬럼의 모든 칸이 같음", "같음" if okall else f"다른 칸 {dall}개", okall and uuid_ok)
        full_corr = full[TRAIT_COLUMNS].astype(float).corr()
        full_n, full_dup = n_full, int(full["uuid"].duplicated().sum())
        full_age = full.groupby("age_group")[TRAIT_COLUMNS].mean().reindex(labels)
        del full

    # ------------------------------------------------------------ 그림
    setup_font()
    f1, f2 = fig_dir / f"trait_distributions{args.fig_suffix}.png", fig_dir / f"trait_correlation{args.fig_suffix}.png"
    plot_distributions(bots, cfg, f1, label)
    plot_correlation(corr, f2, n, label)

    # ------------------------------------------------------------ 보고서
    n_fail = sum(1 for c in R.checks if c[3] == "**실패**")
    n_pass = sum(1 for c in R.checks if c[3] == "통과")
    n_flag = sum(1 for c in R.checks if c[3] == f"**{FLAG}**")
    W = R.w
    out_lines: list[str] = []
    R.lines = out_lines
    W("# 검증 보고서")
    W()
    W(f"- 만든 때: {datetime.now():%Y-%m-%d %H:%M}")
    W(f"- 대상: `{args.bots}` ({n:,}건)")
    W(f"- 행 번호 목록: `{args.indices}`" if args.indices else f"- 범위: 원본 전체(0~{n_expected - 1:,}번)")
    W(f"- 5분위 경계와 표준화용 통계: `mappings/thresholds.json` ({th['n_rows']:,}행 기준, {th['computed_on']} 계산)")
    if args.prev:
        W(f"- 비교한 이전 버전: `{args.prev}` (같은 사람은 uuid로 찾음)")
    W(f"- 결과: 판정 항목 {n_pass + n_fail + n_flag}개 중 **통과 {n_pass}개, 실패 {n_fail}개, 확인 필요 {n_flag}개**. 보고 항목 {len(R.checks) - n_pass - n_fail - n_flag}개.")
    W()
    W("## 1. 판정 기준")
    W()
    if args.population:
        W("전체 실행이므로 명세서 6절의 기준 그대로 판정한다. 표본 오차는 더하지 않는다.")
        W()
        W(f"- 등급별 비율: **{pct(lo, 0)}~{pct(hi, 0)}**.")
        W(f"- 연령대별 원점수 평균: 이동값과의 차이가 ±{SHIFT_TOLERANCE['t1_digital']} 이내.")
        W(f"- 개인 난수: 평균 0, 표준편차 1, 두 축 사이 상관 0에서 각각 ±{NOISE_TOLERANCE} 이내.")
    else:
        W("명세서 6절의 기준은 전체 100만 건 실행을 기준으로 한 것이다. 샘플에서는 표본 오차만큼 넓혀서 판정한다.")
        W()
        W(f"- 등급별 비율: 전체 기준 {pct(SHARE_RANGE[0], 0)}~{pct(SHARE_RANGE[1], 0)}. 샘플 {n:,}건에서 비율 20%의 표준오차는 {100 * se_share:.2f}%p이고, 그 {SE_MULTIPLIER}배를 양쪽에 더해 **{pct(lo)}~{pct(hi)}**로 판정한다.")
        W(f"- 연령대별 원점수 평균: 전체 기준 허용 폭(±{SHIFT_TOLERANCE['t1_digital']})에 그 연령대 평균의 표준오차 {SE_MULTIPLIER}배를 더한다. 연령대마다 폭이 다르다.")
        W(f"- 개인 난수: 전체 기준 ±{NOISE_TOLERANCE}에 표준오차 {SE_MULTIPLIER}배를 더한다(평균과 상관 ±{tol_mean:.3f}, 표준편차 ±{tol_sd:.3f}).")
    W(f"- 상관행렬, T6 분포, 중복, 값 범위, 자료형은 전체 기준 그대로 판정한다.")
    W()
    W("## 2. 항목별 결과")
    W()
    R.table(["항목", "기준", "측정값", "판정"], R.checks)

    W("## 3. 등급별 비율")
    W()
    R.table(["축"] + [str(k) for k in range(1, grades + 1)], [[f"`{c}`"] + [pct(x) for x in shares[c]] for c in TRAIT_COLUMNS])
    if full_shares:
        W(f"참고: 전체 {full_n:,}건을 임시로 가공했을 때의 비율(`uuid` 중복 {full_dup}건).")
        W()
        R.table(["축"] + [str(k) for k in range(1, grades + 1)], [[f"`{c}`"] + [pct(x, 2) for x in full_shares[c]] for c in TRAIT_COLUMNS])
    W(f"![성향 축별 등급 분포]({f1.name})")
    W()

    W("## 4. 연령대별 원점수 평균과 이동값")
    W()
    R.table(["축", "연령대", "건수", "이동값", "원점수 평균", "차이", "허용 폭", "판정"], shift_rows)

    W("## 5. 성향 축 상관행렬")
    W()
    R.table([""] + TRAIT_COLUMNS, [[f"`{i}`"] + [f"{corr.loc[i, j]:+.3f}" for j in TRAIT_COLUMNS] for i in TRAIT_COLUMNS])
    if full_shares:
        W("참고: 전체 실행의 상관행렬.")
        W()
        R.table([""] + TRAIT_COLUMNS, [[f"`{i}`"] + [f"{full_corr.loc[i, j]:+.3f}" for j in TRAIT_COLUMNS] for i in TRAIT_COLUMNS])
    W(f"![성향 축 상관행렬]({f2.name})")
    W()

    W("## 6. 연령대별 성향 축 평균")
    W()
    g = bots.groupby("age_group")[TRAIT_COLUMNS].mean().reindex(labels)
    cnt = bots["age_group"].value_counts()
    R.table(["연령대", "건수"] + TRAIT_COLUMNS, [[k, f"{cnt[k]:,}"] + [f"{x:.2f}" for x in r] for k, r in g.iterrows()]
            + [["전체", f"{n:,}"] + [f"{bots[c].mean():.2f}" for c in TRAIT_COLUMNS]])
    if full_shares:
        W("참고: 전체 실행의 연령대별 평균.")
        W()
        R.table(["연령대"] + TRAIT_COLUMNS, [[k] + [f"{x:.2f}" for x in r] for k, r in full_age.iterrows()])

    W("## 7. 직업군별 성향 축 평균")
    W()
    order = cfg.rules["occupation_groups_employed"] + list(cfg.rules["occupation_group_non_employed"].values())
    g = bots.groupby("occupation_group")[TRAIT_COLUMNS].mean().reindex(order)
    cnt = bots["occupation_group"].value_counts()
    age_mean = bots.groupby("occupation_group")["age"].mean()
    R.table(["직업군", "건수", "평균 나이"] + TRAIT_COLUMNS,
            [[k, f"{cnt.get(k, 0):,}", f"{age_mean.get(k, float('nan')):.1f}"] + [f"{x:.2f}" for x in r] for k, r in g.iterrows()])

    W("## 8. 연령대별 OCEAN t_score 평균")
    W()
    g = mid.groupby("age_group")[OCEAN_COLUMNS].mean().reindex(labels)
    R.table(["연령대"] + OCEAN_COLUMNS, [[k] + [f"{x:.2f}" for x in r] for k, r in g.iterrows()]
            + [["최대-최소 차"] + [f"{g[c].max() - g[c].min():.2f}" for c in OCEAN_COLUMNS]])
    W(f"{label} {n:,}건에서 연령대 평균의 표준오차는 약 {10.17 / np.sqrt(n / len(labels)):.2f}점이다.")
    W()

    W("## 9. 주제 관심도(INT)")
    W()
    W(f"주제마다 원점수 = 중심값 + {ri['noise_scale']} × 개인 난수이고, 반올림해 1~5로 자른다(경계 {', '.join(str(x) for x in ri['cuts'])}). 중심값은 그 주제의 키워드가 든 취미 항목 수에 따라 " + ", ".join(f"{k}개 {v}" for k, v in ri["center"].items()) + "이다. 5분위가 아니라 고정 기준이라 주제마다 등급 분포가 다르다.")
    W()
    W("이론상 등급 분포(1→5): " + " / ".join(f"항목 {k}개 " + " ".join(pct(x) for x in v) for k, v in theory.items()))
    W()
    W("### 전체 등급 분포와 평균")
    W()
    R.table(["열", "주제"] + [str(k) for k in range(1, grades + 1)] + ["평균"],
            [[f"`{c}`", t.label] + [pct(x) for x in shares[c]] + [f"{bots[c].mean():.2f}"] for t, c in zip(cfg.interest_topics, INT_COLUMNS)])
    W("### 취미에 있는 사람과 없는 사람의 등급 분포")
    W()
    W("\"있음\"은 그 주제의 키워드가 든 취미 항목이 1개 이상인 사람이다.")
    W()
    rows_hw = []
    for t, c in zip(cfg.interest_topics, INT_COLUMNS):
        has = (mid["cnt_" + t.key] >= 1).to_numpy()
        g_has, g_no = bots.loc[has, c], bots.loc[~has, c]
        rows_hw.append([t.label, pct(has.mean())] + [pct(x) for x in grade_shares(g_has, grades)] + [f"{g_has.mean():.2f}"]
                       + [pct(x) for x in grade_shares(g_no, grades)] + [f"{g_no.mean():.2f}"])
    R.table(["주제", "있음 비율"] + [f"있음 {k}" for k in range(1, grades + 1)] + ["있음 평균"]
            + [f"없음 {k}" for k in range(1, grades + 1)] + ["없음 평균"], rows_hw)
    W("### 연령대별 평균")
    W()
    g_int = bots.groupby("age_group")[INT_COLUMNS].mean().reindex(labels)
    R.table(["주제"] + labels + ["가장 높은 연령대", "최대-최소 차"],
            [[t.label] + [f"{g_int.loc[a, c]:.2f}" for a in labels] + [g_int[c].idxmax(), f"{g_int[c].max() - g_int[c].min():.2f}"]
             for t, c in zip(cfg.interest_topics, INT_COLUMNS)])
    W("### 주제 사이 상관이 가장 큰 쌍 5개")
    W()
    lab = {c: t.label for t, c in zip(cfg.interest_topics, INT_COLUMNS)}
    R.table(["쌍", "상관"], [[f"{lab[a]} – {lab[b]}", f"{v:+.3f}"] for (a, b), v in top_pairs.items()])
    W(f"성향 축과 주제 관심도 사이에서 가장 큰 상관은 {cross.loc[cross_max[0], cross_max[1]]:+.3f} ({cross_max[0]}–{lab[cross_max[1]]})이다.")
    W()

    W("## 10. v0.9 추가 검증")
    W()
    W("v0.9에서 T2, T3, T5, T7을 재료가 여러 개인 복합 축으로 바꿨다. 재료를 나눠 쓰는 축끼리는 상관이 생기므로 그 크기를 싣는다.")
    W()
    W("### A. 축 사이 스피어만 상관(단계값 기준)")
    W()
    W(f"예상값은 5분위로 자르기 전의 식에서 계산한 값이라 실제는 조금 낮을 수 있다. 부호가 다르거나 차이가 {CORR_DIFF_FLAG}을 넘으면 실패가 아니라 \"{FLAG}\"로 표시한다.")
    W()
    R.table(["쌍", "이전 버전", "지금", "예상", "지금 - 예상", "판정"], corr_rows)
    W(f"지금 버전의 상관표({label} {n:,}건).")
    W()
    R.table([""] + TRAIT_COLUMNS, [[f"`{i}`"] + [f"{spearman.loc[i, j]:+.3f}" for j in TRAIT_COLUMNS] for i in TRAIT_COLUMNS])
    if prev_spearman is not None:
        W("이전 버전의 상관표(같은 사람들).")
        W()
        R.table([""] + TRAIT_COLUMNS, [[f"`{i}`"] + [f"{prev_spearman.loc[i, j]:+.3f}" for j in TRAIT_COLUMNS] for i in TRAIT_COLUMNS])
    W("### B. OCEAN t_score 사이 상관")
    W()
    W("합성 점수의 예상 상관은 OCEAN 점수가 서로 무관하다는 전제에서 계산한 것이다.")
    W()
    R.table([""] + OCEAN_COLUMNS, [[i] + [f"{ocean_corr.loc[i, j]:+.4f}" for j in OCEAN_COLUMNS] for i in OCEAN_COLUMNS])
    W("### C, D. T5와 T7의 연령대별 평균 단계")
    W()
    R.table(["축"] + labels + ["최대-최소 차"], [[f"`{c}`"] + [f"{trait_age_mean.loc[a, c]:.3f}" for a in labels] + [f"{trait_age_mean[c].max() - trait_age_mean[c].min():.3f}"] for c in FLAT_AGE_AXES])
    W("학력 점수별 T7 평균 단계(학력 점수: 무학·초등학교 1, 중학교 2, 고등학교 3, 전문대·4년제 4, 대학원 5).")
    W()
    R.table(["학력 점수", "건수", "T7 평균 단계"], edu_rows)
    if order_rows:
        W("### E. T2와 T3의 연령대별 평균 단계")
        W()
        R.table(["축"] + labels, order_rows)
    if change_rows:
        W("### F. 이전 버전 대비 변화")
        W()
        R.table(["축", "v0.9에서", "단계가 바뀐 사람", "2단계 이상 바뀐 사람", "이전 단계와의 순위상관"], change_rows)
        for c, ct in crosstabs.items():
            W(f"`{c}`: 행은 이전 버전의 단계, 열은 지금 단계(건수).")
            W()
            R.table(["이전 \\ 지금"] + [str(k) for k in ct.columns] + ["합"], [[str(i)] + [f"{int(x):,}" for x in r] + [f"{int(r.sum()):,}"] for i, r in ct.iterrows()])
    W("## 11. 이 보고서에 없는 것")
    W()
    W("- 수기 검증(명세서 6절): 100건을 사람이 직접 채점해 T1, T6와 순위상관을 구하는 일은 하지 않았다.")
    W("- 직업 매핑표 검수: 매핑표는 초안이다. 검수로 바뀌면 thresholds.json과 결과가 달라진다.")
    W()

    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    with open(args.report, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out_lines))
    print(f"보고서: {args.report}")
    print(f"그림: {f1}, {f2}")
    print(f"판정 항목 {n_pass + n_fail}개 중 통과 {n_pass}, 실패 {n_fail}")
    print(f"확인 필요 {n_flag}개")
    for c in R.checks:
        if c[3] in ("**실패**", f"**{FLAG}**"):
            print(f"  {c[3].strip('*')}:", c[0], "|", c[1], "|", c[2])
    return n_fail


def main():
    ap = argparse.ArgumentParser(description="검증 보고서를 만든다.")
    ap.add_argument("--input", required=True, help="원본 parquet 파일 또는 폴더")
    ap.add_argument("--bots", required=True, help="가공 결과 parquet")
    ap.add_argument("--indices", default=None, help="가공한 행 번호 목록 CSV. 생략하면 원본 전체를 가공한 결과로 본다")
    ap.add_argument("--population", action="store_true", help="전체 실행 결과로 보고 표본 오차 없이 판정한다")
    ap.add_argument("--fig-suffix", default="", help="그림 파일 이름 뒤에 붙일 글자")
    ap.add_argument("--report", required=True, help="보고서(md) 경로")
    ap.add_argument("--fig-dir", required=True, help="그림을 저장할 폴더")
    ap.add_argument("--full-check", type=int, default=0, help="전체 실행과 대조할 건수(0이면 하지 않는다)")
    ap.add_argument("--seed", type=int, default=0, help="대조할 행을 고르는 시드")
    ap.add_argument("--prev", default=None, help="비교할 이전 버전의 내부용 parquet(예: outputs/bots_all_v0.8.parquet)")
    run(ap.parse_args())


if __name__ == "__main__":
    main()
