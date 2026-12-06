"""조건 후보의 낱말 경계와 장별 이미지 수 (dom-capture-v7). 페이지는 전부 작은 합성 HTML.

이미지는 1x1 PNG를 크기만 키워 쓴다 (하네스는 이미지 내용을 보지 않고 그려진 크기와 alt만 적는다).
"""
import re
from pathlib import Path

import pytest

from pipo import harness_words as W
from pipo.contracts import PageSource

PNG = ('data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==')


@pytest.fixture(scope='module')
def browser_available():
    pw = pytest.importorskip('playwright.sync_api')
    with pw.sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():
            pytest.skip('Chromium runtime not installed')


def _run(tmp_path, *pages):
    from pipo.harness import extract_page
    sources = []
    for i, html in enumerate(pages):
        p = tmp_path / f'page{i}.html'
        p.write_text('<!doctype html><meta charset="utf-8"><style>body{margin:0}</style>' + html, encoding='utf-8')
        sources.append(PageSource('html', str(p)))
    facts = extract_page(sources, (1440, 900))
    assert facts['harness_version'] == 'dom-capture-v12'
    return facts


@pytest.mark.parametrize('text,hit', [
    ('타 쿠폰과 중복 사용 불가', True), ('1회성 즉시 결제건은 할인불가', True),
    ('경영상의 위기 등에 따른 불가피한 경우', False), ('생활에 불가결한 서비스', False), ('천재지변 등 불가항력의 경우', False),
    ('신규 가입 고객에 한함', True), ('신규회원 전용 쿠폰', True), ('신규만 참여할 수 있습니다', True),
    ('가중평균대출금리(신규대출 기준)', False), ('카드 신규 출시 이후 3년 동안 유지됩니다', False),
    ('참여 조건을 확인하세요', True), ('지급조건: 익월 결제 시', True),
    ('제공조건 및 한도 등이 적용됩니다', False), ('무조건 드립니다', False), ('거래조건은 약관을 따릅니다', False),
    ('선착순 100명 한정', True), ('무한정 제공하지 않습니다', False), ('한정식 식사권 증정', False), ('한정판 굿즈', False),
    ('일부 품목 제외', True), ('5만원 이상 구매 시', True),
])
def test_condition_hint_respects_word_boundaries(text, hit):
    assert bool(re.search(W.CONDITION_HINT, text)) is hit


def test_condition_candidates_skip_words_inside_other_words(tmp_path, browser_available):
    page = ('<h1>적립금 이벤트</h1><p>이벤트 기간 내 1인 1회 참여</p><p>타 쿠폰과 중복 사용 불가</p>'
            '<p>회사의 휴업 등 불가피한 경우에는 변경될 수 있습니다</p><p>금리는 신규대출 기준입니다</p>'
            '<p>혜택에는 제공조건 및 한도가 적용됩니다</p><a id="go" href="#">적립금 받기</a>')
    got = [c['text'] for c in _run(tmp_path, page)['x_condition_candidates']]
    assert got == ['이벤트 기간 내 1인 1회 참여', '타 쿠폰과 중복 사용 불가']


def test_image_stats_count_large_content_images_only(tmp_path, browser_available):
    """큰 것만, 내용 영역의 것만 센다. alt 있는 수와 넓이 비율, 배경 이미지 수는 따로. 이미지 내용은 보지 않는다."""
    big = lambda alt, w=600, h=400: f'<img src="{PNG}" {alt} style="display:block;width:{w}px;height:{h}px">'
    page = ('<header><img src="' + PNG + '" alt="로고 큰 그림" style="width:300px;height:120px"></header>'
            '<h1>적립금 이벤트</h1>' + big('alt="혜택 안내"') + big('alt=""') + big('')
            + f'<img src="{PNG}" alt="아이콘" style="width:40px;height:40px">'
            + f'<img src="{PNG}" alt="가는 띠" style="display:block;width:800px;height:30px">'
            + f'<div style="display:none">{big("alt=숨김")}</div>'
            + f'<div style="width:500px;height:300px;background-image:url({PNG})"></div>'
            + '<div style="width:500px;height:300px;background-image:linear-gradient(#fff,#eee)"></div>'
            + '<a id="go" href="page1.html">적립금 받기</a><footer>' + big('alt="꼬리말 배너"') + '</footer>')
    step = '<h2>신청</h2><p>글만 있는 장</p><a id="done" href="#">신청하기</a>'
    f = _run(tmp_path, page, step)
    stats = f['image_stats']
    assert stats['min_px'] == 100
    first, second = stats['pages']
    assert (first['page_index'], first['count'], first['with_alt'], first['background_count']) == (0, 3, 1, 1)
    assert first['area_ratio'] == pytest.approx(3 * 600 * 400 / (1440 * f['page_height_px']), abs=0.002)
    assert second == {'page_index': 1, 'count': 0, 'with_alt': 0, 'area_ratio': 0.0, 'background_count': 0}
    from pipo.report.presentation import image_note
    assert image_note(f) == '이 페이지에는 이미지가 3장 있습니다. 이미지 안에 적힌 글은 읽지 않습니다.'
    first['count'] = 2
    assert image_note(f) is None and image_note({}) is None          # 아주 적거나 기록이 없으면 안내하지 않음
