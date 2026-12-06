import hashlib

import numpy as np
import pandas as pd
import pytest
from scipy.stats import norm

import traits
from config import PROFILE_COLUMNS, TRAIT_COLUMNS, compile_keyword_pattern
from conftest import make_rows, ocean
from fit_thresholds import best_cuts, normal_score_table
from pipeline import output_schema, process, to_table


# ---------------------------------------------------------------- 공통

def test_quintile_value_on_cut_goes_to_lower_grade():
    cuts = [41, 47, 52, 58]
    got = traits.quintile(np.array([20, 41, 42, 47, 48, 52, 53, 58, 59, 80]), cuts)
    assert got.tolist() == [1, 1, 2, 2, 3, 3, 4, 4, 5, 5]


def test_quintile_keeps_missing():
    assert np.isnan(traits.quintile(np.array([np.nan, 50.0]), [41, 47, 52, 58])[0])


def test_best_cuts_on_ties_picks_most_even_split():
    # 값 6종류, 비율 10/10/20/20/20/20 -> 앞의 둘을 묶는 것이 가장 고르다
    values = np.repeat([1, 2, 3, 4, 5, 6], [10, 10, 20, 20, 20, 20])
    assert best_cuts(values, 5) == [2.0, 3.0, 4.0, 5.0]


def test_best_cuts_on_continuous_values_gives_equal_shares():
    rng = np.random.default_rng(0)
    v = rng.normal(size=20_000)
    q = traits.quintile(v, best_cuts(v, 5))
    assert np.bincount(q.astype(int))[1:].tolist() == [4000] * 5


def test_normal_score_table_uses_average_rank_and_centers_mean():
    # 0이 6명, 1이 4명: 0의 평균 순위 3.5 -> 백분위 0.30, 1의 평균 순위 8.5 -> 0.80
    sums = np.array([0] * 6 + [1] * 4)
    table = normal_score_table(sums)
    z0, z1 = norm.ppf(0.30), norm.ppf(0.80)
    mean = (6 * z0 + 4 * z1) / 10
    assert mean != pytest.approx(0)  # 동점 때문에 그대로 두면 평균이 0이 아니다
    assert table["0"] == pytest.approx(z0 - mean)
    assert table["1"] == pytest.approx(z1 - mean)
    # 평균은 0으로 맞추고, 값 사이의 간격(표준편차)은 그대로 둔다
    assert np.mean([table[str(s)] for s in sums]) == pytest.approx(0, abs=1e-12)
    assert table["1"] - table["0"] == pytest.approx(z1 - z0)


def test_t1_normal_score_mean_is_zero_in_every_age_group(th):
    # 저장된 표의 값이 0을 사이에 두고 양쪽에 있어야 한다(가중 평균은 전체 검증에서 확인)
    for g, table in th["t1_normal_score"].items():
        assert min(table.values()) < 0 < max(table.values()), g


# ---------------------------------------------------------------- 개인 난수

def test_personal_noise_same_uuid_same_value():
    u = ["0123456789abcdef0123456789abcdef"]
    a = traits.personal_noise(u, "t1_digital")
    b = traits.personal_noise(u * 3, "t1_digital")
    assert a[0] == b[0] == b[1] == b[2]


def test_personal_noise_matches_spec_formula():
    u = "0123456789abcdef0123456789abcdef"
    h = hashlib.sha256(f"{u}|t2_reading".encode("utf-8")).digest()
    expected = norm.ppf((int.from_bytes(h[:8], "big") + 0.5) / 2 ** 64)
    assert traits.personal_noise([u], "t2_reading")[0] == expected


def test_personal_noise_differs_by_axis_and_uuid():
    u = ["0123456789abcdef0123456789abcdef", "fedcba9876543210fedcba9876543210"]
    t1 = traits.personal_noise(u, "t1_digital")
    t2 = traits.personal_noise(u, "t2_reading")
    assert t1[0] != t2[0] and t1[0] != t1[1]


def test_personal_noise_is_standard_normal():
    u = [f"{i:032x}" for i in range(20_000)]
    a, b = traits.personal_noise(u, "t1_digital"), traits.personal_noise(u, "t2_reading")
    assert abs(a.mean()) < 0.03 and abs(a.std() - 1) < 0.03
    assert abs(np.corrcoef(a, b)[0, 1]) < 0.03


# ---------------------------------------------------------------- T1

def test_keyword_matching_is_per_item(cfg):
    s = pd.Series([
        "['엑셀 기반 정산 관리', 'SQL 쿼리 튜닝', '지역 사회 인적 네트워크 관리', '메뉴 개발']",  # 2개 항목(둘째는 키워드 2개지만 한 번)
        "['단골 고객 응대', '레이더 및 AIS 선박 모니터링']",  # 0개
        "['엑셀', '파이썬', '유튜브 영상 검색', '스마트폰 앱 활용']",  # 4개
    ])
    assert traits.count_skill_items(s, cfg).tolist() == [2, 0, 4]
    assert traits.skill_bonus(s, cfg).tolist() == [1, 0, 2]


def test_latin_keywords_need_letter_boundaries():
    pat = compile_keyword_pattern(["IT", "UI", "앱"])
    assert pat.search("최신 IT 기기 활용")
    assert pat.search("it 인프라")            # 대소문자 무시
    assert not pat.search("Digital Kit 조립")  # 영문자에 붙어 있으면 아니다
    assert not pat.search("GUIDE 작성")
    assert pat.search("배달앱 활용")           # 한글 키워드는 부분 문자열


def test_skill_list_with_quote_inside_item(cfg):
    s = pd.Series(["""['엑셀 활용', "고객의 '불만' 응대"]"""])
    assert traits.count_skill_items(s, cfg).tolist() == [1]


def test_job_bonus_from_mapping_table(cfg):
    df = make_rows(
        economic_activity_status=["취업자"] * 6 + ["실업자", "비경제활동인구"],
        occupation=[
            "범용 소프트웨어 프로그래머",  # IT·개발 2
            "경리 사무원",                # 사무·관리직 1
            "건물 청소원",                # 생산·기능·노무직 0
            "그 외 일반 영업원",          # 서비스·판매직이지만 1
            "보육교사",                  # 전문직이지만 0
            "통신장비 기사",              # 생산·기능·노무직이지만 1
            "전직 범용 소프트웨어 프로그래머, 현재 구직중",  # 전직 직업의 값 2
            "무직",                      # 0
        ],
    )
    assert traits.job_bonus(df, cfg).tolist() == [2, 1, 0, 1, 0, 1, 2, 0]


def test_major_bonus_only_for_ict(cfg):
    df = make_rows(bachelors_field=["정보통신기술", "공학·제조·건설", "해당없음"])
    assert traits.major_bonus(df, cfg).tolist() == [1, 0, 0]


def test_bonus_sum(cfg):
    df = make_rows(
        occupation="범용 소프트웨어 프로그래머",
        bachelors_field="정보통신기술",
        skills_and_expertise_list="['파이썬', 'SQL', '리눅스 서버 운영', '코드 리뷰']",
    )
    assert traits.t1_bonus_sum(df, cfg).tolist() == [5]


def test_t1_signal_depends_on_age_group_table(cfg, th):
    df = make_rows(age=[29, 30, 59, 60], occupation="건물 청소원")  # 가점 합 0
    sig = traits.t1_signal(df, cfg)
    expected = [th["t1_normal_score"][g]["0"] for g in ["19~29세", "30대", "50대", "60대"]]
    assert sig.tolist() == expected
    assert sig[0] != sig[1] and sig[2] != sig[3]  # 29/30, 59/60에서 표가 바뀐다


def test_t1_raw_formula(cfg, th):
    df = make_rows(age=60, occupation="경리 사무원")  # 가점 합 1, 60대
    rho = cfg.rho("t1_digital")
    noise = traits.personal_noise(df["uuid"].tolist(), "t1_digital")[0]
    expected = cfg.shift("t1_digital")["60대"] + rho * th["t1_normal_score"]["60대"]["1"] + np.sqrt(1 - rho ** 2) * noise
    assert traits.t1_raw(df, cfg)[0] == pytest.approx(expected, abs=1e-12)


# ---------------------------------------------------------------- T2

def test_education_score_table(cfg):
    levels = ["무학", "초등학교", "중학교", "고등학교", "2~3년제 전문대학", "4년제 대학교", "대학원"]
    assert traits.education_score(make_rows(education_level=levels), cfg).tolist() == [1, 1, 2, 3, 4, 4, 5]


def test_unknown_education_level_is_error(cfg):
    with pytest.raises(ValueError):
        traits.education_score(make_rows(education_level="박사후과정"), cfg)


def test_t2_signal_standardized_within_age_group(cfg, th):
    df = make_rows(age=[59, 60], education_level="고등학교")
    sig = traits.t2_signal(df, cfg)
    for i, g in enumerate(["50대", "60대"]):
        assert sig[i] == pytest.approx((3 - th["t2_stats"][g]["mean"]) / th["t2_stats"][g]["std"])
    assert sig[1] > sig[0]  # 같은 고졸이라도 60대 안에서는 상대적으로 높다


def test_t2_weights_square_sum_is_one(cfg):
    r = cfg.rules["t2"]
    w = [cfg.rho("t2_reading"), r["noise_weight"], *r["ocean_weights"].values()]
    assert sorted(w) == [0.2, 0.4, 0.4, 0.8]
    assert sum(x * x for x in w) == pytest.approx(1.0)


def test_t2_raw_hand_calculation(cfg, th):
    # 30대 대학원 졸업, O 65, C 40
    df = make_rows(age=35, education_level="대학원", openness=ocean(65), conscientiousness=ocean(40))
    st = th["t2_stats"]["30대"]
    edu = (5 - st["mean"]) / st["std"]
    noise = traits.personal_noise(df["uuid"].tolist(), "t2_reading")[0]   # 난수 키는 v0.8과 같다
    expected = 0.25 + 0.4 * edu + 0.4 * 1.5 + 0.2 * (-1.0) + 0.8 * noise
    assert cfg.shift("t2_reading")["30대"] == 0.25
    assert traits.t2_raw(df, cfg)[0] == pytest.approx(expected, abs=1e-12)
    assert traits.t2_reading(df, cfg).tolist() == traits.quintile(np.array([expected]), th["cuts"]["t2_reading"]).astype(int).tolist()


def test_t2_openness_and_conscientiousness_raise_score(cfg):
    df = make_rows(openness=[ocean(50), ocean(60), ocean(50)], conscientiousness=[ocean(50), ocean(50), ocean(60)],
                   uuid=["0" * 32] * 3)
    raw = traits.t2_raw(df, cfg)
    assert raw[1] - raw[0] == pytest.approx(0.4) and raw[2] - raw[0] == pytest.approx(0.2)


# ---------------------------------------------------------------- T3, T5, T7, T4

def test_t3_raw_hand_calculation(cfg, th):
    # 60대, O 62, E 45: 합성 = 1.2 + 0.6 × (-0.5) = 0.9
    df = make_rows(age=63, openness=ocean(62), extraversion=ocean(45))
    st = th["standardize"]["t3_combo"]
    expected = round((0.9 - st["mean"]) / st["std"] + (-0.35), 6)
    assert cfg.rules["t3"]["ocean_weights"] == {"openness": 1.0, "extraversion": 0.6}
    assert traits.t3_combo(df, cfg)[0] == 0.9
    assert traits.t3_raw(df, cfg)[0] == expected
    assert traits.t3_change(df, cfg).tolist() == traits.quintile(np.array([expected]), th["cuts"]["t3_change"]).astype(int).tolist()


def test_t3_shift_moves_raw_at_age_boundary(cfg):
    df = make_rows(age=[59, 60], openness=ocean(50), extraversion=ocean(50))
    raw = traits.t3_raw(df, cfg)
    assert raw[0] - raw[1] == pytest.approx(cfg.shift("t3_change")["50대"] - cfg.shift("t3_change")["60대"])


def test_t3_value_on_cut_goes_to_lower_grade(cfg, th):
    cut = th["cuts"]["t3_change"][0]
    assert traits.quintile(np.array([cut, np.nextafter(cut, 9)]), th["cuts"]["t3_change"]).tolist() == [1, 2]


def test_t5_raw_hand_calculation(cfg, th):
    # C 35, N 60, E 55: 합성 = 1.5 + 1.0 + 0.5 = 3.0
    df = make_rows(age=[25, 75], conscientiousness=ocean(35), neuroticism=ocean(60), extraversion=ocean(55))
    st = th["standardize"]["t5_combo"]
    expected = round((3.0 - st["mean"]) / st["std"], 6)
    assert cfg.rules["t5"]["ocean_weights"] == {"conscientiousness": -1.0, "neuroticism": 1.0, "extraversion": 1.0}
    assert traits.t5_combo(df, cfg).tolist() == [3.0, 3.0]
    assert traits.t5_raw(df, cfg).tolist() == [expected, expected]      # 연령대 이동값이 없다
    assert traits.t5_impulse(df, cfg).tolist() == [5, 5]


def test_t5_direction_of_each_material(cfg):
    base = dict(conscientiousness=ocean(50), neuroticism=ocean(50), extraversion=ocean(50))
    rows = [base, {**base, "conscientiousness": ocean(70)}, {**base, "neuroticism": ocean(70)}, {**base, "extraversion": ocean(70)}]
    df = make_rows(**{k: [r[k] for r in rows] for k in base})
    raw = traits.t5_raw(df, cfg)
    assert raw[1] < raw[0] < raw[2] and raw[2] == raw[3]   # C는 낮추고, N과 E는 같은 크기로 올린다


def test_t5_same_combo_same_raw_regardless_of_float_order(cfg):
    # 0.1 + 0.2 - 0.3 같은 조합도 정확히 같은 원점수가 되어야 한다
    df = make_rows(conscientiousness=[ocean(53), ocean(50)], neuroticism=[ocean(51), ocean(50)], extraversion=[ocean(52), ocean(50)])
    assert traits.t5_combo(df, cfg).tolist() == [0.0, 0.0]


def test_t7_raw_hand_calculation(cfg, th):
    # 50대 4년제 대졸, C 60, A 45: 성격 합성 = 2 × 1.0 + (-0.5) = 1.5
    df = make_rows(age=55, education_level="4년제 대학교", conscientiousness=ocean(60), agreeableness=ocean(45))
    s = th["standardize"]
    edu = (4 - th["t2_stats"]["50대"]["mean"]) / th["t2_stats"]["50대"]["std"]
    pers = (1.5 - s["t7_personality"]["mean"]) / s["t7_personality"]["std"]
    signal = (edu + pers - s["t7_signal"]["mean"]) / s["t7_signal"]["std"]
    noise = traits.personal_noise(df["uuid"].tolist(), "t7_privacy")[0]
    expected = 0.0 + 0.2 * signal + np.sqrt(1 - 0.2 ** 2) * noise
    assert cfg.rho("t7_privacy") == 0.2
    assert cfg.rules["t7"]["personality_weights"] == {"conscientiousness": 2.0, "agreeableness": 1.0}
    assert set(cfg.shift("t7_privacy").values()) == {0.0}
    assert traits.t7_signal(df, cfg)[0] == pytest.approx(signal, abs=1e-12)
    assert traits.t7_raw(df, cfg)[0] == pytest.approx(expected, abs=1e-12)
    assert traits.t7_privacy(df, cfg).tolist() == traits.quintile(np.array([expected]), th["cuts"]["t7_privacy"]).astype(int).tolist()


def test_t7_does_not_use_neuroticism(cfg):
    df = make_rows(neuroticism=[ocean(20), ocean(80)], uuid=["0" * 32] * 2)
    raw = traits.t7_raw(df, cfg)
    assert raw[0] == raw[1]


def test_t7_noise_key_differs_from_other_axes():
    u = [f"{i:032x}" for i in range(5000)]
    n7 = traits.personal_noise(u, "t7_privacy")
    for other in ["t1_digital", "t2_reading"]:
        assert abs(np.corrcoef(n7, traits.personal_noise(u, other))[0, 1]) < 0.06


def test_t4_is_reversed(cfg):
    df = make_rows(conscientiousness=[ocean(t) for t in [20, 41, 42, 47, 48, 52, 53, 58, 59, 80]])
    assert traits.t4_burden(df, cfg).tolist() == [5, 5, 4, 4, 3, 3, 2, 2, 1, 1]


def test_standardize_stats_are_stored_for_every_composite(th):
    assert set(th["standardize"]) == {"t3_combo", "t5_combo", "t7_personality", "t7_signal"}
    for v in th["standardize"].values():
        assert abs(v["mean"]) < 0.01 and v["std"] > 1


# ---------------------------------------------------------------- T6

def test_t6_employed_by_income(cfg):
    brackets = cfg.rules["t6"]["income_order_low_to_high"]
    got = traits.t6_benefit(make_rows(income_bracket=brackets), cfg).tolist()
    assert got == [5, 5, 4, 3, 2, 2, 1, 1, 1, 1]


def test_t6_non_employed_by_housing_tenure(cfg):
    df = make_rows(
        economic_activity_status=["비경제활동인구", "비경제활동인구", "비경제활동인구", "실업자", "실업자", "실업자"],
        occupation=["무직"] * 3 + ["전직 경리 사무원, 현재 구직중"] * 3,
        income_bracket="해당없음",
        housing_tenure=["자가", "무상", "전·월세"] * 2,
    )
    assert traits.t6_benefit(df, cfg).tolist() == [2, 3, 4, 2, 3, 4]


def test_t6_employed_ignores_housing_tenure(cfg):
    df = make_rows(income_bracket="250~350만원", housing_tenure=["자가", "전·월세"])
    assert traits.t6_benefit(df, cfg).tolist() == [3, 3]


def test_t6_employed_without_income_is_error(cfg):
    with pytest.raises(ValueError):
        traits.t6_benefit(make_rows(income_bracket="해당없음"), cfg)


# ---------------------------------------------------------------- 빈값, 전체 흐름

def test_missing_source_value_gives_missing_grade(cfg):
    df = make_rows(openness=[ocean(50), None], education_level=["고등학교", None], agreeableness=[ocean(50), None])
    assert traits.t3_change(df, cfg).isna().tolist() == [False, True]
    assert traits.t2_reading(df, cfg).isna().tolist() == [False, True]
    assert traits.t7_privacy(df, cfg).isna().tolist() == [False, True]
    assert not traits.t5_impulse(df, cfg).isna().any()
    assert not traits.t4_burden(df, cfg).isna().any()


def test_process_gives_spec_columns_in_order(cfg):
    df = make_rows(
        age=[19, 29, 30, 59, 60, 99],
        economic_activity_status=["취업자", "실업자", "비경제활동인구", "취업자", "취업자", "비경제활동인구"],
        occupation=["경리 사무원", "전직 한식 조리사, 현재 구직중", "무직", "건물 경비원", "데이터 분석가", "무직"],
        income_bracket=["150~250만원", "해당없음", "해당없음", "85만원미만", "1000만원이상", "해당없음"],
    )
    out = process(df, cfg)
    assert list(out.columns) == cfg.output_columns == PROFILE_COLUMNS + TRAIT_COLUMNS + cfg.interest_columns
    assert len(PROFILE_COLUMNS) == 11 and len(TRAIT_COLUMNS) == 7 and len(cfg.interest_columns) == 14
    assert out["economic_status"].tolist() == df["economic_activity_status"].tolist()
    assert out["occupation_group"].tolist() == ["사무·관리직", "구직중", "무직", "생산·기능·노무직", "IT·개발", "무직"]
    for c in TRAIT_COLUMNS + cfg.interest_columns:
        assert out[c].between(1, 5).all()
    table = to_table(out, cfg)
    assert table.schema.equals(output_schema(cfg))


def test_result_does_not_depend_on_which_rows_are_processed_together(cfg):
    df = make_rows(
        age=[22, 35, 47, 58, 63, 81],
        education_level=["4년제 대학교", "고등학교", "대학원", "중학교", "초등학교", "무학"],
        openness=[ocean(t) for t in [30, 45, 50, 55, 60, 70]],
    )
    together = process(df, cfg)
    one_by_one = pd.concat([process(df.iloc[[i]].reset_index(drop=True), cfg) for i in range(len(df))], ignore_index=True)
    pd.testing.assert_frame_equal(together, one_by_one)



def _varied_rows(n=40):
    rng = np.random.default_rng(3)
    t = lambda: [ocean(int(x)) for x in rng.integers(20, 81, n)]
    return make_rows(
        age=rng.integers(19, 95, n).tolist(),
        education_level=rng.choice(["무학", "중학교", "고등학교", "4년제 대학교", "대학원"], n).tolist(),
        income_bracket=rng.choice(["85만원미만", "150~250만원", "250~350만원", "450~550만원", "1000만원이상"], n).tolist(),
        openness=t(), conscientiousness=t(), extraversion=t(), agreeableness=t(), neuroticism=t(),
    )


def test_same_uuid_same_result_when_run_twice(cfg):
    df = _varied_rows()
    pd.testing.assert_frame_equal(process(df, cfg), process(df.copy(), cfg))


def test_range_run_equals_full_run(cfg):
    # 구간으로 나눠 가공한 결과를 이어 붙이면 한 번에 가공한 결과와 같다
    df = _varied_rows()
    full = process(df, cfg)
    parts = [process(df.iloc[a:b].reset_index(drop=True), cfg) for a, b in [(0, 7), (7, 8), (8, 31), (31, 40)]]
    pd.testing.assert_frame_equal(full, pd.concat(parts, ignore_index=True))
    assert full[TRAIT_COLUMNS].nunique().min() >= 3   # 값이 한쪽에 몰린 표가 아니다


def test_sex_is_not_an_input_of_any_axis(cfg):
    df = _varied_rows()
    a = process(df.assign(sex="여자"), cfg)
    b = process(df.assign(sex="남자"), cfg)
    pd.testing.assert_frame_equal(a[TRAIT_COLUMNS + cfg.interest_columns], b[TRAIT_COLUMNS + cfg.interest_columns])
    # 성별 열이 없어도 성향 축 계산은 그대로 돈다
    no_sex = df.drop(columns=["sex"])
    for c in TRAIT_COLUMNS:
        assert traits.TRAIT_FUNCTIONS[c](no_sex, cfg).tolist() == a[c].tolist()


def test_t1_t4_t6_rules_unchanged_from_v08(cfg, th):
    import json
    from config import MAPPINGS
    old = json.loads((MAPPINGS / "thresholds_v0.8.json").read_text(encoding="utf-8"))
    for k in ["t1_digital", "t4_burden"]:
        assert th["cuts"][k] == old["cuts"][k]
    assert th["t1_normal_score"] == old["t1_normal_score"]
    assert th["t6_income_grade"] == old["t6_income_grade"]
    assert th["t2_stats"] == old["t2_stats"]
