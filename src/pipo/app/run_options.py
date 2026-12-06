"""입력 화면의 실행 설정: 난수 재현 번호와 봇 수. 화면(Streamlit)을 쓰지 않는 순수 계산.

엔진·추출 방식은 바꾸지 않는다. 여기서는 사용자가 넣은 값을 확인하고, 지금 추출 방식(sample.sample_bots)에서
몇 명까지 뽑히는지를 같은 식으로 미리 센다.
"""
from __future__ import annotations

import math

BOT_CHOICES = (300, 1000, 3000, 10000)     # 직접 입력은 받지 않음. 300보다 적은 값은 고를 수 없음
BOT_DEFAULT = 1000
# 재현 번호의 범위: 앱이 새로 만드는 번호의 범위와 같다 (streamlit_app._app_seed: 1 ~ 2^31-1).
SEED_MIN, SEED_MAX = 1, 2**31 - 1
SEED_HELP = "같은 페이지, 같은 답, 같은 번호, 같은 봇 수면 같은 결과가 나옵니다."


def parse_seed(text) -> tuple[int | None, str | None]:
    """넣은 글 -> (번호, 오류). 비어 있으면 (None, None) = 새 번호. 자릿수 쉼표와 빈칸은 허용."""
    raw = str(text or "").strip()
    if not raw:
        return None, None
    digits = raw.replace(",", "").replace(" ", "")
    if not (digits.isascii() and digits.isdigit()):
        return None, f"난수 재현 번호는 숫자만 넣을 수 있습니다. (넣은 값: {raw[:30]})"
    value = int(digits)
    if not SEED_MIN <= value <= SEED_MAX:
        return None, f"난수 재현 번호는 {SEED_MIN:,}부터 {SEED_MAX:,}까지입니다. (넣은 값: {raw[:30]})"
    return value, None


def check_bots(n) -> int:
    """봇 수는 정해진 선택지 중 하나여야 한다 (300 미만·직접 입력은 막음)."""
    if isinstance(n, bool) or not isinstance(n, int) or n not in BOT_CHOICES:
        raise ValueError(f"봇 수는 {', '.join(f'{c:,}' for c in BOT_CHOICES)} 중에서 고릅니다. (받은 값: {n!r})")
    return n


def selectable(n_in: int, n_out: int, cap: float, n: int) -> int:
    """n명을 요청하면 뽑히는 수. sample_bots와 같은 식: 타깃 연령 안 전부 + 주변 연령은 floor(cap * n)명까지."""
    return min(int(n), int(n_in) + min(int(n_out), math.floor(float(cap) * int(n))))


def max_bots(n_in: int, n_out: int, cap: float, limit: int) -> int:
    """모자라지 않게 요청할 수 있는 가장 큰 봇 수 (limit 이하)."""
    m = int(limit)
    while m > 0 and selectable(n_in, n_out, cap, m) < m:
        m -= 1
    return m
