"""설정 yaml 읽기 (구현계획 2-1 형식: value / placeholder / status / source).

value가 null인 항목이 하나라도 쓰이는데 placeholders=False면 실행을 거부한다.
placeholders=True면 placeholder 값을 쓰고 has_placeholder=True와 쓴 키 목록을 돌려준다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

import yaml

from pipo.engine.model import required_param_keys


class ParamsTBDError(RuntimeError):
    def __init__(self, keys: list[str], path: str) -> None:
        self.keys = keys
        super().__init__(
            f"{path}: 값이 비어 있는(status: TBD) 항목이 있어 실행하지 않습니다: {', '.join(keys)}. "
            "임시값으로 돌리려면 --placeholders를 주세요 (결과에 has_placeholder=true로 남음)."
        )


@dataclass
class LoadedParams:
    values: dict
    has_placeholder: bool
    placeholder_keys: list[str]
    status: dict = field(default_factory=dict)
    meta: dict = field(default_factory=dict)


def read_yaml(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _entry(raw: dict, key: str) -> dict:
    e = raw.get(key)
    if not isinstance(e, dict) or "value" not in e:
        raise KeyError(f"설정에 {key} 항목(value/status 형식)이 없음")
    return e


def resolve(raw: dict, keys: Iterable[str], placeholders: bool, path: str = "") -> LoadedParams:
    keys = list(keys)
    tbd = [k for k in keys if _entry(raw, k).get("value") is None]
    if tbd and not placeholders:
        raise ParamsTBDError(tbd, path)
    values, used, status = {}, [], {}
    for k in keys:
        e = _entry(raw, k)
        status[k] = e.get("status")
        if e.get("value") is None:
            if e.get("placeholder") is None:
                raise ValueError(f"{path}: {k}는 value도 placeholder도 없음")
            values[k] = e["placeholder"]
            used.append(k)
        else:
            values[k] = e["value"]
    meta = {k: v for k, v in raw.items() if not isinstance(v, dict)}
    return LoadedParams(values=values, has_placeholder=bool(used), placeholder_keys=used, status=status, meta=meta)


def load_engine_params(path: str | Path, placeholders: bool) -> LoadedParams:
    raw = read_yaml(path)
    du = _entry(raw, "depth_unit")
    unit = du.get("value") if du.get("value") is not None else du.get("placeholder")
    keys = required_param_keys(str(unit))
    if not placeholders:
        # depth_unit이 TBD면 어느 깊이 표를 쓸지도 모르므로 두 표를 모두 확인 대상으로 보여 줌
        all_keys = sorted(set(keys) | set(required_param_keys("pct")) | set(required_param_keys("screens")),
                          key=lambda k: list(raw).index(k) if k in raw else 10**6)
        tbd = [k for k in (keys if du.get("value") is not None else all_keys)
               if _entry(raw, k).get("value") is None]
        if tbd:
            raise ParamsTBDError(tbd, str(path))
    return resolve(raw, keys, placeholders, str(path))


def load_sampling(path: str | Path) -> LoadedParams:
    """봇 추출 설정. v0은 interest_tilt를 읽지 않음 (INT unscored)."""
    return resolve(read_yaml(path), ["age_sigma", "spill_cap", "candidate_range_sigma"], placeholders=False,
                   path=str(path))


def tbd_keys(path: str | Path) -> list[str]:
    raw = read_yaml(path)
    return [k for k, v in raw.items() if isinstance(v, dict) and "value" in v and v["value"] is None]
