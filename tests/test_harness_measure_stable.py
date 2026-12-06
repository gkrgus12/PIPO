"""하네스 측정 바로잡기 (dom-capture-v8). 페이지는 전부 직접 만든 작은 합성 HTML.

1. 꺼진 상태로 저장된 버튼: 표준 표시(disabled 속성, 꺼진 fieldset 안, aria-disabled="true")가 있으면
   꺼져 있다는 사실만 내고 색 대비는 재지 않는다. 크기·글자 크기는 그대로 잰다. class 이름은 보지 않는다.
2. 같은 파일은 몇 번을 읽어도 같은 사실: 끝이 있는 애니메이션은 끝난 뒤에 재고, 끝없이 도는 것은 표시한다.

기대 대비: 흰색 #ffffff 대 #0558e1 = 6.02 (tests/test_harness_contrast.py 의 손 계산과 같음).
"""
import json
from pathlib import Path

import pytest

from pipo.contracts import PageSource

BTN = 'display:block;width:320px;height:56px;border:0;padding:0;font-size:18px;background:#0558e1;color:#fff;'
OFF_CSS = '#go:disabled,#go[aria-disabled="true"],fieldset:disabled #go{background:#d6ddea}'   # 꺼진 색: 흰 글자와 대비 1.36


@pytest.fixture(scope='module')
def browser_available():
    pw = pytest.importorskip('playwright.sync_api')
    with pw.sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():
            pytest.skip('Chromium runtime not installed')


def _page(tmp_path, body, css=''):
    p = tmp_path / 'page.html'
    p.write_text('<!doctype html><meta charset="utf-8"><style>body{margin:0;color:#3c2c24;font-size:16px}' + css
                 + '</style><h1>12월 이벤트</h1><p>지금 참여하면 쿠폰을 드립니다.</p>' + body, encoding='utf-8')
    return p


def _extract(path):
    from pipo.harness import extract_page
    return extract_page([PageSource('html', str(path))], (1440, 900))


def _go(facts):
    return next(e for e in facts['elements'] if e['element_id'] == 'go')


@pytest.mark.parametrize('markup, sign', [
    (f'<button id="go" style="{BTN}" disabled>쿠폰 받기</button>', 'disabled 속성'),
    (f'<button id="go" style="{BTN}" disabled="">쿠폰 받기</button>', 'disabled 속성'),
    (f'<button id="go" style="{BTN}" aria-disabled="true">쿠폰 받기</button>', 'aria-disabled="true"'),
    (f'<a id="go" role="button" href="#" style="{BTN}" aria-disabled="true" data-bibo-kind="cta">쿠폰 받기</a>', 'aria-disabled="true"'),
    (f'<fieldset disabled style="border:0;margin:0;padding:0"><button id="go" style="{BTN}">쿠폰 받기</button></fieldset>', '꺼진 fieldset 안'),
])
def test_disabled_button_contrast_not_measured(tmp_path, browser_available, markup, sign):
    facts = _extract(_page(tmp_path, markup, OFF_CSS))
    assert facts['harness_version'] == 'dom-capture-v12'
    el = _go(facts)
    assert el['kind'] == 'cta' and el['disabled'] is True
    assert el['contrast'] is None and el['fg'] is None and el['bg'] is None      # 꺼진 색을 내지 않고, 켜진 색을 추측하지도 않음
    assert el['bbox'][2:] == [320, 56] and el['font_px'] == 18                   # 크기·글자 크기는 그대로 잼
    assert any(x.startswith('대비 못 잼: 꺼진 상태로 저장됨') and sign in x for x in el['evidence'])
    assert any('꺼진 상태로 저장된 참여 버튼 1개' in w for w in facts['warnings'])
    from pipo.report.presentation import disabled_note
    assert disabled_note(facts).startswith('꺼진 상태로 저장된 버튼 1개의 색 대비는 재지 못했습니다.')
    # 등급: 색 대비(S02)는 등급 없음(미확인), 크기·글자 크기는 그대로 매겨짐
    from pipo.page import build_page, load_rulebook
    from pipo.paths import config_path
    from pipo.pipeline import DEFAULT_CONFIG
    page = build_page(dict(facts), load_rulebook(config_path(DEFAULT_CONFIG['rulebook'])))
    grades = next(e for e in page.elements if e.element_id == 'go').grades
    assert 'cta_contrast' not in grades and {'cta_size', 'cta_font_size'} <= set(grades)
    assert 'S02' in page.unconfirmed_slots


@pytest.mark.parametrize('attrs', ['', 'aria-disabled="false"', 'class="disabled is-disabled btn-off"'])
def test_enabled_button_measured_as_before(tmp_path, browser_available, attrs):
    """켜진 버튼은 그대로 잰다. class 이름만으로는 꺼진 것으로 보지 않는다 (사이트마다 뜻이 다른 이름)."""
    facts = _extract(_page(tmp_path, f'<button id="go" style="{BTN}" {attrs}>쿠폰 받기</button>', OFF_CSS))
    el = _go(facts)
    assert 'disabled' not in el
    assert (el['fg'], el['bg'], el['contrast']) == ('#ffffff', '#0558e1', 6.02)
    from pipo.report.presentation import disabled_note
    assert disabled_note(facts) is None


MOVING = ('@keyframes settle{from{font-size:30.37px;margin-left:0}to{font-size:15px;margin-left:40px}}'
          '#box{font-size:15px;margin-left:40px;animation:settle .6s linear}')


def test_finite_animation_measured_after_it_ends(tmp_path, browser_available):
    """끝이 있는 애니메이션은 끝난 모습으로 잰다. 여러 번 읽어도 사실 파일이 바이트까지 같다 (캡처 포함)."""
    path = _page(tmp_path, f'<div id="box"><button id="go" style="{BTN}font-size:inherit">쿠폰 받기</button></div>', MOVING)
    runs = [_extract(path) for _ in range(3)]
    el = _go(runs[0])
    assert el['font_px'] == 15 and el['bbox'][0] == 40          # 진행 중의 값(15~30px, 0~40px)이 아니라 끝난 값
    assert 'x_moving' not in el and not any('한도' in w for w in runs[0]['warnings'])
    dumps = {json.dumps(f, ensure_ascii=False, sort_keys=True) for f in runs}
    assert len(dumps) == 1
    from pipo.pipeline import stored_page_id
    assert len({stored_page_id(f) for f in runs}) == 1          # 페이지 식별자(내용 해시 포함)도 같음


def test_measured_lengths_rounded_to_two_decimals(tmp_path, browser_available):
    facts = _extract(_page(tmp_path, f'<button id="go" style="{BTN}font-size:15.8476px;width:33.3333%">쿠폰 받기</button>'))
    el = _go(facts)
    assert el['font_px'] == 15.85
    assert all(round(v, 2) == v for v in el['bbox'])


def test_endless_animation_is_flagged(tmp_path, browser_available):
    """끝없이 도는 애니메이션은 기다리지 않고, 그것이 걸린 요소에 흔들릴 수 있다는 표시를 남긴다."""
    css = '@keyframes sway{from{margin-left:0}to{margin-left:30px}}#box{animation:sway 1s linear infinite alternate}'
    facts = _extract(_page(tmp_path, f'<div id="box"><button id="go" style="{BTN}">쿠폰 받기</button></div>', css))
    el = _go(facts)
    assert el['x_moving'] == ['sway']
    assert any('읽을 때마다 다를 수 있음' in x for x in el['evidence'])
    assert any('애니메이션이 걸린 요소' in w and 'x_moving' in w for w in facts['warnings'])
    assert 'x_moving' not in next(e for e in facts['elements'] if e['kind'] == 'hero')   # 걸리지 않은 요소는 표시 없음


def test_wait_limit_leaves_warning(tmp_path, browser_available, monkeypatch):
    """한도 안에 끝나지 않는 애니메이션: 그대로 재고, 장 경고와 요소 표시를 남긴다."""
    import pipo.harness as H
    monkeypatch.setattr(H, 'SETTLE_MAX_MS', 100)
    css = '@keyframes slow{from{margin-left:0}to{margin-left:30px}}#box{animation:slow 30s linear}'
    facts = _extract(_page(tmp_path, f'<div id="box"><button id="go" style="{BTN}">쿠폰 받기</button></div>', css))
    assert any('기다리는 한도' in w and '1번째 장' in w for w in facts['warnings'])
    assert _go(facts)['x_moving'] == ['slow']
