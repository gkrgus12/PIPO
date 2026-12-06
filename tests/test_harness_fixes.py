"""실제 페이지에서 찾은 하네스 문제(2026-12-03)의 재현 시험. 페이지는 전부 직접 만든 작은 합성 HTML."""
import re
from pathlib import Path

import pytest

from pipo import harness_words as W
from pipo.contracts import PageSource


@pytest.fixture(scope='module')
def browser_available():
    pw = pytest.importorskip('playwright.sync_api')
    with pw.sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():
            pytest.skip('Chromium runtime not installed')


def _run(tmp_path, *pages, viewport=(1440, 900)):
    from pipo.harness import extract_page
    sources = []
    for i, html in enumerate(pages):
        p = tmp_path / f'page{i}.html'
        p.write_text('<!doctype html><meta charset="utf-8">' + html, encoding='utf-8')
        sources.append(PageSource('html', str(p)))
    return extract_page(sources, viewport)


def _by_id(facts):
    return {e['element_id']: e for e in facts['elements']}


# ---------------------------------------------------------------- B01 참여 버튼 문구

UI_SAMPLES = ('더보기', '더 보기', '전체 보기', '전체보기', '자세히 보기', '자세히', '펼쳐 보기', '펼치기', '접기', '닫기',
              '공유하기', '링크 복사', '맨 위로', '검색', '정렬', '필터')


def test_b01_added_words_do_not_collide_with_ui_labels():
    """좁게 넣은 낱말(보러 가기·혜택 보기)이 화면 조작 라벨을 참여 버튼으로 만들지 않음."""
    from pipo.harness import _button_kind
    for lab in ('쿠폰 보러 가기', '카드 혜택 보기', '혜택보기'):
        assert re.search(W.CTA_VERBS, lab), lab
        assert _button_kind({'text': lab}, 'unknown', 0)[0] == 'cta', lab
    for lab in UI_SAMPLES:
        assert re.fullmatch(W.UI_LABELS, lab, re.I), lab
        assert not re.search(W.CTA_VERBS, lab), lab
        assert _button_kind({'text': lab}, 'unknown', 0)[0] == 'button', lab
    assert not re.search(W.CTA_VERBS, '보기')
    for lab in ('혜택 더보기', '혜택 자세히 보기', '상품 전체 보기', '후기 보기', '크게 보기'):
        assert not re.search(W.CTA_VERBS, lab), lab


def test_b01_benefit_view_button_is_cta(tmp_path, browser_available):
    f = _run(tmp_path, '<h1>통신비 할인 카드</h1><button id="go">카드 혜택 보기</button>'
                       '<button id="more">더보기</button><button id="all">전체 보기</button>')
    k = _by_id(f)
    assert k['go']['kind'] == 'cta' and k['go']['interactive']
    assert any('참여 동사' in x for x in k['go']['evidence'])
    assert k['more']['kind'] == 'button' and k['all']['kind'] == 'button'
    assert f['x_cta_candidates'] == [] and not any('참여 버튼을 찾지 못함' in w for w in f['warnings'])


def test_b01_no_cta_leaves_warning_and_candidates(tmp_path, browser_available):
    """낱말로 못 잡으면 경고 + 후보 목록. 후보는 참여 CTA로 올리지 않음. 화면 조작 라벨·탭은 후보 아님."""
    f = _run(tmp_path, """<style>.bar{position:fixed;left:0;right:0;bottom:0}</style><h1>겨울 행사</h1>
      <a id="out" href="https://shop.example.com/winter">행사장 둘러보기</a>
      <button id="plain">브랜드 이야기</button><button id="share">공유하기</button>
      <button id="tab" role="tab">행사 안내</button>
      <div class="bar"><button id="fixed">지금 구경하기</button><button id="close">닫기</button></div>""")
    k = _by_id(f)
    assert not any(e['kind'] == 'cta' for e in f['elements'])
    assert any('참여 버튼을 찾지 못함' in w for w in f['warnings'])
    cand = f['x_cta_candidates']
    assert [c['element_id'] for c in cand] == ['fixed', 'out']      # 고정 요소 먼저
    assert cand[0]['sticky'] and cand[0]['label'] == '지금 구경하기' and cand[1]['destination'] == 'external'
    assert k['fixed']['kind'] == 'button' and k['out']['kind'] == 'link'


# ---------------------------------------------------------------- B22 머리말 안의 참여 버튼

def test_b22_header_cta_kept_with_same_destination_duplicate(tmp_path, browser_available):
    """머리말과 맨 아래에 같은 도착지 버튼: 둘 다 참여 CTA. 머리말의 다른 메뉴는 남기지 않음."""
    f = _run(tmp_path, """<style>body{margin:0}header{position:fixed;top:0;left:0;right:0;height:60px}
      main{padding-top:60px}p{height:1500px}</style>
      <header><a id="logo" href="https://shop.example.com/">책방</a><a id="login" href="https://shop.example.com/login">로그인</a>
        <button id="menu">전체 메뉴</button><a id="top" href="page1.html">책자 주문하기</a></header>
      <main><h1>소량 책자 인쇄</h1><p>안내</p><a id="bottom" href="page1.html">책자 주문하기</a></main>
      <footer><a id="terms" href="https://shop.example.com/terms">이용약관</a></footer>""",
             '<form id="order"><input name="qty" required><button id="send">주문 접수</button></form>')
    k = _by_id(f)
    assert k['top']['kind'] == 'cta' and k['bottom']['kind'] == 'cta'
    assert k['top']['destination'] == k['bottom']['destination'] == 'funnel_step_1'
    assert k['top']['bbox'][1] < 60 < k['bottom']['bbox'][1] and k['top']['sticky']
    assert any('사이트 공통 영역(header)' in x for x in k['top']['evidence'])
    assert not {'logo', 'login', 'menu', 'terms'} & set(k)


# ---------------------------------------------------------------- B18 사이트 공통 요소

def test_b18_landmarks_and_fixed_widget_are_not_step_elements(tmp_path, browser_available):
    """header·nav·footer·aside·ARIA 역할·화면 고정 작은 위젯 안의 요소는 빼고 개수를 경고에 남김. 폭 전체 고정 막대는 남김."""
    step = """<style>body{margin:0}.chat{position:fixed;right:20px;bottom:20px;width:64px;height:64px}
      .bar{position:fixed;left:0;right:0;bottom:0;height:70px}</style>
      <header><button id="mymenu">내 메뉴</button><a id="login" href="https://shop.example.com/login">로그인</a></header>
      <div role="navigation"><a id="gnb" href="https://shop.example.com/all">전체 상품</a></div>
      <main><h1>주문서</h1><p id="guide">받는 분 정보를 적어 주세요</p>
        <form id="order"><input name="name" required><button id="send">주문 접수</button></form></main>
      <aside><button id="top">페이지 상단으로 이동</button><p id="sidecopy">추천 상품</p></aside>
      <div class="chat"><button id="chat" aria-label="Toggle chat widget">💬</button></div>
      <div class="bar"><button id="pay">결제하기</button></div>
      <footer><p id="corp">(주)책방 사업자등록번호 000-00-00000</p><button id="family">패밀리사이트</button></footer>"""
    f = _run(tmp_path, '<h1>행사</h1><a id="go" href="page1.html">주문하기</a>', step)
    ids = set(_by_id(f))
    assert {'p1_guide', 'p1_order', 'p1_send', 'p1_pay'} <= ids
    assert not {'p1_mymenu', 'p1_login', 'p1_gnb', 'p1_top', 'p1_sidecopy', 'p1_chat', 'p1_corp', 'p1_family'} & ids
    assert any('사이트 공통 요소 8개' in w for w in f['warnings'])
    assert [e['order_idx'] for e in f['elements']] == list(range(len(f['elements'])))


def test_b18_template_repeated_across_steps_is_dropped(tmp_path, browser_available):
    """태그·역할 신호가 없는 div 머리말·꼬리말: 뒤 단계 2장 이상에 같은 글로 반복되면 뺌.
    폼 안 요소(다음으로)와 참여 낱말 버튼은 반복돼도 남김. 첫 장과 겹치는 글은 건드리지 않음."""
    def step(title, body):
        return f"""<div><button class="u">카드관리</button><a href="javascript:void(0)">회원가입 안내</a></div>
          <h1>{title}</h1><p>계약 전 약관을 확인하세요</p>{body}
          <div><p>고객센터 0000-0000</p><button>패밀리사이트</button><button>신청 내역 조회</button></div>"""
    f = _run(tmp_path,
             '<h1>통신비 할인</h1><p>계약 전 약관을 확인하세요</p><button id="go">카드 혜택 보기</button>',
             step('카드 선택', '<form id="f1"><input name="brand" required><button type="button">다음으로</button></form>'),
             step('본인 확인', '<form id="f2"><input name="phone" type="tel" required><button type="button">다음으로</button></form>'))
    texts = [(e.get('step_no') or 0, e['kind'], e.get('text')) for e in f['elements']]
    for gone in ('카드관리', '회원가입 안내', '고객센터 0000-0000', '패밀리사이트'):
        assert not any(t == gone for _, _, t in texts), gone
    assert sum(t == '다음으로' and k == 'cta' for _, k, t in texts) == 2          # 폼 안
    # '신청 내역 조회'는 넘기는 버튼이 아님(조회): 뒤 단계 참여 버튼에서 빠지고, 여러 장에 반복되므로 공통 요소로 빠짐
    assert not any(t == '신청 내역 조회' for _, _, t in texts)
    assert (0, 'text', '계약 전 약관을 확인하세요') in texts                      # 첫 장은 그대로
    assert (1, 'hero', '카드 선택') in texts and (2, 'hero', '본인 확인') in texts
    assert any('여러 장에 같은 글로 반복 12개' in w for w in f['warnings'])       # '신청 내역 조회' 2개 포함


def test_b18_single_step_has_no_repetition_signal(tmp_path, browser_available):
    """뒤 단계가 1장이면 반복을 알 수 없으므로 빼지 않음(추측하지 않음)."""
    f = _run(tmp_path, '<h1>행사</h1><a id="go" href="page1.html">참여하기</a>',
             '<div><button id="menu">카드관리</button></div><form id="f"><input name="a" required></form>')
    assert 'p1_menu' in _by_id(f)


def test_b18_share_tools_are_ui_buttons_except_invite_bundle():
    from pipo.harness import _button_kind
    for lab in ('facebook으로 공유하기', '페이지 공유하기', '페이지 URL 복사하기', '추천카드 TOP5 차트 펼치기',
                '프로모션 숨기기', '페이지 상단으로 이동'):
        assert _button_kind({'text': lab}, 'unknown', 1)[0] == 'button', lab
    assert _button_kind({'text': '메신저로 공유하기'}, 'unknown', 1, False, True)[0] == 'cta'
    assert _button_kind({'text': '초대 링크 복사'}, 'unknown', 1, False, True)[0] == 'cta'    # 친구 초대 묶음의 뒤 단계
    assert _button_kind({'text': '초대 링크 복사'}, 'unknown', 1)[0] == 'button'               # 그 밖에는 넘기는 버튼이 아님
    # 뒤 단계: 폼 제출·진행 낱말·다음 장 목적지가 없는 버튼은 참여 버튼이 아님 (그 장에 참여 버튼이 하나도 없으면 하네스가 되돌림)
    assert _button_kind({'text': '선물 상자 열기'}, 'unknown', 1)[0] == 'button'


# ---------------------------------------------------------------- B20 CSS 안의 @import 누락

def _css_page(tmp_path, head):
    from pipo.harness import extract_page
    assets = tmp_path / 'sample_files'
    assets.mkdir()
    (assets / 'common.css').write_text("@import url('../../assets/fonts/Missing/Missing.css');\n#join{font-size:24px}",
                                       encoding='utf-8')
    html = tmp_path / 'sample.html'
    html.write_text(f'<!doctype html><meta charset="utf-8">{head}<button id="join">참여하기</button>', encoding='utf-8')
    return lambda: extract_page([PageSource('html', str(html))])


def test_b20_missing_import_inside_css_warns_and_continues(tmp_path, browser_available):
    f = _css_page(tmp_path, '<link rel="stylesheet" href="sample_files/common.css">')()
    assert _by_id(f)['join']['font_px'] == 24            # 직접 부른 CSS는 적용됨
    w = [x for x in f['warnings'] if '@import' in x]
    assert len(w) == 1 and 'Missing.css' in w[0] and w[0].startswith('1번째 장')


def test_b20_missing_direct_stylesheet_still_refuses(tmp_path, browser_available):
    for head in ('<link rel="stylesheet" href="sample_files/common.css"><link rel="stylesheet" href="sample_files/gone.css">',
                 '<style>@import url("sample_files/gone.css");</style>'):
        d = tmp_path / str(len(head))
        d.mkdir()
        with pytest.raises(ValueError, match='CSS 스타일시트'):
            _css_page(d, head)()


# ---------------------------------------------------------------- B16 스크롤 등장 요소의 캡처

def _page_image(facts, index=0):
    import base64
    import io
    from PIL import Image
    data = facts['x_capture']['pages'][index]['image'].split(',')[1]
    return Image.open(io.BytesIO(base64.b64decode(data))).convert('RGB')


def _brightest(image, bbox):
    x, y, w, h = bbox
    return max(hi for _, hi in image.crop((int(x), int(y), int(x + w), int(y + h))).getextrema())


REVEAL_PAGE = """<style>body{margin:0;background:#000}p{margin:0;height:60px;font-size:40px;color:#fff}
  .wrap{opacity:0;transition:opacity .6s}
  .rv{opacity:0;transform:translateY(80px);transition:opacity .6s,transform .6s}</style>
  <p id="top">보이는 글</p><div class="wrap"><p id="inner">감싼 요소가 투명한 글</p></div>
  <p id="note" class="rv">유의사항 글</p><div style="height:300px"></div>"""


def test_b16_reveal_elements_are_visible_in_capture_only(tmp_path, browser_available):
    """스크롤 등장 요소: 캡처에서는 보이게 찍힘. 측정한 bbox(연출 이동 포함)와 등장 요소 표시는 그대로."""
    f = _run(tmp_path, REVEAL_PAGE)
    k = _by_id(f)
    image = _page_image(f)
    for i in ('note', 'inner'):
        assert any('스크롤 등장' in x for x in k[i]['evidence']), i
        assert _brightest(image, k[i]['x_capture']['bbox']) > 200, i          # 흰 글이 찍힘
    assert k['note']['bbox'][1] == 200 and k['note']['x_capture']['bbox'][1] == 120   # 사실 = 이동한 자리, 캡처 = 제자리
    assert k['top']['bbox'] == k['top']['x_capture']['bbox']
    assert any('스크롤 등장 요소 2개' in w for w in f['warnings'])


# ---------------------------------------------------------------- B17 화면 고정 요소의 캡처

def test_b17_fixed_bar_hidden_in_full_capture_but_kept_as_element_capture(tmp_path, browser_available):
    """position:fixed 막대: 전체 캡처의 첫 화면 바닥 자리에 찍히지 않음. 요소 사실과 요소별 캡처는 남음.
    position:sticky 머리 줄은 본문 제자리에 그대로 찍힘."""
    f = _run(tmp_path, """<style>body{margin:0;background:#fff}
      .tabs{position:sticky;top:0;height:40px;background:#00f}
      .bar{position:fixed;left:0;right:0;bottom:0;height:80px;background:#f00;transition:opacity .3s}
      .bar button{width:100%;height:80px;background:#f00;color:#fff;border:0;font-size:24px}</style>
      <h1 style="height:100px;margin:0">행사</h1><div class="tabs"><a id="tab" href="#a">혜택 안내</a></div>
      <p style="height:1500px;margin:0">본문</p>
      <div class="bar"><button id="go">참여하기</button></div>""", viewport=(800, 600))
    k = _by_id(f)
    image = _page_image(f)
    assert image.height > 1600
    assert image.getpixel((400, 560)) == (255, 255, 255)            # 첫 화면 바닥 자리: 빨간 막대가 없음
    assert image.getpixel((700, 120)) == (0, 0, 255)                # 끈끈이 줄은 제자리(y 100~140)
    go = k['go']
    assert go['kind'] == 'cta' and go['sticky'] and go['bbox'][1] == 520     # 사실은 그대로
    assert go['x_capture']['fixed'] is True and go['x_capture']['bbox'] == go['bbox']
    import base64
    import io
    from PIL import Image
    crop = Image.open(io.BytesIO(base64.b64decode(go['x_capture']['image'].split(',')[1]))).convert('RGB')
    assert crop.size == (800, 80) and crop.getpixel((5, 5)) == (255, 0, 0)   # 요소별 캡처에는 막대가 찍힘
    assert 'fixed' not in k['tab']['x_capture']
    assert f['x_capture']['pages'][0]['fixed_hidden'] == 1
    assert any('화면 고정 요소 1개' in w for w in f['warnings'])


# ---------------------------------------------------------------- B08 늦게 불러오는 이미지

GIF_1PX = 'data:image/gif;base64,R0lGODlhAQABAAAAACwAAAAAAQABAAA='


def _lazy_page(tmp_path, body):
    from PIL import Image
    from pipo.harness import extract_page
    files = tmp_path / 'page_files'
    files.mkdir()
    Image.new('RGB', (100, 200), (0, 128, 0)).save(files / 'real.png')
    Image.new('RGB', (100, 200), (0, 128, 0)).save(files / 'real.webp')
    html = tmp_path / 'page.html'
    html.write_text('<!doctype html><meta charset="utf-8"><style>body{margin:0}img{display:block}p{margin:0}</style>' + body,
                    encoding='utf-8')
    return extract_page([PageSource('html', str(html))])


def test_b08_lazy_markers_load_saved_files_before_measuring(tmp_path, browser_available):
    """data-src류가 저장본 안의 파일을 가리키면 바로 불러와 자리(높이)가 잡힘. loading=lazy·webp도 불러옴."""
    f = _lazy_page(tmp_path, f"""<img id="a" src="{GIF_1PX}" data-src="page_files/real.png" alt="">
      <img id="b" data-original="./page_files/real.png" alt=""><img id="c" src="page_files/real.webp" loading="lazy" alt="">
      <p id="after">아래 글</p>""")
    k = _by_id(f)
    assert [k[i]['bbox'][3] for i in ('a', 'b', 'c')] == [200, 200, 200]
    assert k['after']['bbox'][1] == 600
    assert any('늦게 불러오는 이미지 2개' in w for w in f['warnings'])
    assert not any('불러오지 못했습니다' in w for w in f['warnings'])


def test_b08_remote_or_missing_lazy_source_is_left_alone(tmp_path, browser_available):
    """외부 주소·저장본에 없는 파일은 src로 옮기지 않음(새 외부 요청 없음). 이미 src가 있으면 그대로."""
    from pipo.harness import _eager_images
    html = (f'<img id="r" src="{GIF_1PX}" data-src="https://cdn.example.com/a.png">'
            '<img id="m" data-src="page_files/none.png"><img id="k" src="page_files/real.png" data-src="page_files/other.png">'
            '<img id="up" data-src="../outside.png">')
    (tmp_path / 'page_files').mkdir()
    (tmp_path / 'page_files' / 'real.png').write_bytes(b'x')
    (tmp_path / 'page_files' / 'other.png').write_bytes(b'x')
    (tmp_path.parent / 'outside.png').write_bytes(b'x')
    out, moved = _eager_images(html, tmp_path)
    assert (out, moved) == (html, 0)
    out, moved = _eager_images('<IMG data-lazy=page_files/real.png loading=lazy width=10>', tmp_path)
    assert moved == 1 and out == '<IMG src="page_files/real.png" data-lazy=page_files/real.png loading="eager" width=10>'


def test_b08_width_height_attributes_keep_the_slot_of_a_missing_image(tmp_path, browser_available):
    """이미지 파일이 없어도 width/height 속성이 있으면 자리가 유지돼 아래 요소 위치가 같음. 속성이 없으면 자리가 줄어듦."""
    f = _lazy_page(tmp_path, """<img id="sized" src="page_files/gone.png" width="300" height="150" alt="">
      <p id="mid">가운데 글</p><img id="bare" src="page_files/gone2.png" alt=""><p id="after">아래 글</p>""")
    k = _by_id(f)
    assert k['sized']['bbox'][2:] == [300, 150] and k['mid']['bbox'][1] == 150
    assert 'bare' not in k and k['after']['bbox'][1] == k['mid']['bbox'][1] + k['mid']['bbox'][3]
    assert any('이미지 2개를 불러오지 못했습니다' in w for w in f['warnings'])
