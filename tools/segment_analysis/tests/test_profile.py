import pandas as pd
import pytest

import profile_cols
from conftest import make_rows
from profile_cols import UnknownOccupationError


@pytest.mark.parametrize("age, expected", [
    (19, "19~29세"), (29, "19~29세"),
    (30, "30대"), (39, "30대"),
    (40, "40대"), (49, "40대"),
    (50, "50대"), (59, "50대"),
    (60, "60대"), (69, "60대"),
    (70, "70대 이상"), (99, "70대 이상"),
])
def test_age_group_boundaries(cfg, age, expected):
    assert profile_cols.age_group(make_rows(age=age), cfg).iloc[0] == expected


def test_age_below_range_is_error(cfg):
    with pytest.raises(ValueError):
        profile_cols.age_group(make_rows(age=18), cfg)


def test_former_occupation_extracted_for_unemployed(cfg):
    df = make_rows(
        economic_activity_status=["실업자", "취업자", "비경제활동인구"],
        occupation=["전직 하역 및 적재 관련 단순 종사원, 현재 구직중", "경리 사무원", "무직"],
    )
    former = profile_cols.former_occupation(df, cfg)
    assert former.iloc[0] == "하역 및 적재 관련 단순 종사원"  # 이름에 '및'과 공백이 있어도 통째로
    assert former.iloc[1] is None and former.iloc[2] is None


def test_unemployed_with_wrong_format_is_error(cfg):
    df = make_rows(economic_activity_status="실업자", occupation="경리 사무원")
    with pytest.raises(UnknownOccupationError):
        profile_cols.former_occupation(df, cfg)


def test_occupation_group_by_status(cfg):
    df = make_rows(
        economic_activity_status=["취업자", "취업자", "실업자", "비경제활동인구"],
        occupation=["범용 소프트웨어 프로그래머", "건물 청소원", "전직 경리 사무원, 현재 구직중", "무직"],
    )
    assert profile_cols.occupation_group(df, cfg).tolist() == ["IT·개발", "생산·기능·노무직", "구직중", "무직"]


def test_occupation_group_has_seven_values_only(cfg):
    allowed = set(cfg.rules["occupation_groups_employed"]) | set(cfg.rules["occupation_group_non_employed"].values())
    assert len(allowed) == 7
    assert set(cfg.occupation_group.values()) <= allowed


def test_unknown_occupation_stops(cfg):
    with pytest.raises(UnknownOccupationError, match="없는 직업"):
        profile_cols.occupation_group(make_rows(occupation="우주 엘리베이터 정비원"), cfg)


def test_unknown_former_occupation_stops(cfg):
    df = make_rows(economic_activity_status="실업자", occupation="전직 우주 엘리베이터 정비원, 현재 구직중")
    with pytest.raises(UnknownOccupationError):
        profile_cols.occupation_group(df, cfg)


def test_source_columns_pass_through_with_strip(cfg):
    df = make_rows(region=" 경상남 ", sex="남자", income_bracket="해당없음", economic_activity_status="취업자")
    assert profile_cols.region(df, cfg).iloc[0] == "경상남"
    assert profile_cols.sex(df, cfg).iloc[0] == "남자"
    assert profile_cols.income_bracket(df, cfg).iloc[0] == "해당없음"
    assert profile_cols.economic_status(df, cfg).iloc[0] == "취업자"
