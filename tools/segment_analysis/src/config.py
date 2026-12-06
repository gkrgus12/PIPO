"""mappings/ 폴더의 파일을 읽어 규칙값을 한곳에 모은다.

규칙에 쓰는 숫자와 표는 전부 여기서 읽은 값을 쓴다. 코드에 직접 적지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
MAPPINGS = ROOT / "mappings"

# 명세서 2절의 출력 컬럼. 순서와 이름 그대로.
PROFILE_COLUMNS = [
    "uuid", "age", "age_group", "sex", "occupation", "occupation_group", "region",
    "income_bracket", "family_type", "marital_status", "economic_status",
]
TRAIT_COLUMNS = [
    "t1_digital", "t2_reading", "t3_change", "t4_burden", "t5_impulse", "t6_benefit", "t7_privacy",
]
# 주제 관심도 열(int_<주제>)은 mappings/interest_keywords.json의 주제 목록에서 정해진다.
# 전체 출력 열은 Config.output_columns로 얻는다.

# 원본에서 읽는 컬럼.
SOURCE_COLUMNS = [
    "uuid", "age", "sex", "occupation", "region", "income_bracket", "family_type",
    "marital_status", "economic_activity_status", "education_level", "bachelors_field",
    "housing_tenure", "skills_and_expertise_list", "hobbies_and_interests_list",
    "openness", "conscientiousness", "extraversion", "agreeableness", "neuroticism",
]


def _read_json(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def file_sha256(path: Path) -> str:
    """줄바꿈 방식(LF/CRLF)이 달라도 같은 값이 나오게 한 해시."""
    data = Path(path).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def load_keywords(path: Path) -> list[str]:
    """IT 키워드 목록. 빈 줄과 #으로 시작하는 줄은 건너뛴다."""
    out = []
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                out.append(line)
    if len(set(k.lower() for k in out)) != len(out):
        raise ValueError(f"{path}: 중복된 키워드가 있다")
    return out


def compile_keyword_pattern(keywords: list[str]) -> re.Pattern:
    """키워드 중 하나라도 들어 있으면 맞는 정규식.

    부분 문자열, 대소문자 무시. 영문자(와 공백)로만 된 키워드는 앞뒤 글자가
    영문자가 아닐 때만 맞는다(명세서 4.2절).
    """
    parts = []
    for k in keywords:
        e = re.escape(k)
        if re.fullmatch(r"[A-Za-z ]+", k):
            e = r"(?<![A-Za-z])" + e + r"(?![A-Za-z])"
        parts.append(e)
    return re.compile("|".join(parts), re.IGNORECASE)


def compile_phrase_pattern(phrases: list[str]) -> re.Pattern | None:
    """표현 목록 중 하나라도 들어 있으면 맞는 정규식. 목록이 비면 None."""
    if not phrases:
        return None
    return re.compile("|".join(re.escape(x) for x in phrases), re.IGNORECASE)


@dataclass
class InterestTopic:
    key: str                      # 영문 키. 열 이름은 int_<key>
    label: str                    # 한글 이름
    keywords: list[str]
    ignore: list[str]             # 키워드를 찾기 전에 지우는 표현(예: 독서의 "산책" → "책"이 걸리지 않게)
    reject: list[str]             # 들어 있으면 그 항목은 이 주제로 치지 않는 표현(예: 뷰티의 "반려견")
    pattern: re.Pattern
    ignore_pattern: re.Pattern | None
    reject_pattern: re.Pattern | None

    def matches(self, item: str) -> bool:
        """취미 항목 하나가 이 주제에 해당하는가."""
        if self.reject_pattern is not None and self.reject_pattern.search(item):
            return False
        if self.ignore_pattern is not None:
            item = self.ignore_pattern.sub(" ", item)
        return self.pattern.search(item) is not None


def load_interest_topics(path: Path) -> tuple[str, list[InterestTopic]]:
    spec = _read_json(path)
    topics = []
    for t in spec["topics"]:
        if len(set(k.lower() for k in t["keywords"])) != len(t["keywords"]):
            raise ValueError(f"{path}: 주제 {t['key']}에 중복된 키워드가 있다")
        topics.append(InterestTopic(
            key=t["key"], label=t["label"], keywords=t["keywords"],
            ignore=t.get("ignore", []), reject=t.get("reject", []),
            pattern=compile_keyword_pattern(t["keywords"]),
            ignore_pattern=compile_phrase_pattern(t.get("ignore", [])),
            reject_pattern=compile_phrase_pattern(t.get("reject", [])),
        ))
    if len({t.key for t in topics}) != len(topics):
        raise ValueError(f"{path}: 주제 키가 중복된다")
    return spec["column_prefix"], topics


@dataclass
class Config:
    rules: dict
    age_shift: dict
    occupation_group: dict[str, str]
    occupation_bonus: dict[str, int]
    keywords: list[str]
    keyword_pattern: re.Pattern
    inputs_hash: dict[str, str]
    interest_prefix: str = "int_"
    interest_topics: list[InterestTopic] = field(default_factory=list)
    thresholds: dict | None = None
    item_topic_cache: dict = field(default_factory=dict, repr=False)  # 취미 항목 -> 해당 주제(계산 결과 재사용)
    former_pattern: re.Pattern = field(init=False)

    def __post_init__(self):
        self.former_pattern = re.compile(self.rules["former_occupation_pattern"])

    # 자주 쓰는 값
    @property
    def age_labels(self) -> list[str]:
        return [g["label"] for g in self.rules["age_groups"]]

    @property
    def grades(self) -> int:
        return int(self.rules["grades"])

    @property
    def interest_columns(self) -> list[str]:
        return [self.interest_prefix + t.key for t in self.interest_topics]

    @property
    def output_columns(self) -> list[str]:
        """내부용 파일의 열. 신상 정보 11개 + 성향 축 7개 + 주제 관심도."""
        return PROFILE_COLUMNS + TRAIT_COLUMNS + self.interest_columns

    def shift(self, column: str) -> dict[str, float]:
        return self.age_shift["shift"][column]

    def rho(self, column: str) -> float:
        return float(self.age_shift["rho"][column])

    def require_thresholds(self) -> dict:
        if self.thresholds is None:
            raise RuntimeError(
                "mappings/thresholds.json이 없다. 먼저 `python src/fit_thresholds.py --input <원본 parquet>`을 실행한다."
            )
        return self.thresholds


def load_config(mappings_dir: Path = MAPPINGS, with_thresholds: bool = True) -> Config:
    mappings_dir = Path(mappings_dir)
    rules = _read_json(mappings_dir / "rules.json")
    age_shift = _read_json(mappings_dir / "age_shift.json")

    occ = pd.read_csv(mappings_dir / "occupation_group.csv", encoding="utf-8-sig")
    need = {"occupation", "occupation_group", "t1_bonus"}
    if not need.issubset(occ.columns):
        raise ValueError(f"occupation_group.csv에 컬럼이 빠졌다: {need - set(occ.columns)}")
    if occ["occupation"].duplicated().any():
        raise ValueError("occupation_group.csv에 중복된 직업이 있다")
    allowed = set(rules["occupation_groups_employed"])
    bad = set(occ["occupation_group"]) - allowed
    if bad:
        raise ValueError(f"occupation_group.csv에 허용되지 않는 직업군이 있다: {sorted(bad)}")

    keywords = load_keywords(mappings_dir / "it_keywords.txt")
    interest_prefix, interest_topics = load_interest_topics(mappings_dir / "interest_keywords.json")

    # 5분위 경계와 표준화용 통계는 아래 파일들의 내용에 따라 달라진다.
    inputs_hash = {
        name: file_sha256(mappings_dir / name)
        for name in ["rules.json", "age_shift.json", "occupation_group.csv", "it_keywords.txt", "interest_keywords.json"]
    }

    cfg = Config(
        rules=rules,
        age_shift=age_shift,
        occupation_group=dict(zip(occ["occupation"], occ["occupation_group"])),
        occupation_bonus=dict(zip(occ["occupation"], occ["t1_bonus"].astype(int))),
        keywords=keywords,
        keyword_pattern=compile_keyword_pattern(keywords),
        inputs_hash=inputs_hash,
        interest_prefix=interest_prefix,
        interest_topics=interest_topics,
    )

    th_path = mappings_dir / "thresholds.json"
    if with_thresholds and th_path.exists():
        th = _read_json(th_path)
        stale = {k for k, v in inputs_hash.items() if th.get("inputs_hash", {}).get(k) != v}
        if stale:
            raise RuntimeError(
                "thresholds.json이 지금의 mappings 파일과 맞지 않는다(바뀐 파일: "
                + ", ".join(sorted(stale))
                + "). `python src/fit_thresholds.py --input <원본 parquet>`으로 다시 계산한다."
            )
        cfg.thresholds = th
    return cfg
