"""진짜 참여 버튼이 분류에서 떨어지던 경우 (dom-capture-v12). 페이지는 전부 직접 만든 작은 합성 HTML.

1. 글이 없는 버튼·링크의 이름: 요소 안의 글 → aria-label → 안에 든 이미지의 alt → title. 이미지에서 읽은 이름의 글자 크기·색 대비는 못 잰 것
2. inline 링크의 누르는 넓이: 자기 상자(줄 높이)보다 큰 내용을 감싸면 그 내용까지
3. 사이트 공통 영역 안: 참여 낱말만으로는 참여 버튼으로 올리지 않고 후보로 남김. 다음 장으로 가는 버튼은 전과 같이 남김
4. 첫 장의 "앱 설치하고 … 받기": 앱 문구를 뺀 나머지에 참여 낱말이 있으면 참여 버튼. 앱으로 가라는 말뿐이면 전과 같이 app_install
5. 전부터 있던 제외 규칙(더보기, 캐러셀 화살표, 탭, 다른 곳으로 가는 일반 링크)은 이름을 이미지에서 읽어도 그대로
"""
from pathlib import Path

import pytest

from pipo.contracts import PageSource

GIF = 'data:image/gif;base64,R0lGODlhAQABAAAAACw='
HEAD = '<!doctype html><meta charset="utf-8"><style>body{margin:0;font-size:16px;color:#222}</style>'
B = 'display:inline-block;width:160px;height:48px;border:0;font-size:16px;background:#0558e1;color:#fff;'


def _img(alt, w=300, h=80):
    return f'<img alt="{alt}" width="{w}" height="{h}" src="{GIF}">'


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
        p.write_text(HEAD + html, encoding='utf-8')
        sources.append(PageSource('html', str(p)))
    return extract_page(sources, (1440, 900))


def _by_id(facts):
    return {e['element_id']: e for e in facts['elements']}


def _cands(facts):
    return [c['element_id'] for c in facts['x_cta_candidates']]


# ---------------------------------------------------------------- 1. 이름

def test_image_only_button_and_link_are_read_by_alt(tmp_path, browser_available):
    """글자가 이미지 안에만 있는 버튼: alt를 글자로 읽어 참여 버튼이 된다. 글자 크기·색 대비는 못 잰 것으로 둔다."""
    f = _run(tmp_path, f'<h1>겨울 체험 행사</h1><p>안내 글</p>'
                       f'<div><a id="apply" href="javascript:openForm();">{_img("무료체험 신청하기")}</a></div>'
                       f'<form action="https://shop.example.com/code"><input name="code"><button type="button" id="get">{_img("적립금 받기")}</button></form>'
                       f'<div><a id="out" href="https://other.example.com/go" title="새창으로 이동">{_img("번호 받으러 가기")}</a></div>')
    k = _by_id(f)
    assert f['harness_version'] == 'dom-capture-v12'
    for eid, name in (('apply', '무료체험 신청하기'), ('get', '적립금 받기')):
        e = k[eid]
        assert e['kind'] == 'cta' and e['interactive'] and e['text'] == e['label'] == name
        assert e['x_name_source'] == 'img_alt'
        assert e['font_px'] is None and e['contrast'] is None and e['fg'] is None and e['bg'] is None
        assert any('안에 든 이미지의 alt' in x for x in e['evidence'])
    # 이름은 alt가 title보다 먼저. 다른 곳으로 가는 일반 링크는 전과 같이 참여 버튼이 아니고 후보
    assert k['out']['kind'] == 'link' and k['out']['text'] == '번호 받으러 가기' and 'out' in _cands(f)
    assert any('글이 없는 버튼·링크 3개' in w for w in f['warnings'])
    assert not any('참여 버튼을 찾지 못함' in w for w in f['warnings'])


def test_name_order_text_then_aria_label_then_alt_then_title(tmp_path, browser_available):
    f = _run(tmp_path, f'<h1>행사</h1>'
                       f'<button id="text" title="쿠폰 받기" aria-label="무시" style="{B}">참여하기</button>'
                       f'<button id="aria" aria-label="행사 신청하기" title="무시">{_img("그림 설명")}</button>'
                       f'<button id="alt" title="무시">{_img("쿠폰 받기")}</button>'
                       f'<button id="title" title="응모하기"><svg width="40" height="40"></svg></button>'
                       f'<button id="none"><svg width="40" height="40"></svg></button>')
    k = _by_id(f)
    assert k['text']['text'] == '참여하기' and 'x_name_source' not in k['text'] and k['text']['font_px'] == 16
    assert k['aria']['text'] == '행사 신청하기' and 'x_name_source' not in k['aria']      # aria-label은 전부터 읽음: 값 그대로
    assert k['alt']['text'] == '쿠폰 받기' and k['alt']['x_name_source'] == 'img_alt'
    assert k['title']['text'] == '응모하기' and k['title']['x_name_source'] == 'title' and k['title']['font_px'] is None
    assert all(k[i]['kind'] == 'cta' for i in ('text', 'aria', 'alt', 'title'))
    assert 'none' not in k                                                                 # 이름이 없으면 전처럼 내지 않음


# ---------------------------------------------------------------- 2. 누르는 넓이

def test_inline_link_box_covers_its_content(tmp_path, browser_available):
    """inline 링크는 자기 상자가 줄 높이뿐: 큰 이미지·블록을 감싸면 그 내용까지가 누르는 넓이. 글만 든 링크는 전과 같음."""
    f = _run(tmp_path, f'<h1>행사</h1><div><a id="pic" href="javascript:go();">{_img("참여하기", 500, 120)}</a></div>'
                       f'<div><a id="block" href="javascript:go();"><span style="display:block;width:400px;height:90px">쿠폰 받기</span></a></div>'
                       f'<p><a id="word" href="javascript:go();">이벤트 응모하기</a></p>'
                       f'<div><a id="far" href="javascript:go();">신청하기<span style="position:absolute;left:900px;top:700px;width:50px;height:50px">N</span></a></div>')
    k = _by_id(f)
    assert k['pic']['bbox'][2] == 500 and 120 <= k['pic']['bbox'][3] <= 130
    assert k['block']['bbox'][3] == 90                                # 블록을 감싼 inline 링크는 브라우저가 이미 블록까지 돌려줌
    assert any('누르는 넓이' in x for x in k['pic']['evidence'])
    assert k['pic']['x_capture']['bbox'] == k['pic']['bbox']          # 요소 캡처도 같은 상자로 오림
    assert k['word']['bbox'][3] < 30 and not any('누르는 넓이' in x for x in k['word']['evidence'])
    assert k['far']['bbox'][3] < 30 and k['far']['bbox'][2] < 200     # 따로 띄운 자식은 넣지 않음


# ---------------------------------------------------------------- 3. 사이트 공통 영역

def test_menu_words_in_header_are_candidates_not_cta(tmp_path, browser_available):
    """머리말 메뉴의 '주문·가입' 같은 낱말만으로는 참여 버튼이 되지 않는다. 요소는 남고 후보가 된다. 본문의 버튼은 그대로."""
    f = _run(tmp_path, f'<header><a id="join" href="javascript:void(0)">로그인/회원가입</a><a id="orders" href="javascript:void(0)">주문 내역</a>'
                       f'<button id="order">주문하기</button><button id="menu">전체 메뉴</button></header>'
                       f'<main><h1>겨울 행사</h1><button id="go" style="{B}">쿠폰 받기</button></main>'
                       f'<footer><button id="sub">소식 구독</button></footer>')
    k = _by_id(f)
    assert k['go']['kind'] == 'cta'
    assert [e['element_id'] for e in f['elements'] if e['kind'] == 'cta'] == ['go']
    assert k['join']['kind'] == 'link' and k['orders']['kind'] == 'link' and k['order']['kind'] == 'button' and k['sub']['kind'] == 'button'
    for eid in ('join', 'orders', 'order', 'sub'):
        assert k[eid]['interactive'] is False and eid in _cands(f)
        assert any('참여 낱말만으로는' in x for x in k[eid]['evidence'])
    assert 'menu' not in k                                             # 낱말이 없는 메뉴는 전처럼 뺌
    assert any('후보로 남김' in w and '4개' in w for w in f['warnings'])


def test_header_button_to_next_page_is_still_cta(tmp_path, browser_available):
    """머리말 안이라도 다음 장으로 가는 버튼, 그 자리에서 제출하는 버튼은 전과 같이 참여 버튼."""
    f = _run(tmp_path, '<header><a id="top" href="page1.html">책자 주문하기</a><a id="my" href="javascript:void(0)">주문 조회</a>'
                       '<form><input name="mail" required><button id="send">구독 신청</button></form></header><main><h1>책자</h1><p>안내</p></main>',
             '<form id="order"><input name="qty" required><button id="done">주문 접수</button></form>')
    k = _by_id(f)
    assert k['top']['kind'] == 'cta' and k['top']['destination'] == 'funnel_step_1'
    assert k['send']['kind'] == 'cta' and k['send']['destination'] == 'in_place'
    assert k['my']['kind'] == 'link' and 'my' in _cands(f)


# ---------------------------------------------------------------- 4. 앱 문구와 참여 낱말

def test_app_phrase_with_participation_word():
    from pipo.harness import _button_kind
    for lab in ('앱 설치하고 쿠폰 받기', '앱에서 쿠폰 받기', '앱 다운로드하고 응모하기'):
        kind, why = _button_kind({'text': lab}, 'unknown', 0)
        assert kind == 'cta' and '앱 설치·앱 이동 문구도 있음' in why, lab
        assert _button_kind({'text': lab}, 'unknown', 1)[0] == 'app_install', lab      # 뒤 단계는 전과 같음
    for lab in ('앱 설치', '앱 설치하기', '앱 다운로드', '앱 다운받기', '앱 다운로드 받기', '앱에서 받기', '앱에서 열기', '앱으로 보기', 'App Download'):
        assert _button_kind({'text': lab}, 'unknown', 0)[0] == 'app_install', lab


def test_app_install_reward_button_is_cta_on_landing(tmp_path, browser_available):
    f = _run(tmp_path, f'<h1>신규 혜택</h1><button id="app" style="{B}">앱 설치하고 적립금 받기</button>'
                       f'<button id="banner" style="{B}">앱에서 열기</button>')
    k = _by_id(f)
    assert k['app']['kind'] == 'cta' and k['app']['interactive']
    assert k['banner']['kind'] == 'app_install'


# ---------------------------------------------------------------- 5. 전부터 있던 제외 규칙

def test_old_exclusions_hold_for_image_named_buttons(tmp_path, browser_available):
    """더보기·닫기, 캐러셀 화살표, 탭, 펼치기는 이름을 이미지 alt에서 읽어도 참여 버튼이 아니다. 낱말이 없는 이미지 버튼도 아니다."""
    f = _run(tmp_path, f'<h1>행사</h1><button id="go" style="{B}">참여하기</button>'
                       f'<button id="more">{_img("더보기", 60, 30)}</button><button id="close">{_img("닫기", 30, 30)}</button>'
                       f'<section aria-roledescription="carousel" aria-label="혜택"><button type="button" id="prev">{_img("이전 혜택 받기", 40, 40)}</button>'
                       f'<div aria-roledescription="slide"><p>첫 번째 혜택</p></div><button type="button" id="next">{_img("다음 혜택 받기", 40, 40)}</button></section>'
                       f'<div role="tablist"><button role="tab" id="tab" aria-selected="true">{_img("혜택 신청 안내", 120, 40)}</button></div>'
                       f'<button id="fold" aria-expanded="false">{_img("참여 방법 펼쳐 보기", 120, 40)}</button>'
                       f'<button id="logo">{_img("회사 로고", 120, 40)}</button>'
                       f'<a id="ext" href="https://shop.example.com/apply" style="{B}">행사 신청하기</a>')
    k = _by_id(f)
    assert [e['element_id'] for e in f['elements'] if e['kind'] == 'cta'] == ['go']
    for eid in ('more', 'close', 'prev', 'next', 'tab', 'fold', 'logo'):
        assert k[eid]['kind'] == 'button', eid
    assert k['ext']['kind'] == 'link' and 'ext' in _cands(f)          # 다른 곳으로 가는 일반 링크: 낱말이 있어도 후보까지만
    assert not {'more', 'close', 'tab', 'fold'} & set(_cands(f))
