import numpy as np
import pandas as pd
import pytest

import interest
import traits
from conftest import make_rows

KEYS = ["game", "beauty", "shopping", "food", "travel", "health", "tech", "video", "music",
        "sports", "reading", "home", "culture", "outdoor"]


def topic(cfg, key):
    return next(t for t in cfg.interest_topics if t.key == key)


def test_fourteen_topics_and_column_names(cfg):
    assert [t.key for t in cfg.interest_topics] == KEYS
    assert cfg.interest_columns == ["int_" + k for k in KEYS]
    assert "finance" not in KEYS  # 금융은 취미 목록으로 만들 수 없어 넣지 않는다


@pytest.mark.parametrize("key, item, expected", [
    ("reading", "북한산 둘레길 산책", False),          # "산책"의 "책"에 걸리지 않는다
    ("reading", "추리 소설책 읽기", True),
    ("reading", "인문학 팟캐스트 청취", False),         # 듣는 것은 독서가 아니다
    ("outdoor", "북한산 둘레길 산책", True),
    ("sports", "무등산 둘레길 산책", False),            # "무등산"의 "등산"에 걸리지 않는다
    ("sports", "주말 등산", True),
    ("sports", "LCK e스포츠 경기 시청", False),         # e스포츠는 게임이다
    ("game", "LCK e스포츠 경기 시청", True),
    ("sports", "한정판 운동화 수집", False),
    ("music", "코인 노래방 방문", True),
    ("music", "스팀 인디 게임 플레이", False),
    ("game", "스팀 인디 게임 플레이", True),
    ("beauty", "홈케어 피부 관리", True),
    ("beauty", "반려견 그루밍 및 산책", False),
    ("beauty", "동네 미용실 수다", False),              # 미용실은 사교 항목이 많아 키워드에서 뺐다
    ("tech", "유튜브 재테크 채널 시청", False),
    ("tech", "유튜브 IT 기기 리뷰 시청", True),
    ("tech", "Digital Kit 조립", False),               # 영문 키워드는 앞뒤가 영문자가 아닐 때만
    ("food", "지역 맘카페 정보 공유", False),
    ("food", "동네 빵집 투어", True),
    ("travel", "온천천 산책", False),
    ("travel", "가족과 함께하는 온천 여행", True),
    ("shopping", "소액 로또 구매", False),
    ("home", "서울식물원 산책", False),
    ("home", "베란다 텃밭 가꾸기", True),
    ("outdoor", "닌텐도 스위치 동물의 숲", False),
])
def test_topic_matching(cfg, key, item, expected):
    assert topic(cfg, key).matches(item) is expected


def test_count_items_per_topic_with_cap(cfg):
    s = pd.Series([
        "['모바일 퍼즐 게임', '닌텐도 스위치 게임', '리그 오브 레전드', '유튜브 영상 시청']",  # 게임 3개 → 상한 2
        "['동네 친구들과의 수다', '손주들과의 영상 통화']",                                  # 아무 주제도 아님
        "['유튜브 건강 정보 시청', '동네 사우나 이용']",                                    # 한 항목이 두 주제에
    ])
    counts = interest.count_items(s, cfg)
    assert counts.shape == (3, 14)
    col = {k: i for i, k in enumerate(KEYS)}
    assert counts[0, col["game"]] == cfg.rules["interest"]["max_count"] == 2
    assert counts[0, col["video"]] == 1
    assert counts[1].sum() == 0
    assert counts[2, col["health"]] == 2 and counts[2, col["video"]] == 1


def test_center_by_item_count(cfg):
    assert interest.center(np.array([0.0, 1.0, 2.0, np.nan]), cfg).tolist()[:3] == [3.0, 4.5, 5.0]
    assert np.isnan(interest.center(np.array([np.nan]), cfg)[0])
    assert "interest" not in cfg.age_shift["rho"]            # rho.interest는 없앴다
    assert "interest" not in cfg.require_thresholds()        # 전체 통계가 필요 없다


def test_raw_score_formula(cfg):
    df = make_rows(hobbies_and_interests_list="['모바일 퍼즐 게임', '동네 산책로 걷기']")
    raw = interest.raw_scores(df, cfg)
    scale = cfg.rules["interest"]["noise_scale"]
    assert scale == 0.7
    u = df["uuid"].tolist()
    assert raw["int_game"][0] == pytest.approx(4.5 + scale * traits.personal_noise(u, "int_game")[0], abs=1e-12)
    assert raw["int_beauty"][0] == pytest.approx(3.0 + scale * traits.personal_noise(u, "int_beauty")[0], abs=1e-12)


def test_grade_is_rounded_raw_score_clipped_to_1_5(cfg):
    cuts = cfg.rules["interest"]["cuts"]
    assert cuts == [1.5, 2.5, 3.5, 4.5]
    raw = np.array([-1.0, 1.49, 1.51, 2.49, 2.51, 3.49, 3.51, 4.49, 4.51, 7.0])
    assert traits.quintile(raw, cuts).tolist() == [1, 1, 2, 2, 3, 3, 4, 4, 5, 5]


def test_grade_distribution_matches_fixed_standard(cfg):
    n = 20000
    df = make_rows(
        uuid=[f"{i:032x}" for i in range(n)],
        hobbies_and_interests_list=["['모바일 퍼즐 게임']", "['동네 친구들과의 수다']"] * (n // 2),
    )
    g = interest.grades(df, cfg)["int_game"]
    has, no = g[0::2], g[1::2]
    # 취미에 없으면 3이 가장 많고 5는 드물다. 취미에 있으면 절반이 5다.
    assert abs((no == 3).mean() - 0.525) < 0.02 and (no == 5).mean() < 0.03
    assert abs((has == 5).mean() - 0.50) < 0.02 and (has <= 2).mean() < 0.01
    assert abs(no.mean() - 3.0) < 0.03


def test_noise_differs_between_topics_and_from_t1_t2():
    u = [f"{i:032x}" for i in range(5000)]
    cols = ["int_game", "int_beauty", "int_outdoor", "t1_digital", "t2_reading"]
    noise = np.array([traits.personal_noise(u, c) for c in cols])
    corr = np.corrcoef(noise)
    assert np.abs(corr[~np.eye(len(cols), dtype=bool)]).max() < 0.06
    assert (noise[0] != noise[1]).all() and (noise[0] != noise[3]).all()


def test_same_person_same_grade_regardless_of_other_rows(cfg):
    df = make_rows(
        uuid=[f"{i:032x}" for i in range(6)],
        hobbies_and_interests_list=["['모바일 퍼즐 게임']", "['동네 사우나 이용']", "['베란다 텃밭 가꾸기']"] * 2,
    )
    together = pd.DataFrame(interest.grades(df, cfg))
    one = pd.concat([pd.DataFrame(interest.grades(df.iloc[[i]].reset_index(drop=True), cfg)) for i in range(6)], ignore_index=True)
    pd.testing.assert_frame_equal(together, one)


def test_missing_hobby_list_gives_missing_grades(cfg):
    df = make_rows(hobbies_and_interests_list=["['모바일 퍼즐 게임']", None])
    g = interest.grades(df, cfg)
    assert all(g[c].isna().tolist() == [False, True] for c in cfg.interest_columns)


def test_sex_is_not_an_input(cfg):
    a = make_rows(sex="여자", hobbies_and_interests_list="['홈케어 피부 관리']")
    b = make_rows(sex="남자", hobbies_and_interests_list="['홈케어 피부 관리']")
    pd.testing.assert_frame_equal(pd.DataFrame(interest.grades(a, cfg)), pd.DataFrame(interest.grades(b, cfg)))
