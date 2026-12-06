"""난수 흐름 (구현계획 5장).

엔진 안 판정(R2, READ, OP, RETRY, CLICK, HSCROLL, REJUDGE, REJUDGE_END)은 판정 하나마다 주사위를 따로 정한다:
    u = default_rng([run_seed, h(persona_uuid), h(key), decision_code]).random()
- key: 요소 판정이면 element_id, R2면 축 이름(T1..)
- h: sha256 앞 8바이트 (Python hash()는 실행마다 바뀌므로 쓰지 않음)

R1 봇 추출 주사위만 다른 방식 (2026-11-30 변경, 사용자 승인):
    x = sha256(f"{run_seed}|{persona_uuid}|sample|1") 앞 8바이트(big-endian) >> 12   (52비트 정수)
    u = (x + 0.5) / 2**52                                                            (u ∈ (0, 1))
- 이유: R1은 후보 전원(100만 행 집단에서 연령만 주면 약 68만 명)에 주사위가 필요한데
  default_rng를 후보마다 새로 만들면 약 12초 걸림. sha256 한 번 + 정수 연산은 numpy로 한꺼번에 처리됨
- 성질: 봇마다 독립(다른 봇이 추가·삭제돼도 그 봇 값 불변), 같은 seed면 같은 값,
  정수·2의 거듭제곱 나눗셈만 쓰므로 플랫폼 무관. x + 0.5 는 float64로 정확히 표현됨 -> 0과 1이 안 나옴(log 안전)
- 같은 seed라도 2026-11-30 이전과는 뽑히는 봇이 다름
- 엔진 주사위(dice)는 그대로 둠: 원본 vs 변형 비교(공통 난수) 성질을 건드리지 않기 위해

테스트에서는 FixedDice를 주입한다.
"""

from __future__ import annotations

import hashlib
from typing import Mapping, Protocol

import numpy as np

DECISION_CODE: dict[str, int] = {
    "SAMPLE": 1,   # R1 봇 추출 (sample_u / sample_u_array 전용, dice로 뽑지 않음)
    "R2": 2,       # 단계 안 개인차 (key = 축 이름)
    "READ": 3,     # R3 글 읽기
    "OP": 41,      # R4 조작 실패
    "RETRY": 42,   # R4 실패 후 재시도
    "CLICK": 5,    # R5 CTA 클릭
    "HSCROLL": 6,  # S21 가로 탐색: 목표 CTA를 보나 (key = "@page", 봇마다 한 번)
    "REJUDGE": 51, # D19 참여 절차 안에서 계속할지 다시 판단 (key = 그 버튼의 element_id). 기존 코드는 그대로
    "REJUDGE_END": 52,  # D20 전환으로 기록하기 직전의 판단 (key = 참여 절차의 마지막 요소, 없으면 "@page")
}


def stable_hash(text: str) -> int:
    """sha256 앞 8바이트를 부호 없는 정수로."""
    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "big")


def dice(run_seed: int, persona_uuid: str, key: str, decision_code: int) -> float:
    seq = [int(run_seed), stable_hash(persona_uuid), stable_hash(key), int(decision_code)]
    return float(np.random.default_rng(seq).random())


_SAMPLE_SUFFIX = "|sample|" + str(DECISION_CODE["SAMPLE"])
_SAMPLE_DENOM = float(2 ** 52)


def _sample_key(run_seed: int, persona_uuid: str) -> bytes:
    return f"{int(run_seed)}|{persona_uuid}{_SAMPLE_SUFFIX}".encode("utf-8")


def sample_u(run_seed: int, persona_uuid: str) -> float:
    """R1 추출 주사위 하나 (순수 Python 참조 구현). u ∈ (0, 1)."""
    x = int.from_bytes(hashlib.sha256(_sample_key(run_seed, persona_uuid)).digest()[:8], "big") >> 12
    return (x + 0.5) / _SAMPLE_DENOM


def sample_u_array(run_seed: int, persona_uuids) -> np.ndarray:
    """R1 추출 주사위를 한꺼번에. sample_u와 비트 단위로 같은 float64 배열."""
    sha = hashlib.sha256
    buf = b"".join(sha(_sample_key(run_seed, uid)).digest()[:8] for uid in persona_uuids)
    x = np.frombuffer(buf, dtype=">u8") >> np.uint64(12)
    return (x.astype(np.float64) + 0.5) / _SAMPLE_DENOM


class DiceSource(Protocol):
    def __call__(self, persona_uuid: str, key: str, decision_code: int) -> float: ...


class RngDice:
    """run_seed를 묶어 둔 주사위. 엔진에 주입한다."""

    def __init__(self, run_seed: int) -> None:
        self.run_seed = int(run_seed)

    def __call__(self, persona_uuid: str, key: str, decision_code: int) -> float:
        return dice(self.run_seed, persona_uuid, key, decision_code)


class DiceMissing(KeyError):
    pass


class FixedDice:
    """테스트용 고정 주사위.

    values: {(key, decision_code): u} 또는 {(persona_uuid, key, decision_code): u}.
    없는 판정을 물으면 default를 돌려주고, default가 None이면 DiceMissing.
    뽑힌 순서는 self.drawn에 남는다.
    """

    def __init__(self, values: Mapping[tuple, float], default: float | None = None) -> None:
        self._values = dict(values)
        self._default = default
        self.drawn: list[tuple[str, str, int, float]] = []

    def __call__(self, persona_uuid: str, key: str, decision_code: int) -> float:
        k3 = (persona_uuid, key, decision_code)
        k2 = (key, decision_code)
        if k3 in self._values:
            u = float(self._values[k3])
        elif k2 in self._values:
            u = float(self._values[k2])
        elif self._default is not None:
            u = float(self._default)
        else:
            raise DiceMissing(f"고정 주사위에 없는 판정: persona={persona_uuid} key={key} code={decision_code}")
        self.drawn.append((persona_uuid, key, decision_code, u))
        return u
