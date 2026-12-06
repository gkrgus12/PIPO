"""실행 요청·결과 계약 v1 (2026-11-29 초안).

화면(Streamlit)·CLI·나중의 서버(FastAPI)가 모두 이 두 자료형으로 `pipo.pipeline.run_simulation()`을 부른다.
- 이 파일은 자료형과 입력 검증만 둔다. 계산·DB·네트워크를 import하지 않는다.
- 필드를 바꾸면 CONTRACT_VERSION을 올리고 통합_구현계획.md 4장 표에 적는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

CONTRACT_VERSION = "v1"

SourceKind = Literal["folder", "zip", "url", "html"]
SOURCE_KINDS: tuple[str, ...] = ("folder", "zip", "url", "html")
# 화면 캡처(x_capture) 한도: 추출기가 만들고 리포트가 다시 읽을 때 같은 값으로 검사한다.
# 어느 추출기(pipo.harness)를 쓰든 이 값을 따른다. PNG 픽셀 = CSS px (deviceScaleFactor 1).
CAPTURE_MAX_WIDTH = 2048
CAPTURE_MAX_HEIGHT = 40000

TOPIC_TBD = "TBD"  # 주제 범주 목록(topic_id)은 세그먼트 담당이 정함. 정해지기 전에는 문자열 그대로 받고 INT unscored


@dataclass(frozen=True)
class PageSource:
    """입력 페이지 한 장. 목록의 0번 = landing, 1번부터 = funnel 단계 순서."""
    kind: SourceKind
    ref: str                      # 폴더·zip 경로 또는 URL
    facts_override: str | None = None  # 하네스 대신 요소 사실 JSON 경로 (fixture 어댑터, 테스트용)

    def __post_init__(self) -> None:
        if self.kind not in SOURCE_KINDS:
            raise ValueError(f"모르는 페이지 입력 종류: {self.kind!r} (가능: {', '.join(SOURCE_KINDS)})")
        if not self.ref:
            raise ValueError("페이지 입력 경로·URL이 비어 있음")


@dataclass(frozen=True)
class RunRequest:
    pages: tuple[PageSource, ...]
    age_range: tuple[int, int]               # 타깃 연령, 양끝 포함
    topic: str                               # 필수 (팀 결정 2026-11-26)
    n: int = 1000
    seed: int = 42
    variant_pages: tuple[PageSource, ...] | None = None   # 있으면 같은 봇·같은 seed로 원본 vs 변형
    placeholders: bool = False               # TBD 엔진 숫자를 placeholder로 돌릴지
    pool_version: str | None = None          # None = DB에 적재된 최신 봇 집단
    viewport: tuple[int, int] = (1440, 900)   # 기준 화면 PC (팀 결정 2026-12-02)
    config: dict[str, str] = field(default_factory=dict)  # 규칙표·파라미터 파일 경로 덮어쓰기 (기본은 config/)
    owner: str | None = None                 # 서버 이전 때 사용자 구분용. 로컬에서는 None
    allow_remote_styles: bool = False        # 하네스가 외부 주소의 스타일시트·글꼴을 불러와도 되는가 (기본: 외부 요청 없음)
    facts_patch: str | None = None           # 사람이 확인한 사실 JSON 경로 (schemas/facts_patch_v1.json). 원본 페이지에만 덧붙임

    def __post_init__(self) -> None:
        if not self.pages:
            raise ValueError("페이지 입력이 없음")
        lo, hi = self.age_range
        if not (19 <= lo <= hi):
            raise ValueError(f"연령 범위가 잘못됨: {self.age_range} (19세 이상, 앞 ≤ 뒤)")
        if not self.topic or not self.topic.strip():
            raise ValueError("주제는 필수 입력")
        if self.n < 1:
            raise ValueError(f"봇 수는 1 이상: {self.n}")
        if self.variant_pages is not None and not self.variant_pages:
            raise ValueError("변형 페이지를 주려면 한 장 이상")


@dataclass(frozen=True)
class RunResult:
    run_id: str                              # UUID 문자열
    experiment_id: str | None                # 변형 비교면 두 run을 묶는 id
    page_id: str                             # DB page_id = <요소 사실 page_id>@<viewport·page_height_px·elements 정렬 JSON sha256 앞 12자리>
    contract_version: str
    engine_version: str
    pool_version: str
    n_bots: int
    n_in_target: int
    has_placeholder: bool
    placeholder_keys: tuple[str, ...]
    unscored_axes: tuple[str, ...]           # T7, INT 등. 리포트에서 회색·경고
    summary: dict[str, Any]                  # pipo.engine.ledger.summarize() 결과 그대로
    variant_run_id: str | None = None
    variant_page_id: str | None = None
    variant_summary: dict[str, Any] | None = None
    warnings: tuple[str, ...] = ()           # 하네스 경고, 봇 부족(short) 등
