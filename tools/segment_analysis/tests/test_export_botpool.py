import copy
import re

import pandas as pd
import pyarrow.parquet as pq
import pytest

from conftest import make_rows
from export_botpool import BotpoolFormatError, convert, export, load_columns, output_columns
from pipeline import process, to_table


@pytest.fixture(scope="module")
def spec():
    return load_columns()


@pytest.fixture()
def internal(cfg):
    """내부용 형식의 작은 표."""
    df = make_rows(
        age=[19, 29, 30, 59, 60, 99],
        economic_activity_status=["취업자", "실업자", "비경제활동인구", "취업자", "취업자", "비경제활동인구"],
        occupation=["경리 사무원", "전직 한식 조리사, 현재 구직중", "무직", "건물 경비원", "데이터 분석가", "무직"],
        income_bracket=["150~250만원", "해당없음", "해당없음", "85만원미만", "1000만원이상", "해당없음"],
        region=["서울", "경상남", "전북", "경기", "제주", "강원"],
    )
    return process(df, cfg)


TOPICS = ["game", "beauty", "shopping", "food", "travel", "health", "tech", "video", "music",
          "sports", "reading", "home", "culture", "outdoor"]


def test_required_columns_in_order(internal, spec):
    out = convert(internal, spec)
    expected = (
        ["persona_uuid", "age", "age_group", "sex", "province", "occupation", "occupation_group",
         "income_bracket", "family_type", "marital_status", "economic_status"]
        + [f"T{i}" for i in range(1, 8)]
        + [f"T{i}_status" for i in range(1, 8)]
        + [f"INT_{t}" for t in TOPICS]
        + ["INT_status"]
    )
    assert list(out.columns) == expected == output_columns(spec)


def test_row_count_and_values_carried_over(internal, spec):
    out = convert(internal, spec)
    assert len(out) == len(internal)
    assert out["persona_uuid"].tolist() == internal["uuid"].tolist()
    assert out["province"].tolist() == internal["region"].tolist()  # 값은 그대로
    assert out["T1"].tolist() == internal["t1_digital"].tolist()
    assert out["T7"].tolist() == internal["t7_privacy"].tolist()
    for c in ["age", "age_group", "occupation", "occupation_group", "income_bracket", "family_type", "marital_status", "economic_status"]:
        assert out[c].tolist() == internal[c].tolist()


def test_trait_values_are_integers_in_range(internal, spec):
    out = convert(internal, spec)
    for i in range(1, 8):
        assert str(out[f"T{i}"].dtype) == "Int8"
        assert out[f"T{i}"].between(1, 5).all()


def test_status_values(internal, spec):
    out = convert(internal, spec)
    for i in range(1, 8):
        assert set(out[f"T{i}_status"]) == {"scored"}
    assert set(out["INT_status"]) == {"scored"}
    for t in TOPICS:
        assert str(out[f"INT_{t}"].dtype) == "Int8"
        assert out[f"INT_{t}"].between(1, 5).all()


def test_interest_columns_match_internal_file(internal, spec, cfg):
    out = convert(internal, spec)
    assert [t["source"] for t in spec["interest"]["topics"]] == cfg.interest_columns
    for t in spec["interest"]["topics"]:
        assert out["INT_" + t["name"]].tolist() == internal[t["source"]].tolist()


def test_interest_status_unscored_when_no_topics(internal, spec):
    spec2 = copy.deepcopy(spec)
    spec2["interest"]["topics"] = []
    out = convert(internal, spec2)
    assert set(out["INT_status"]) == {"unscored"}
    assert not [c for c in out.columns if c.startswith("INT_") and c != "INT_status"]


def test_missing_trait_is_unscored(internal, spec):
    df = internal.copy()
    df["t3_change"] = pd.array([1, None, 3, 4, 5, 2], dtype="Int8")
    out = convert(df, spec)
    assert out["T3_status"].tolist() == ["scored", "unscored", "scored", "scored", "scored", "scored"]
    assert out["T3"].isna().tolist() == [False, True, False, False, False, False]


def test_uuid_format_is_checked(internal, spec):
    assert all(re.fullmatch(r"[0-9a-f]{32}", u) for u in convert(internal, spec)["persona_uuid"])
    for bad in ["17b71624-af6b-48d5-915c-ef9c397bbea9", "17B71624AF6B48D5915CEF9C397BBEA9", "abc", None]:
        df = internal.copy()
        df.loc[0, "uuid"] = bad
        with pytest.raises(BotpoolFormatError, match="uuid"):
            convert(df, spec)


def test_out_of_range_trait_is_error(internal, spec):
    df = internal.copy()
    df["t2_reading"] = pd.array([1, 2, 6, 4, 5, 3], dtype="Int8")
    with pytest.raises(BotpoolFormatError, match="t2_reading"):
        convert(df, spec)


def test_missing_source_column_is_error(internal, spec):
    with pytest.raises(BotpoolFormatError, match="region"):
        convert(internal.drop(columns=["region"]), spec)


def test_interest_columns_appear_when_topics_are_configured(internal, spec):
    spec2 = copy.deepcopy(spec)
    spec2["interest"]["topics"] = [{"name": "pets", "source": "int_pets"}]
    df = internal.copy()
    df["int_pets"] = pd.array([1, 2, 3, 4, 5, None], dtype="Int8")
    out = convert(df, spec2)
    assert out["INT_pets"].tolist()[:5] == [1, 2, 3, 4, 5]
    assert out["INT_status"].tolist() == ["scored"] * 5 + ["unscored"]  # 값이 비면 unscored
    assert list(out.columns)[-2:] == ["INT_pets", "INT_status"]


def test_export_file_has_same_row_count_as_internal_file(internal, spec, cfg, tmp_path):
    src, dst = tmp_path / "bots.parquet", tmp_path / "bibo_botpool_test.parquet"
    pq.write_table(to_table(internal, cfg), src)
    n = export(src, dst, spec)
    out = pq.read_table(dst)
    assert n == out.num_rows == pq.ParquetFile(src).metadata.num_rows
    assert out.column_names == output_columns(spec)
    types = {f.name: str(f.type) for f in out.schema}
    assert types["persona_uuid"] == "string" and types["age"] == "int64" and types["province"] == "string"
    assert all(types[f"T{i}"] == "int8" and types[f"T{i}_status"] == "string" for i in range(1, 8))
    assert types["INT_status"] == "string" and all(types[f"INT_{t}"] == "int8" for t in TOPICS)


def test_export_rejects_duplicate_uuid(internal, spec, cfg, tmp_path):
    df = pd.concat([internal, internal.iloc[[0]]], ignore_index=True)
    src = tmp_path / "bots.parquet"
    pq.write_table(to_table(df, cfg), src)
    with pytest.raises(BotpoolFormatError, match="중복"):
        export(src, tmp_path / "out.parquet", spec)
