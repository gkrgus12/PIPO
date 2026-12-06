"""테스트 공용 도구. 원본 데이터 없이 mappings/의 파일만으로 돈다."""
import json

import pandas as pd
import pytest

from config import load_config

O = '{"t_score": %d, "label": "보통", "description": "설명"}'


def make_rows(**overrides) -> pd.DataFrame:
    """원본과 같은 컬럼을 가진 표를 만든다. 넘긴 컬럼만 바꾸고 나머지는 기본값."""
    n = max((len(v) for v in overrides.values() if isinstance(v, (list, tuple))), default=1)
    base = {
        "uuid": [f"{i:032x}" for i in range(n)],
        "age": 35,
        "sex": "여자",
        "occupation": "경리 사무원",
        "region": "서울",
        "income_bracket": "250~350만원",
        "family_type": "혼자 거주",
        "marital_status": "미혼",
        "economic_activity_status": "취업자",
        "education_level": "고등학교",
        "bachelors_field": "해당없음",
        "housing_tenure": "자가",
        "skills_and_expertise_list": "['고객 응대', '재고 관리']",
        "hobbies_and_interests_list": "['동네 친구들과의 수다', '손주들과의 영상 통화']",
        "openness": O % 50,
        "conscientiousness": O % 50,
        "extraversion": O % 50,
        "agreeableness": O % 50,
        "neuroticism": O % 50,
    }
    base.update(overrides)
    return pd.DataFrame({k: (v if isinstance(v, (list, tuple)) else [v] * n) for k, v in base.items()})


def ocean(t: int) -> str:
    return O % t


@pytest.fixture(scope="session")
def cfg():
    return load_config()


@pytest.fixture(scope="session")
def th(cfg):
    return cfg.require_thresholds()
