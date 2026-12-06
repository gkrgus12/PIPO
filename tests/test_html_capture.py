from pathlib import Path
import base64
import pytest
from pipo.contracts import PageSource


@pytest.fixture(scope='module')
def browser_available():
    pw=pytest.importorskip('playwright.sync_api')
    with pw.sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():pytest.skip('Chromium runtime not installed')


def test_real_capture_dom_and_form_are_connected(tmp_path,browser_available):
    from pipo.harness import extract_page
    html='''<!doctype html><meta charset="utf-8"><title>캡처 시험</title>
    <style>body{margin:0;background:white;color:black}h1{height:100px}button{height:50px;background:black;color:white}</style>
    <h1>5,000원 할인</h1><p>신규 고객 대상</p><form id="signup"><input name="phone" type="tel" required>
    <button id="join">참여하기</button></form><script>document.title='실행되면 안 됨'</script>'''
    p=tmp_path/'index.html';p.write_text(html,encoding='utf-8')
    f=extract_page([PageSource('html',str(p))])
    assert f['x_title']=='캡처 시험'
    assert f['x_capture']['pages'][0]['image'].startswith('data:image/png;base64,')
    assert base64.b64decode(f['x_capture']['pages'][0]['image'].split(',')[1]).startswith(b'\x89PNG')
    form=next(x for x in f['elements'] if x['element_id']=='signup')
    button=next(x for x in f['elements'] if x['element_id']=='join')
    assert form['fields'][0]['required'] and form['fields'][0]['sensitive']
    assert button['kind']=='cta' and button['x_capture']['image']
    assert next(x for x in f['elements'] if x['kind']=='hero')['benefit']['amount_krw']==5000
    assert all('grade' not in x for x in f['elements'])


def test_html_sources_preserve_funnel_link_facts(tmp_path,browser_available):
    from pipo.harness import extract_page
    a=tmp_path/'landing.html';b=tmp_path/'step.html'
    a.write_text('<a id="next" href="step.html">가입하기</a><a id="outside" href="https://example.com/step.html">외부 링크</a>',encoding='utf-8')
    b.write_text('<form id="details"><input name="email" type="email" required></form>',encoding='utf-8')
    f=extract_page([PageSource('html',str(a)),PageSource('html',str(b))])
    assert f['elements'][0]['destination']=='funnel_step_1'
    assert any(e['phase']=='funnel' and e['step_no']==1 for e in f['elements'])
    assert len(f['x_capture']['pages'])==2
    assert next(e for e in f['elements'] if e['element_id']=='outside')['destination']=='external'


def test_purchase_threshold_is_not_extracted_as_reward():
    from pipo.harness import _benefit
    assert _benefit('3만원 이상 구매 시 5천원 할인')['amount_krw']==5000
    assert _benefit('가격 3만원') is None


def test_local_styles_are_loaded_and_hidden_content_is_excluded(tmp_path,browser_available):
    from pipo.harness import extract_page
    assets=tmp_path/'sample_files';assets.mkdir()
    (assets/'layout.css').write_text('.hidden{display:none}#join{font-size:24px}',encoding='utf-8')
    html=tmp_path/'sample.html'
    html.write_text('<link rel="stylesheet" href="sample_files/layout.css"><p class="hidden" id="hidden">보이지 않는 안내</p><button id="join">참여하기</button>',encoding='utf-8')
    result=extract_page([PageSource('html',str(html))])
    assert result['x_capture']['resources_verified']
    assert 'hidden' not in {e['element_id'] for e in result['elements']}
    assert next(e for e in result['elements'] if e['element_id']=='join')['font_px']==24


def test_missing_stylesheet_refuses_instead_of_analyzing_broken_layout(tmp_path,browser_available):
    from pipo.harness import extract_page
    html=tmp_path/'broken.html'
    html.write_text('<link rel="stylesheet" href="missing.css"><button>참여하기</button>',encoding='utf-8')
    with pytest.raises(ValueError,match='CSS 스타일시트'):
        extract_page([PageSource('html',str(html))])


def test_scroll_reveal_kept_hidden_and_offscreen_dropped(tmp_path,browser_available):
    """초기 투명 + 투명도 전환 = 스크롤 등장 요소(포함), 전환 없는 투명·화면 밖 링크 = 제외."""
    from pipo.harness import extract_page
    html='''<!doctype html><meta charset="utf-8"><style>
    .rv{opacity:0;transition:opacity .9s}.gone{opacity:0}.skip{position:absolute;top:-60px}
    p{height:40px}</style>
    <a class="skip" href="#main">본문 바로가기</a><p>안내 문구</p>
    <a id="order" class="rv" href="next.html">주문하기</a><a id="ghost" class="gone" href="x.html">숨은 링크</a>'''
    p=tmp_path/'index.html';p.write_text(html,encoding='utf-8')
    f=extract_page([PageSource('html',str(p))])
    ids={e['element_id'] for e in f['elements']}
    assert 'order' in ids and 'ghost' not in ids
    assert not any((e.get('text') or '')=='본문 바로가기' for e in f['elements'])
    order=next(e for e in f['elements'] if e['element_id']=='order')
    assert any('스크롤 등장' in x for x in order['evidence'])
    assert any('스크롤 등장 요소 1개' in w for w in f['warnings'])


def test_saved_page_original_url_links_funnel(tmp_path,browser_available):
    """브라우저 저장 HTML: 절대 주소 링크를 다음 장의 저장 원본 주소(주석·og:url)와 맞춤."""
    from pipo.harness import extract_page
    a=tmp_path/'landing.html';b=tmp_path/'order.html'
    a.write_text('<!DOCTYPE html>\n<!-- saved from url=(0040)https://shop.example.com/event/?utm_source=x -->\n'
                 '<html><a id="go" href="https://shop.example.com/order?id=7">주문</a>'
                 '<a id="self" href="https://shop.example.com/event/#benefit">혜택 보기</a>'
                 '<a id="other" href="https://shop.example.com/order?id=8">다른 상품</a></html>',encoding='utf-8')
    b.write_text('<html><head><meta property="og:url" content="https://shop.example.com/order?id=7"></head>'
                 '<body><form id="f"><input name="qty" required></form></body></html>',encoding='utf-8')
    f=extract_page([PageSource('html',str(a)),PageSource('html',str(b))])
    d={e['element_id']:e['destination'] for e in f['elements']}
    assert d['go']=='funnel_step_1' and d['self']=='same_page' and d['other']=='external'


def test_deadline_needs_date_or_explicit_countdown():
    from pipo.harness import _urgency
    assert _urgency('본 이벤트는 2026.12.1(화) ~ 12.31(목)까지 진행') == 'deadline'
    assert _urgency('12월 31일 마감') == 'deadline'
    assert _urgency('D-3 마감') == 'deadline'
    assert _urgency('소량부터 대량까지 필요한 수량만큼') == 'none'
    assert _urgency('1회 11:00 접수 마감 14:00 출고') == 'none'
    assert _urgency('선착순 100명 한정') == 'limited_qty'


def test_plain_links_are_not_participation_ctas(tmp_path,browser_available):
    """다음 장으로 이어지지 않는 일반 링크는 link. 다음 장 링크·button은 cta."""
    from pipo.harness import extract_page
    a=tmp_path/'landing.html';b=tmp_path/'step.html'
    a.write_text('<a id="next" href="step.html">참여하기</a><a id="faq" href="https://example.com/faq">FAQ</a>'
                 '<a id="js" href="javascript:void(0)">쿠폰 받기</a>',encoding='utf-8')
    b.write_text('<a id="home" href="step.html">처음으로</a><a id="terms" href="/terms">이용약관</a>'
                 '<button id="send">제출</button>',encoding='utf-8')
    f=extract_page([PageSource('html',str(a)),PageSource('html',str(b))])
    k={e['element_id']:(e['kind'],e['destination']) for e in f['elements']}
    assert k['next']==('cta','funnel_step_1') and k['faq'][0]=='link' and k['js']==('cta','unknown')
    assert k['p1_home'][0]=='link' and k['p1_terms'][0]=='link' and k['p1_send'][0]=='cta'


def test_contrast_unknown_over_images(tmp_path,browser_available):
    """배경 이미지·이미지 위의 글은 대비를 재지 않음(null). 단색 배경 위의 글은 잼."""
    from pipo.harness import extract_page
    html='''<!doctype html><meta charset="utf-8"><style>body{margin:0;background:#fff}
    .hero{position:relative;height:200px}.hero img{position:absolute;inset:0;width:100%;height:200px}
    .hero p{position:relative;color:#fff;margin:0;padding:20px}
    .bgi{background-image:linear-gradient(#000,#333);color:#fff}.plain{color:#000}</style>
    <div class="hero"><img src="x.png" alt=""><p id="over">이미지 위 글</p></div>
    <div class="bgi"><p id="grad">그라데이션 위 글</p></div><p id="plain" class="plain">흰 배경 검은 글</p>'''
    p=tmp_path/'index.html';p.write_text(html,encoding='utf-8')
    f=extract_page([PageSource('html',str(p))])
    c={e['element_id']:e['contrast'] for e in f['elements']}
    assert c['over'] is None and c['grad'] is None and c['plain']==21


def test_tabs_filters_share_are_buttons_not_ctas(tmp_path,browser_available):
    """탭·펼치기·필터 줄·공유는 button(조작 아님). 참여 동사 라벨·폼 제출·다음 장 링크는 cta."""
    from pipo.harness import extract_page
    html='''<!doctype html><meta charset="utf-8">
    <div role="tablist"><button id="t1" role="tab">혜택 1</button><button id="t2" role="tab">혜택 2</button></div>
    <button id="more" aria-expanded="false">유의 사항</button><button id="share">공유하기</button>
    <div><button class="f">전체</button><button class="f">헤라</button><button class="f">삐아</button></div>
    <button id="what">브랜드 이야기</button><button id="join">응모하기</button>
    <a id="dl" href="javascript:void(0)">쿠폰 다운로드</a>
    <form id="fm"><input name="phone" type="tel"><button id="send">보내기</button></form>'''
    p=tmp_path/'index.html';p.write_text(html,encoding='utf-8')
    f=extract_page([PageSource('html',str(p))])
    k={e['element_id']:e for e in f['elements']}
    for i in ('t1','t2','more','share','what'):
        assert k[i]['kind']=='button' and not k[i]['interactive'], i
    assert sum(e['kind']=='button' and e['text'] in ('전체','헤라','삐아') for e in f['elements'])==3
    assert k['join']['kind']=='cta' and k['dl']['kind']=='cta'
    assert k['send']['kind']=='cta' and k['send']['destination']=='in_place'
    assert any('참여 동사' in x for x in k['join']['evidence'])


def test_invite_page_share_is_participation(tmp_path,browser_available):
    from pipo.harness import extract_page
    p=tmp_path/'index.html'
    p.write_text('<title>친구초대 이벤트</title><p>친구 초대하면 최대 9만원 혜택</p><button id="s">공유하기</button>',encoding='utf-8')
    f=extract_page([PageSource('html',str(p))])
    assert next(e for e in f['elements'] if e['element_id']=='s')['kind']=='cta'


def test_product_prices_are_not_benefits():
    from pipo.harness import _benefit
    assert _benefit('최대 5만원 혜택')['amount_krw']==50000
    assert _benefit('10만원 이상 주문 시 네이버페이 10,000원 지급')['amount_krw']==10000
    assert _benefit('어퓨 젤리 틴트 30% 8,400원 쿠폰가')['amount_krw'] is None
    assert _benefit('정가 31,900원 할인 상품') is None
    assert _benefit('[크림 20ml 증정] 세럼 71,400원') is None
    assert _benefit('추첨을 통해 500만 원 상품권 증정')['type']=='lottery'


def test_repeated_cards_grouped_and_struck_price_ignored(tmp_path,browser_available):
    """같은 모양 카드 4개 이상은 info 묶음 1개. 취소선 가격은 혜택 금액에서 뺌."""
    from pipo.harness import extract_page
    cards=''.join(f'<li class="card"><a href="https://shop.example.com/p{i}"><img alt="상품{i}" width="80" height="80">'
                  f'<p>상품 {i} 9,900원</p></a></li>' for i in range(6))
    html=f'''<!doctype html><meta charset="utf-8"><h1>쿠폰 이벤트</h1><ul id="grid">{cards}</ul>
    <p id="sale"><del>10,000원</del> 3,000원 할인</p>'''
    p=tmp_path/'index.html';p.write_text(html,encoding='utf-8')
    f=extract_page([PageSource('html',str(p))])
    grid=[e for e in f['elements'] if e['kind']=='info']
    assert len(grid)==1 and grid[0]['element_id']=='grid' and grid[0]['label'].startswith('반복 6개 묶음')
    assert not any((e.get('text') or '').startswith('상품 ') for e in f['elements'] if e['kind']!='info')
    assert next(e for e in f['elements'] if e['element_id']=='sale')['benefit']['amount_krw']==3000
    assert any('반복 묶음 1개' in w for w in f['warnings'])


def test_button_destination_from_onclick_and_data_url(tmp_path,browser_available):
    from pipo.harness import extract_page
    a=tmp_path/'landing.html';b=tmp_path/'step.html'
    a.write_text('''<button id="go" onclick="location.href='step.html'">시작</button>
    <button id="dz" data-url="step.html">계속</button>''',encoding='utf-8')
    b.write_text('<form id="f"><input name="email" type="email"></form>',encoding='utf-8')
    f=extract_page([PageSource('html',str(a)),PageSource('html',str(b))])
    d={e['element_id']:(e['kind'],e['destination']) for e in f['elements']}
    assert d['go']==('cta','funnel_step_1') and d['dz']==('cta','funnel_step_1')


def test_long_page_capture_cut_not_failed(tmp_path,browser_available):
    from pipo.contracts import CAPTURE_MAX_HEIGHT
    from pipo.harness import extract_page
    p=tmp_path/'index.html'
    p.write_text(f'<body style="margin:0"><p style="height:{CAPTURE_MAX_HEIGHT+3000}px">긴 글</p><a id="end" href="#">맨 아래</a></body>',encoding='utf-8')
    f=extract_page([PageSource('html',str(p))],(800,600))
    assert f['page_height_px']>CAPTURE_MAX_HEIGHT and f['x_capture']['pages'][0]['height']==CAPTURE_MAX_HEIGHT
    assert any('캡처는' in w for w in f['warnings'])
    assert any(e['bbox'][1]>CAPTURE_MAX_HEIGHT for e in f['elements'])


def test_stable_ids_hero_kinds_and_deadline_detail(tmp_path,browser_available):
    """문구를 바꿔도 같은 id. h1 없으면 첫 화면 큰 글이 hero. 유의사항=notice. 마감 날짜 ISO."""
    from pipo.harness import extract_page
    def run(label):
        p=tmp_path/'index.html'
        p.write_text(f'''<!doctype html><meta charset="utf-8"><p style="font-size:40px">연말 쿠폰 대잔치</p>
        <p>유의사항 쿠폰은 1인 1회</p><p>이벤트 기간 2026.12.01~12.31까지</p><a href="javascript:;">{label}</a>''',encoding='utf-8')
        return extract_page([PageSource('html',str(p))])
    f1,f2=run('쿠폰 받기'),run('쿠폰 지금 받기')
    assert [e['element_id'] for e in f1['elements']]==[e['element_id'] for e in f2['elements']]
    kinds={e['text']:e for e in f1['elements']}
    assert kinds['연말 쿠폰 대잔치']['kind']=='hero'
    assert kinds['유의사항 쿠폰은 1인 1회']['kind']=='notice'
    assert kinds['이벤트 기간 2026.12.01~12.31까지']['urgency_detail']['deadline_at']=='2026-12-31'
