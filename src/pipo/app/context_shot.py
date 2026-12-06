"""참여 버튼 목록의 작은 캡처: 요소만 오리면 무엇인지 알 수 없는 것(넘기는 화살표 등)을 둘레와 함께 보여 준다.

하네스가 이미 찍어 둔 그 장의 전체 캡처(x_capture.pages)에서 요소 둘레를 정해 둔 여백만큼 넓혀 오리고, 그 안에서 해당 요소에
테두리를 그린다. 새로 찍지 않고, 요소 사실을 바꾸지 않고, 무엇도 판단하지 않는다. 같은 입력이면 같은 그림.
화면 고정 요소는 전체 캡처에서 숨겨져 있어(x_capture.fixed), 하네스가 첫 화면에서 따로 오려 둔 그림을 제자리에 붙인 뒤 오린다.
"""
from __future__ import annotations

import base64
import io
from typing import Any, Mapping

MARGIN_X = 200          # 요소 좌우로 더 보여 주는 폭 (CSS px = 캡처 px)
MARGIN_Y = 110          # 요소 위아래로 더 보여 주는 높이
MAX_SIZE = (720, 480)   # 목록에 넣는 그림의 최대 크기 (넘으면 비율을 지켜 줄임)
TALL_LIMIT = 900        # 이보다 긴 요소(반복 묶음 등)는 윗부분 이만큼만 보여 줌 (한 화면 높이. 아래쪽 테두리는 그리지 않음)
BORDER_INNER = (0x20, 0x25, 0x1C)   # 리포트의 선택 표시와 같은 두 겹 테두리 (안쪽 어두운 선, 바깥쪽 라임 선)
BORDER_OUTER = (0xC6, 0xF2, 0x4A)
BORDER_PX = 2           # 겹마다의 굵기 (줄인 뒤의 그림 기준)
PREFIX = "data:image/png;base64,"


def _image(src: Any):
    from PIL import Image
    if not isinstance(src, str) or not src.startswith(PREFIX):
        return None
    try:
        return Image.open(io.BytesIO(base64.b64decode(src[len(PREFIX):]))).convert("RGB")
    except (ValueError, OSError):
        return None


def context_box(box, width: int, height: int) -> tuple[int, int, int, int]:
    """요소 상자 [x, y, w, h]를 여백만큼 넓힌 오릴 자리 (left, top, right, bottom). 캡처 밖으로 나가지 않는다."""
    x, y, w, h = (float(v) for v in box)
    return (max(0, int(x - MARGIN_X)), max(0, int(y - MARGIN_Y)),
            min(width, int(x + w + MARGIN_X + .99)), min(height, int(y + h + MARGIN_Y + .99)))


def context_png(page_image, element: Mapping[str, Any]) -> bytes | None:
    """그 장의 전체 캡처(PIL 그림)와 요소 -> 둘레를 포함하고 요소에 테두리를 그린 PNG. 만들 수 없으면 None."""
    from PIL import ImageDraw
    cap = element.get("x_capture") or {}
    box = cap.get("bbox") or element.get("bbox")
    if page_image is None or not isinstance(box, (list, tuple)) or len(box) != 4:
        return None
    try:
        x, y, w, h = (float(v) for v in box)
    except (TypeError, ValueError):
        return None
    if not (w > 0 and h > 0 and x < page_image.width and y < page_image.height and x + w > 0 and y + h > 0):
        return None                         # 캡처 한도 밖의 요소: 둘레를 보여 줄 수 없음
    cut = h > TALL_LIMIT                    # 아주 긴 요소: 목록의 그림이 끝없이 길어지지 않게 윗부분만
    area = context_box((x, y, w, min(h, TALL_LIMIT)), page_image.width, page_image.height)
    if area[2] <= area[0] or area[3] <= area[1]:
        return None
    shot = page_image.crop(area)
    if cap.get("fixed"):
        own = _image(cap.get("image"))
        if own is not None:
            # 화면 고정 요소: 전체 캡처에는 없으므로 따로 찍어 둔 그림을 제자리에 붙임
            size = (max(1, int(min(x + w, page_image.width) - max(0, x))), max(1, int(min(y + h, page_image.height) - max(0, y))))
            shot.paste(own.resize(size), (int(max(0, x)) - area[0], int(max(0, y)) - area[1]))
    scale = min(1.0, MAX_SIZE[0] / shot.width, MAX_SIZE[1] / shot.height)
    if scale < 1.0:
        shot = shot.resize((max(1, round(shot.width * scale)), max(1, round(shot.height * scale))))
    # 테두리는 요소 바깥쪽에 그림 (요소 자체를 가리지 않게). 그림 가장자리에 닿으면 안쪽으로 밀림
    left, top = (x - area[0]) * scale, (y - area[1]) * scale
    right, bottom = left + w * scale, top + h * scale
    draw = ImageDraw.Draw(shot)
    for i, color in ((0, BORDER_INNER), (1, BORDER_OUTER)):
        for k in range(BORDER_PX):
            d = i * BORDER_PX + k + 1
            draw.rectangle((max(0, round(left) - d), max(0, round(top) - d),
                            min(shot.width - 1, round(right) + d - 1),
                            round(bottom) + d - 1 if cut else min(shot.height - 1, round(bottom) + d - 1)), outline=color)
    buf = io.BytesIO()
    shot.save(buf, format="PNG")
    return buf.getvalue()


def context_shots(facts: Mapping[str, Any], element_ids) -> dict[str, bytes]:
    """element_id -> 둘레를 포함한 PNG. 그 장의 전체 캡처가 없거나 자리를 모르는 요소는 넣지 않는다 (부르는 쪽이 요소만 오린 그림을 씀)."""
    wanted = set(element_ids)
    pages = {p.get("page_index"): p for p in (facts.get("x_capture") or {}).get("pages") or [] if isinstance(p, dict)}
    opened: dict[Any, Any] = {}
    out: dict[str, bytes] = {}
    for e in facts.get("elements") or []:
        if not isinstance(e, dict) or e.get("element_id") not in wanted:
            continue
        index = (e.get("x_capture") or {}).get("page_index")
        if index not in pages:
            continue
        if index not in opened:
            opened[index] = _image(pages[index].get("image"))
        png = context_png(opened[index], e)
        if png:
            out[e["element_id"]] = png
    return out
