"""화면 모양 정보가 빠진 저장본을 읽지 않는다 (dom-capture-v10). 페이지는 직접 만든 작은 합성 HTML.

화면 모양을 스크립트가 실행 중에 만들어 넣는 페이지는 저장본에 그 규칙이 담기지 않는다. 그런 저장본에서 잰 버튼 크기·위치·색은
원래 페이지의 것이 아니므로 읽기에서 멈춘다. 판정은 잴 수 있는 사실로만 한다: class가 붙은 보이는 요소 가운데, 자기 class가
불러온 어떤 스타일 규칙에도 나오지 않고 계산된 모양도 기본값 그대로인 요소의 비율. class 이름의 뜻은 보지 않는다.
"""
from pathlib import Path

import pytest

from pipo.contracts import PageSource

HEAD = '<!doctype html><meta charset="utf-8"><title>합성</title>'
CTA = '<a id="go" href="next.html" {attr}>신청하기</a>'


@pytest.fixture(scope='module')
def browser_available():
    pw = pytest.importorskip('playwright.sync_api')
    with pw.sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():
            pytest.skip('Chromium runtime not installed')


def _read(tmp_path, html, css=None):
    from pipo.harness import extract_page
    page = tmp_path / 'index.html'
    page.write_text(html, encoding='utf-8')
    if css is not None:
        (tmp_path / 'site.css').write_text(css, encoding='utf-8')
    return extract_page([PageSource('html', str(page))], (1440, 900))


def _cards(n, cls):
    return ''.join(f'<div class="{cls} k{i}"><p class="{cls}-t t{i}">혜택 {i}</p></div>' for i in range(n))


def test_page_whose_styles_were_never_saved_stops(tmp_path, browser_available):
    """스타일 요소는 비어 있고, class는 잔뜩 붙어 있는데 걸리는 규칙이 하나도 없다: 읽기에서 멈춘다."""
    from pipo.harness import StyleLostError, StylesheetMissingError
    html = (HEAD + '<link rel="stylesheet" href="site.css"><style data-made-by-script></style>'
            '<div class="wrap a1"><h1 class="title b2">겨울 이벤트</h1>' + _cards(8, 'card')
            + CTA.format(attr='class="btn c3"') + '</div>')
    with pytest.raises(StyleLostError) as err:
        _read(tmp_path, html, css='html{font-size:16px}')          # 부르는 파일은 있음: 스타일시트 없음(StylesheetMissingError)과 다른 경우
    assert not isinstance(err.value, StylesheetMissingError)
    text = str(err.value)
    assert '화면 모양 정보가 빠져 있어 버튼의 크기와 위치를 잴 수 없습니다' in text
    assert '빈 스타일 1개' in text and '100%' in text and '단일 파일(.mhtml)' in text
    st = err.value.stats
    assert st['empty_style'] == 1 and st['classed'] == st['unmatched'] == st['lost'] == 19 and st['verdict'] == 'stop'


def test_styled_page_passes(tmp_path, browser_available):
    """class에 걸리는 규칙이 스타일시트 파일과 <style>에 있는 보통 페이지."""
    css = ('.wrap{max-width:960px;margin:0 auto}.card{padding:16px;border:1px solid #ddd}.card-t{color:#333;font-size:15px}'
           '@media (min-width:600px){.btn{display:inline-block;padding:14px 28px;background:#0558e1;color:#fff}}')
    html = (HEAD + '<link rel="stylesheet" href="site.css"><style>.title{font-size:40px;margin:24px 0}</style>'
            '<div class="wrap"><h1 class="title">겨울 이벤트</h1>' + _cards(8, 'card') + CTA.format(attr='class="btn"') + '</div>')
    facts = _read(tmp_path, html, css)
    assert facts['harness_version'] == 'dom-capture-v12'
    st = facts['x_style']['pages'][0]
    assert st['verdict'] == 'ok' and st['unmatched'] == 0 and st['lost'] == 0 and st['classed'] == 19
    assert not any('화면 모양' in w for w in facts['warnings'])
    go = next(e for e in facts['elements'] if e['element_id'] == 'go')
    assert go['bbox'][3] > 40                       # @media 안의 규칙도 걸린 것으로 셈


def test_partly_missing_styles_warn_but_continue(tmp_path, browser_available):
    """일부만 빠진 저장본: 멈추지 않고 경고를 남긴다. 사실 확인 화면과 리포트가 그 안내를 보여 준다."""
    from pipo.report.presentation import style_note
    css = '.wrap{max-width:960px}.card{padding:16px;border:1px solid #ddd}.card-t{color:#333}.btn{display:inline-block;padding:14px 28px;background:#0558e1;color:#fff}'
    html = (HEAD + '<link rel="stylesheet" href="site.css"><style></style><div class="wrap"><h1>겨울 이벤트</h1>' + _cards(5, 'card')
            + _cards(3, 'made') + CTA.format(attr='class="btn"') + '</div>')
    facts = _read(tmp_path, html, css)
    st = facts['x_style']['pages'][0]
    assert st['classed'] == 18 and st['lost'] == 6 and st['verdict'] == 'warn'          # 6/18 = 33%: 경고 기준(20%) 이상, 멈춤 기준(50%) 미만
    warn = [w for w in facts['warnings'] if '화면 모양 정보가 일부 빠진' in w]
    assert len(warn) == 1 and '빈 스타일 1개' in warn[0] and '33%' in warn[0] and '분석은 계속' in warn[0]
    note = style_note(facts)
    assert note and '일부 빠져 있습니다' in note and '1번째 장 33%' in note
    assert style_note({'x_style': {'pages': [{'page_index': 0, 'verdict': 'ok', 'classed': 18, 'lost': 0}]}}) is None
    assert style_note({}) is None                                           # 옛 하네스가 읽은 사실: 안내 없음


def test_page_styled_by_element_names_is_not_misjudged(tmp_path, browser_available):
    """class 없이 요소 이름으로만 꾸민 정상 페이지."""
    html = (HEAD + '<style>body{margin:0;font-family:sans-serif}h1{font-size:40px}section{padding:24px;background:#f4f4f4}'
            'p{color:#333}a{display:inline-block;padding:14px 28px;background:#0558e1;color:#fff}</style>'
            '<h1>겨울 이벤트</h1>' + ''.join(f'<section><p>혜택 {i}</p></section>' for i in range(12)) + CTA.format(attr=''))
    st = _read(tmp_path, html)['x_style']['pages'][0]
    assert st['classed'] == 0 and st['verdict'] == 'ok'


def test_plain_page_with_little_decoration_is_not_misjudged(tmp_path, browser_available):
    """꾸밈이 거의 없는 단순한 정상 페이지: 스타일이 아예 없고 class도 몇 개뿐."""
    html = (HEAD + '<h1>겨울 이벤트</h1>' + ''.join(f'<p>안내 {i}</p>' for i in range(12))
            + '<p class="note">유의 사항</p><div class="box"><p class="last">끝</p></div>' + CTA.format(attr=''))
    facts = _read(tmp_path, html)
    st = facts['x_style']['pages'][0]
    assert st['rules'] == 0 and st['classed'] == 3 and st['lost'] == 3 and st['verdict'] == 'ok'    # 요소 몇 개로는 비율을 내지 않음
    assert not any('화면 모양' in w for w in facts['warnings'])


def test_classes_used_only_as_script_hooks_are_not_misjudged(tmp_path, browser_available):
    """class는 스크립트용 표시로만 쓰고 모양은 요소 이름·style 속성으로 준 페이지: 규칙에 안 걸려도 모양이 기본값이 아니다."""
    box = 'padding:16px;border:1px solid #ddd;margin:8px 0'
    html = (HEAD + '<style>p{color:#333;font-size:15px;margin:0}</style><h1>겨울 이벤트</h1>'
            + ''.join(f'<div class="js-item track-{i}" style="{box}"><p class="js-text" style="padding:2px">혜택 {i}</p></div>' for i in range(8))
            + CTA.format(attr='class="js-go" style="display:inline-block;padding:14px 28px;background:#0558e1;color:#fff"'))
    st = _read(tmp_path, html)['x_style']['pages'][0]
    assert st['classed'] == st['unmatched'] == 17 and st['lost'] == 0 and st['verdict'] == 'ok'


def test_verdict_uses_only_the_stated_thresholds():
    from pipo.harness import STYLE_MIN_CLASSED, STYLE_STOP_LOST, STYLE_WARN_LOST, _css_selectors, style_verdict
    assert (STYLE_STOP_LOST, STYLE_WARN_LOST, STYLE_MIN_CLASSED) == (0.5, 0.2, 10)
    assert style_verdict({'classed': 100, 'lost': 50}) == 'stop' and style_verdict({'classed': 100, 'lost': 49}) == 'warn'
    assert style_verdict({'classed': 100, 'lost': 20}) == 'warn' and style_verdict({'classed': 100, 'lost': 19}) == 'ok'
    assert style_verdict({'classed': 9, 'lost': 9}) == 'ok' and style_verdict({'classed': 10, 'lost': 10}) == 'stop'
    n, used, attr = _css_selectors('/* .gone{} */ @media (min-width:1px){.a .b-c:hover,div.d\\:e{color:red}} @keyframes k{from{top:0}50%{top:1px}}'
                                   '[class^="x-"]{margin:0} .f{width:1.5px;background:url(a.b.png)}')
    assert n == 3 and used == {'a', 'b-c', 'd:e', 'f'} and attr == ['[class^="x-"]']
