"""B36: 글자색·배경색·대비·글자 크기를 화면에 보이는 대로 재는가. 페이지는 전부 직접 만든 작은 합성 HTML.

기대 대비는 손으로 계산한 값이다 (WCAG 상대 휘도 L = 0.2126 R + 0.7152 G + 0.0722 B, 대비 = (밝은 쪽 + 0.05) / (어두운 쪽 + 0.05)).
  흰색 #ffffff (L 1)  대  #0558e1 (L 0.12447)                 -> 1.05 / 0.17447 = 6.02
  #3c2c24 (L 0.02900) 대  #0558e1                              -> 0.17447 / 0.07900 = 2.21   (고치기 전에 나오던 틀린 값)
  흰색 대 #1a1a1a (L 0.01033)                                  -> 1.05 / 0.06033 = 17.40
  검정 반투명 rgba(0,0,0,.5) 를 흰색 위에 -> 채널 127.5 (적으면 #808080, L 0.21404), 흰 글자 -> 1.05 / 0.26404 = 3.98
  흰 글자 반투명 rgba(255,255,255,.5) 를 검정 위에 -> 채널 127.5, 검정 배경 -> 0.26404 / 0.05 = 5.28
  opacity .5 인 버튼(검정 배경, 흰 글자)을 흰 바탕 위에 -> 배경 127.5, 글자 흰색 -> 3.98
"""
from pathlib import Path

import pytest

from pipo.contracts import PageSource

BTN = 'display:block;width:320px;height:56px;border:0;padding:0;'


@pytest.fixture(scope='module')
def browser_available():
    pw = pytest.importorskip('playwright.sync_api')
    with pw.sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():
            pytest.skip('Chromium runtime not installed')


def _cta(tmp_path, body, css=''):
    """본문에 참여 버튼 하나(id=go)가 든 페이지를 하네스로 뽑아 그 요소를 돌려 줌."""
    from pipo.harness import extract_page
    p = tmp_path / 'page.html'
    p.write_text('<!doctype html><meta charset="utf-8"><style>body{margin:0;color:#3c2c24;font-size:16px}' + css
                 + '</style><h1>12월 이벤트</h1><p>지금 참여하면 쿠폰을 드립니다.</p>' + body, encoding='utf-8')
    facts = extract_page([PageSource('html', str(p))], (1440, 900))
    assert facts['harness_version'] == 'dom-capture-v12'
    return next(e for e in facts['elements'] if e['element_id'] == 'go')


def _why(el):
    return [x for x in el['evidence'] if x.startswith('대비 못 잼')]


def test_text_colour_comes_from_the_inner_element_that_draws_the_text(browser_available, tmp_path):
    """이번 문제: 버튼에 배경색, 글자색은 안쪽 요소에. 버튼 자신의 color(물려받은 #3c2c24)로 재면 2.21 이 나온다."""
    el = _cta(tmp_path, f'<div id="go" role="button" style="{BTN}background:#0558E1;position:fixed;left:0;bottom:0;width:100%">'
                        '<h2 style="color:white;font-size:22px;margin:0">쿠폰 받기</h2></div>')
    assert (el['kind'], el['fg'], el['bg']) == ('cta', '#ffffff', '#0558e1')
    assert el['contrast'] == pytest.approx(6.02, abs=0.01)
    assert any('안쪽 요소 <h2>' in x for x in el['evidence'])


def test_transparent_button_takes_the_background_of_its_ancestor(browser_available, tmp_path):
    el = _cta(tmp_path, f'<div style="background:#1a1a1a;padding:20px"><div><button id="go" style="{BTN}background:transparent;color:#fff">'
                        '쿠폰 받기</button></div></div>')
    assert (el['fg'], el['bg']) == ('#ffffff', '#1a1a1a')
    assert el['contrast'] == pytest.approx(17.40, abs=0.01)


def test_translucent_layers_are_blended_with_what_is_under_them(browser_available, tmp_path):
    back = _cta(tmp_path, f'<div style="background:#fff"><button id="go" style="{BTN}background:rgba(0,0,0,.5);color:#fff">쿠폰 받기</button></div>')
    assert (back['fg'], back['bg']) == ('#ffffff', '#808080')
    assert back['contrast'] == pytest.approx(3.98, abs=0.01)
    text = _cta(tmp_path, f'<button id="go" style="{BTN}background:#000;color:rgba(255,255,255,.5)">쿠폰 받기</button>')
    assert (text['fg'], text['bg']) == ('#808080', '#000000')
    assert text['contrast'] == pytest.approx(5.28, abs=0.01)
    assert any('투명도' in x for x in text['evidence'])


def test_opacity_of_the_element_or_an_ancestor_is_applied(browser_available, tmp_path):
    own = _cta(tmp_path, f'<div style="background:#fff"><button id="go" style="{BTN}background:#000;color:#fff;opacity:.5">쿠폰 받기</button></div>')
    assert (own['fg'], own['bg']) == ('#ffffff', '#808080')
    assert own['contrast'] == pytest.approx(3.98, abs=0.01)
    parent = _cta(tmp_path, f'<div style="background:#fff"><div style="opacity:.5"><button id="go" style="{BTN}background:#000;color:#fff">'
                            '쿠폰 받기</button></div></div>')
    assert (parent['fg'], parent['bg'], parent['contrast']) == (own['fg'], own['bg'], own['contrast'])


@pytest.mark.parametrize('background,word', [
    ('linear-gradient(90deg,#0558e1,#00c2ff)', '그러데이션'),
    ("url('data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==')", '이미지'),
])
def test_gradient_or_image_background_gives_no_contrast(browser_available, tmp_path, background, word):
    """글자 뒤가 그러데이션·이미지면 한 색으로 정할 수 없다: 대비 null, 까닭을 남김 ("쟀는데 낮음"과 구분)."""
    el = _cta(tmp_path, f'<button id="go" style="{BTN}background:{background};color:#fff">쿠폰 받기</button>')
    assert el['contrast'] is None and el['bg'] is None and el['fg'] == '#ffffff'
    assert _why(el) and word in _why(el)[0]
    # 조상이 그러데이션이어도 같다. 그 위에 불투명한 색이 깔리면 그 색으로 잰다
    under = _cta(tmp_path, f'<div style="background:{background};padding:20px"><button id="go" style="{BTN}background:transparent;color:#fff">'
                           '쿠폰 받기</button></div>')
    assert under['contrast'] is None and _why(under)
    covered = _cta(tmp_path, f'<div style="background:{background};padding:20px"><button id="go" style="{BTN}background:#0558e1;color:#fff">'
                             '쿠폰 받기</button></div>')
    assert covered['contrast'] == pytest.approx(6.02, abs=0.01) and not _why(covered)


def test_font_size_and_weight_come_from_the_element_that_draws_the_text(browser_available, tmp_path):
    """버튼 자신은 12px, 안쪽 글자 요소는 20px 굵게: 화면에 보이는 글자는 20px 이다 (S03, S02 의 큰 글 판정)."""
    el = _cta(tmp_path, f'<button id="go" style="{BTN}background:#0558e1;color:#fff;font-size:12px;font-weight:400">'
                        '<span style="font-size:20px;font-weight:700">쿠폰 받기</span></button>')
    assert (el['font_px'], el['font_weight']) == (20, 700)
    assert el['contrast'] == pytest.approx(6.02, abs=0.01)


def test_main_label_is_used_when_inner_texts_have_different_colours(browser_available, tmp_path):
    """글자 요소가 여럿이고 색이 다르면 글자가 가장 많은 주 문구 기준. 어느 것을 골랐는지 남김."""
    el = _cta(tmp_path, f'<button id="go" style="{BTN}background:#0558e1;color:#3c2c24">'
                        '<span style="color:#ffffff;font-size:18px">쿠폰 지금 받기</span> <small style="color:#ffd400;font-size:11px">무료</small></button>')
    assert (el['fg'], el['font_px']) == ('#ffffff', 18)
    assert el['contrast'] == pytest.approx(6.02, abs=0.01)
    assert any('2가지' in x and '쿠폰 지금 받기' in x for x in el['evidence'])


def test_plain_button_is_measured_as_before(browser_available, tmp_path):
    el = _cta(tmp_path, f'<button id="go" style="{BTN}background:#0558e1;color:#fff;font-size:17px">쿠폰 받기</button>')
    assert (el['fg'], el['bg'], el['font_px']) == ('#ffffff', '#0558e1', 17)
    assert el['contrast'] == pytest.approx(6.02, abs=0.01)
    assert not any('안쪽 요소' in x or '투명도' in x or '못 잼' in x for x in el['evidence'])
