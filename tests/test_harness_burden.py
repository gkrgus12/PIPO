"""부담 슬롯 사실(B05): 화면 구조로 알 수 있는 것만 하네스가 내는지. 페이지는 전부 직접 만든 작은 합성 HTML.

못 잰 것은 null로 남아 엔진이 1단계로 읽지 않는지(D18)도 같이 본다.
"""
from pathlib import Path

import pytest

from pipo.contracts import PageSource
from pipo.paths import config_path
from pipo import slots as S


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


def _grades(facts):
    """(페이지 슬롯 등급 {슬롯 번호: 단계}, 미확인 슬롯 목록)"""
    sg = S.grade_slots(facts, S.load_slot_rulebook(config_path('config/slot_rulebook_v1.csv')))
    return {S.SLOT_NO[k]: g.level for k, g in sg.page.items()}, S.unconfirmed_slots(facts, sg)


LANDING = '<h1>적립금 이벤트</h1><a id="go" href="page1.html">적립금 신청하기</a>'


# ---------------------------------------------------------------- S16 개인정보 종류 · S14 필수

def test_fields_data_category_from_labels_and_attributes():
    from pipo.harness import _data_category
    f = lambda name, key='', **x: _data_category({'name': name, 'type': 'text', **x}, key)[0]
    assert f('주민등록번호') == 'high' and f('카드번호') == 'high' and f('계좌번호') == 'high'
    assert f('휴대폰 번호') == 'contact' and f('주소') == 'contact' and f('', type='tel') == 'contact'
    assert f('이름') == 'basic' and f('생년월일') == 'basic' and f('이메일') == 'basic'      # 계약 문서: 이메일은 basic
    assert f('닉네임') == 'low'
    assert f('입력 항목', 'username') == 'low' and f('입력 항목', 'user_name') == 'basic'     # 영어는 낱말 경계로
    assert f('', ac='cc-number') == 'high' and f('', ac='tel-national') == 'contact' and f('', ac='given-name') == 'basic'
    assert f('수량') == 'none' and f('옵션', choice=True) == 'none'
    assert f('입력 항목') is None and f('비밀번호', type='password') is None                  # 근거 없으면 모름


def test_resident_number_input_is_high_and_required(tmp_path, browser_available):
    form = ('<h2>신청 정보</h2><form id="f" action="done.html">'
            '<label>이름 <span>*</span><input name="a"></label>'
            '<label>주민등록번호 (필수)<input name="b" inputmode="numeric"></label>'
            '<label>추천인 코드 (선택)<input name="c"></label>'
            '<label>메모<input name="d"></label><button>신청하기</button></form>')
    f = _run(tmp_path, LANDING, form)
    fields = {x['name'][:5]: x for x in _by_id(f)['p1_f']['fields']}
    assert fields['주민등록번']['data_category'] == 'high' and fields['주민등록번']['required'] is True
    assert fields['이름 *']['data_category'] == 'basic' and fields['이름 *']['required'] is True
    assert fields['추천인 코']['required'] is False and fields['추천인 코']['data_category'] == 'none'
    assert fields['메모']['required'] is False          # 이 장에 필수 표시가 있으므로 표시 없는 칸은 필수 아님
    g, unconfirmed = _grades(f)
    assert g['S16'] == 5 and g['S14'] == 2 and 'S16' not in unconfirmed


def test_unmarked_fields_are_unknown_not_zero(tmp_path, browser_available):
    """필수 표시가 하나도 없는 양식: required = null. 필수 0개(S14 1단계)·개인정보 없음(S16 1단계)으로 확정하지 않음."""
    form = '<form id="f"><label>연락 받을 곳<input name="x1"></label><label>기타<input name="x2"></label><button>신청하기</button></form>'
    f = _run(tmp_path, LANDING, form)
    assert [x['required'] for x in _by_id(f)['p1_f']['fields']] == [None, None]
    assert [x['data_category'] for x in _by_id(f)['p1_f']['fields']] == [None, None]
    g, unconfirmed = _grades(f)
    assert 'S14' not in g and 'S16' not in g and {'S14', 'S16'} <= set(unconfirmed)


def test_styled_select_with_hidden_native_control_is_counted(tmp_path, browser_available):
    """원래 select를 숨기고 겉모양만 보이는 꾸민 입력: 폼 안이든 밖이든 입력 항목으로 남김. 통째로 숨긴 구역의 칸은 세지 않음."""
    page = ('<h2>주문</h2><div class="sel" style="width:200px;height:40px"><span>A4</span>'
            '<select id="size" name="size" aria-label="규격" required style="display:none"><option>A4</option></select></div>'
            '<form id="f"><div style="width:200px;height:40px"><span>무광</span>'
            '<select name="coat" aria-label="코팅" style="display:none"><option>무광</option></select></div>'
            '<div style="display:none"><div><div><input name="ghost" aria-label="숨은 칸"></div></div></div>'
            '<button>주문하기</button></form>')
    f = _run(tmp_path, LANDING, page)
    k = _by_id(f)
    assert k['p1_size']['kind'] == 'input' and k['p1_size']['bbox'][2] == 200
    assert k['p1_size']['fields'][0]['required'] is True and k['p1_size']['fields'][0]['data_category'] == 'none'
    assert any('꾸민 입력' in x for x in k['p1_size']['evidence'])
    assert [x['name'] for x in k['p1_f']['fields']] == ['코팅']
    assert any('보이지 않는 입력 칸 1개' in w for w in f['warnings'])
    assert _grades(f)[0]['S14'] == 2


# ---------------------------------------------------------------- S15 로그인·인증

def test_identity_verification_screen(tmp_path, browser_available):
    step = ('<h2>휴대폰 본인확인</h2><form id="f"><label>이름 *<input name="n"></label>'
            '<label>휴대폰 번호 *<input type="tel" name="p"></label><button>인증번호 받기</button></form>')
    f = _run(tmp_path, LANDING, step)
    assert f['auth'] == {'type': 'identity', 'count': 1}
    assert f['x_burden']['auth'][0]['text'] == '휴대폰 본인확인'
    assert _grades(f)[0]['S15'] == 4


def test_login_then_identity_counts_two_procedures(tmp_path, browser_available):
    login = '<h2>로그인</h2><form id="f"><input name="id" aria-label="아이디"><input type="password" name="pw" aria-label="비밀번호"><button>로그인</button></form>'
    ident = '<h2>본인 인증</h2><button id="b">PASS 인증하기</button>'
    f = _run(tmp_path, LANDING, login, ident)
    assert f['auth']['type'] == 'identity' and f['auth']['count'] >= 2
    assert _grades(f)[0]['S15'] == 5


def test_no_auth_signal_is_unmeasured_not_none(tmp_path, browser_available):
    """인증 신호가 없다고 '불필요'로 확정하지 않음. 본문에서 로그인을 언급만 한 것은 세지 않음."""
    f = _run(tmp_path, LANDING + '<p>로그인 없이도 둘러볼 수 있습니다. 본인 인증이 필요한 상품도 있습니다.</p>', '<h2>신청 완료</h2><p>감사합니다</p>')
    assert f['auth'] is None
    g, unconfirmed = _grades(f)
    assert 'S15' not in g and 'S15' in unconfirmed


# ---------------------------------------------------------------- S17 환경 전환

def test_context_switch_from_link_facts(tmp_path, browser_available):
    saved = '<!-- saved from url=(0029)https://shop.example.co.kr/ev -->'
    page = (saved + '<h1>행사</h1>'
            '<a id="same" href="/apply" data-bibo-kind="cta">쿠폰 받기</a>'
            '<a id="tab" href="https://m.example.co.kr/apply" target="_blank" data-bibo-kind="cta">할인 신청하기</a>'
            '<a id="other" href="https://pay.other.com/x" data-bibo-kind="cta">결제하고 응모하기</a>'
            '<a id="store" href="https://play.google.com/store/apps/details?id=a.b" data-bibo-kind="cta">앱에서 받기</a>'
            '<a id="scheme" href="myshop://event/1" data-bibo-kind="cta">앱으로 열기</a>'
            '<button id="js">응모하기</button>')
    k = _by_id(_run(tmp_path, page))
    assert k['same']['context_switch'] == 'same_tab' and k['tab']['context_switch'] == 'new_tab'
    assert k['other']['context_switch'] == 'other_site'
    assert k['store']['context_switch'] == 'app_install' and k['scheme']['context_switch'] == 'app_open'
    assert k['js']['context_switch'] is None            # 스크립트로 움직이는 버튼: 모름


def test_unknown_destination_keeps_s17_unconfirmed(tmp_path, browser_available):
    f = _run(tmp_path, '<h1>행사</h1><button id="js">응모하기</button>')
    g, unconfirmed = _grades(f)
    assert 'S17' not in g and 'S17' in unconfirmed
    f = _run(tmp_path, LANDING, '<h2>신청</h2><form id="f"><button>신청하기</button></form>')
    assert _grades(f)[0]['S17'] == 1                    # 다음 장으로 가는 링크 + 그 자리 제출


# ---------------------------------------------------------------- S20 팝업

def test_initially_open_dialog_becomes_modal_element(tmp_path, browser_available):
    page = ('<h1>행사</h1><button id="go">쿠폰 받기</button>'
            '<div style="position:fixed;inset:0;z-index:10;background:rgba(0,0,0,.5)"></div>'
            '<div id="pop" role="dialog" aria-modal="true" style="position:fixed;left:400px;top:200px;width:400px;height:300px;z-index:11;background:#fff">'
            '<p>앱에서 더 많은 혜택</p><button id="x" aria-label="닫기">×</button></div>')
    f = _run(tmp_path, page)
    m = _by_id(f)['pop']
    assert m['kind'] == 'modal' and m['modal'] == {'blocking': True, 'dismissible': True, 'reappears': None}
    assert m['close_bbox'] and f['modal_checked'] is True
    assert _grades(f)[0]['S20'] == 3


def test_non_blocking_dialog_and_no_dialog(tmp_path, browser_available):
    f = _run(tmp_path, '<h1>행사</h1><button id="go">쿠폰 받기</button>'
                       '<dialog open id="d" style="position:fixed;left:900px;top:600px;width:300px;height:120px">쿠키 안내<button>확인</button></dialog>')
    assert _by_id(f)['d']['modal']['blocking'] is False and _grades(f)[0]['S20'] == 2
    f = _run(tmp_path, '<h1>행사</h1><button id="go">쿠폰 받기</button>')
    assert f['modal_checked'] is True and _grades(f)[0]['S20'] == 1        # 스크립트 없는 페이지: 확인했고 없음


def test_backdrop_with_unlabelled_popup_box(tmp_path, browser_available):
    """대화상자 표시(role)가 없는 팝업: 화면을 덮는 빈 배경 층 위에 뜬 고정 상자 하나를 팝업으로 (배경 층은 세지 않음)."""
    f = _run(tmp_path, '<h1>행사</h1><button id="go">쿠폰 받기</button>'
                       '<div style="position:fixed;inset:0;z-index:10;background:rgba(0,0,0,.5)"></div>'
                       '<div id="box" style="position:fixed;left:400px;top:200px;width:400px;height:300px;z-index:11;background:#fff">신규 회원 혜택 안내</div>')
    modals = [e for e in f['elements'] if e['kind'] == 'modal']
    assert [m['element_id'] for m in modals] == ['box']
    assert modals[0]['modal'] == {'blocking': True, 'dismissible': None, 'reappears': None}     # 닫는 버튼을 못 찾음: 모름
    assert _grades(f)[0]['S20'] == 3


def test_scripted_page_without_visible_dialog_is_unmeasured(tmp_path, browser_available):
    f = _run(tmp_path, '<h1>행사</h1><button id="go">쿠폰 받기</button><script>setTimeout(function(){},1)</script>')
    assert f['modal_checked'] is None and any('팝업 확인 못 함' in w for w in f['warnings'])
    g, unconfirmed = _grades(f)
    assert 'S20' not in g and 'S20' in unconfirmed


# ---------------------------------------------------------------- S21 가로 이동

def test_body_overflow_counts_but_carousel_does_not(tmp_path, browser_available):
    wide = '<h1>행사</h1><div style="width:2200px;height:10px"></div><button id="go" style="position:absolute;left:2000px;top:100px;width:120px">쿠폰 받기</button>'
    f = _run(tmp_path, wide)
    assert 600 < f['required_hscroll_px'] <= 800 and _grades(f)[0]['S21'] == 2      # 2120 - 뷰포트 안쪽 폭 = 뷰포트의 0.5배 이하
    carousel = ('<h1>행사</h1><div style="width:600px;overflow-x:auto"><div style="width:3000px;height:80px">상품 줄</div></div>'
                '<button id="go">쿠폰 받기</button>')
    f = _run(tmp_path, carousel)
    assert f['required_hscroll_px'] == 0 and _grades(f)[0]['S21'] == 1
    assert f['x_burden']['hscroll'][0]['overflow_px'] == 0
    # 문서는 넓지만 참여 버튼·핵심 글은 화면 안: 꼭 필요한 가로 이동은 0
    f = _run(tmp_path, '<h1>행사</h1><button id="go">쿠폰 받기</button><div style="width:2200px;height:10px"></div>')
    assert f['required_hscroll_px'] == 0 and f['x_burden']['hscroll'][0]['overflow_px'] > 0


# ---------------------------------------------------------------- S22 진행 안내

def test_progress_patterns():
    from pipo.harness import _progress
    assert _progress('1/3') == 'step' and _progress('STEP 2 / 4') == 'step' and _progress('3단계 중 2단계') == 'step'
    assert _progress('STEP 02') == 'step_partial' and _progress('2단계 약관 동의') == 'step_partial'
    assert _progress('70% 완료') == 'percent'
    assert _progress('3분이면 끝') == 'text'
    assert _progress('2026/12/31') is None and _progress('12/3') is None and _progress('1/3 가격으로 드려요, 오늘 하루만 진행합니다 여러분') is None
    assert _progress('신청하기') is None


def test_step_indicator_on_funnel_page(tmp_path, browser_available):
    step = ('<p id="st">2/3</p><h2>정보 입력</h2><div role="progressbar" aria-valuenow="66" aria-valuemax="100" style="width:300px;height:8px"></div>'
            '<form id="f"><label>이름 *<input name="n"></label><button>다음</button></form>')
    f = _run(tmp_path, LANDING + '<p id="lp">1/3</p>', step)
    k = _by_id(f)
    assert k['p1_st']['progress'] in ('step', 'percent')
    assert 'progress' not in k['lp']                                   # 첫 장에는 적지 않음 (S22는 뒤 단계)
    assert any(e.get('progress') == 'percent' for e in f['elements'])  # role=progressbar


# ---------------------------------------------------------------- S11 남은 수량과 처음 공급량

def test_supply_total_only_when_both_numbers_are_shown():
    from pipo.harness import _urgency_detail
    assert _urgency_detail('남은 수량 50 / 1,000개')['supply_total'] == 1000
    d = _urgency_detail('선착순 1,000개 중 120개 남음')
    assert (d['remaining'], d['supply_total']) == (120, 1000)
    d = _urgency_detail('남은 수량 50개')
    assert (d['remaining'], d['supply_total']) == (50, None)
    assert _urgency_detail('선착순 1,000명 한정')['supply_total'] is None


# ---------------------------------------------------------------- 외부 요청 기본 차단

def test_external_stylesheet_is_not_fetched_by_default(tmp_path, browser_available):
    """기본: 외부로 요청을 보내지 않음. 직접 부르는 외부 스타일시트가 빠지면 옵션을 알려 주며 멈추고, 코드에서 구분할 수 있음."""
    from pipo.harness import StylesheetMissingError
    page = '<link rel="stylesheet" href="https://cdn.pipo-test.invalid/site.css"><h1>행사</h1><button>쿠폰 받기</button>'
    with pytest.raises(StylesheetMissingError) as err:
        _run(tmp_path, page)
    assert err.value.remote_blocked is True and 'allow_remote_styles' in str(err.value)
    assert isinstance(err.value, ValueError)                         # 기존 호출부(ValueError 처리)는 그대로 동작
    assert err.value.missing == ['https://cdn.pipo-test.invalid/site.css']


def test_missing_local_stylesheet_error_does_not_suggest_the_option(tmp_path, browser_available):
    from pipo.harness import StylesheetMissingError
    with pytest.raises(StylesheetMissingError) as err:
        _run(tmp_path, '<link rel="stylesheet" href="gone.css"><h1>행사</h1><button>쿠폰 받기</button>')
    assert err.value.remote_blocked is False and 'allow_remote_styles' not in str(err.value)


def test_external_images_are_blocked_and_counted(tmp_path, browser_available):
    f = _run(tmp_path, '<h1>행사</h1><img src="https://img.pipo-test.invalid/a.png" width="10" height="10"><button>쿠폰 받기</button>')
    r = f['x_remote']
    assert r['allow_remote_styles'] is False and r['fetched'] == 0 and r['hosts'] == []
    assert r['blocked'] == 1 and r['blocked_hosts'] == ['img.pipo-test.invalid'] and r['blocked_types'] == {'image': 1}
    assert any('외부 요청 1개를 보내지 않음' in w for w in f['warnings'])


def test_option_on_still_blocks_images_and_records_itself(tmp_path, browser_available):
    """옵션을 켜도 이미지는 막음. (.invalid 주소는 풀리지 않아 스타일시트도 받지 못함: 실제 외부 서버에 닿지 않는 시험)"""
    from pipo.harness import StylesheetMissingError, extract_page
    p = tmp_path / 'a.html'
    p.write_text('<!doctype html><meta charset="utf-8"><h1>행사</h1><img src="https://img.pipo-test.invalid/a.png" width="10" height="10">'
                 '<button>쿠폰 받기</button>', encoding='utf-8')
    f = extract_page([PageSource('html', str(p))], (1440, 900), allow_remote_styles=True)
    assert f['x_remote']['allow_remote_styles'] is True and f['x_remote']['blocked_types'] == {'image': 1}
    assert any('allow_remote_styles' in w for w in f['warnings'])
    p.write_text('<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="https://cdn.pipo-test.invalid/site.css"><h1>행사</h1>'
                 '<button>쿠폰 받기</button>', encoding='utf-8')
    with pytest.raises(StylesheetMissingError) as err:
        extract_page([PageSource('html', str(p))], (1440, 900), allow_remote_styles=True)
    assert err.value.remote_blocked is False                        # 옵션은 켜져 있었음: 옵션 안내를 붙이지 않음


def test_cli_and_request_carry_the_option():
    from pipo.contracts import RunRequest
    assert RunRequest(pages=(PageSource('html', 'a.html'),), age_range=(25, 34), topic='t').allow_remote_styles is False
    import argparse
    from pipo.cli import register_simulate, _request
    ap = argparse.ArgumentParser(); register_simulate(ap.add_subparsers())
    args = ap.parse_args(['simulate', '--page', 'a.html', '--age', '25-34', '--topic', 't', '--allow-remote-styles'])
    assert _request(args).allow_remote_styles is True


# ---------------------------------------------------------------- 뒤 단계의 참여 버튼 = 페이지를 넘기는 버튼

def test_funnel_button_words():
    from pipo.harness import _button_kind
    k = lambda lab, **x: _button_kind({'text': lab, **x}, 'unknown', 1)[0]
    for lab in ('다음', '다음으로', '계속하기', '카드신청', '주문하기', '결제하기', '확인', '인증번호 받기', '동의하고 진행', '가입하기'):
        assert k(lab) == 'cta', lab
    for lab in ('이전', '뒤로', '취소', '장바구니', '견적비교', '견적서출력', '주소 찾기', '보안키패드 열기', '시간연장', '연회비 20,000원',
                '신청 내역 조회', '이전 단계로'):
        assert k(lab) == 'button', lab
    assert k('연회비 20,000원', submit=True) == 'cta'               # 폼 제출 버튼은 글과 상관없이 넘기는 버튼
    assert _button_kind({'text': '이전'}, 'funnel_step_2', 1)[0] == 'cta'   # 다음 장으로 가는 목적지가 사실로 있으면 남김
    assert _button_kind({'text': '연회비 20,000원'}, 'unknown', 0)[0] == 'button'   # 첫 장 규칙은 그대로


def test_step_page_keeps_only_advancing_buttons(tmp_path, browser_available):
    step = ('<h2>정보 입력</h2><form id="f"><label>이름 *<input name="n"></label></form>'
            '<button id="prev" type="button">이전</button><button id="cart" type="button">장바구니</button>'
            '<button id="fee" type="button">연회비 20,000원</button><button id="next" type="button">다음</button>')
    f = _run(tmp_path, LANDING, step)
    k = _by_id(f)
    assert k['p1_next']['kind'] == 'cta'
    assert [k[i]['kind'] for i in ('p1_prev', 'p1_cart', 'p1_fee')] == ['button'] * 3
    assert all(not k[i]['interactive'] for i in ('p1_prev', 'p1_cart', 'p1_fee'))
    assert any('뒤 단계의 버튼 3개' in w for w in f['warnings'])


def test_step_page_without_advancing_button_falls_back(tmp_path, browser_available):
    """넘기는 버튼을 하나도 못 찾은 장: 예전처럼 버튼을 모두 참여 버튼으로 두고 경고."""
    f = _run(tmp_path, LANDING, '<h2>옵션</h2><button id="a" type="button">이전</button><button id="b" type="button">A안 고르기</button>')
    k = _by_id(f)
    assert k['p1_a']['kind'] == 'cta' and k['p1_b']['kind'] == 'cta' and k['p1_b']['interactive']
    assert any('2번째 장: 페이지를 넘기는 버튼' in w for w in f['warnings'])


def test_search_forms_are_not_participation_inputs(tmp_path, browser_available):
    step = ('<form id="s1" role="search"><input name="x" aria-label="찾을 말"><button>검색</button></form>'
            '<form id="s2"><input type="search" name="y"><button>검색</button></form>'
            '<form id="s3"><input name="srchKeyword"><button>검색</button></form>'
            '<input id="s4" placeholder="상품 검색">'
            '<h2>신청</h2><form id="f"><label>이름 *<input name="n"></label><button>신청하기</button></form>')
    f = _run(tmp_path, LANDING, step)
    forms = [e['element_id'] for e in f['elements'] if e['kind'] in ('form', 'input')]
    assert forms == ['p1_f']
    assert any('검색 폼·검색 입력 4개' in w for w in f['warnings'])
    assert _grades(f)[0]['S14'] == 2


# ---------------------------------------------------------------- 문장에 명시된 부담 사실 (S09, S23, S24)

def test_min_spend_patterns():
    from pipo.harness import _min_spend
    amt = lambda t: [x[0] for x in _min_spend(t)]
    assert amt('5만원 이상 구매 시 5천원 할인') == [50000]
    assert amt('10만 원 이상 결제하면 1만원 적립') == [100000] and amt('30,000원 이상 주문 시') == [30000]
    assert amt('전월 실적 30만원 이상 시 할인') == [300000] and amt('1만원 이상의 구매 건에 한함') == [10000]
    for t in ('최대 3만원 할인', '3만원 쿠폰 받기', '적립금 5,000원 지급', '5만원 이하 상품', '글자 크기는 12pt 이상', '3명 이상 초대'):
        assert amt(t) == [], t


def test_min_spend_sentence_on_page(tmp_path, browser_available):
    f = _run(tmp_path, '<h1>연말 쿠폰</h1><p id="c">5만원 이상 구매 시 사용할 수 있는 쿠폰입니다. 최대 3만원 할인.</p>'
                       '<p>10만원 이상 결제 시 추가 5천원 적립</p><button id="go">쿠폰 받기</button>')
    assert f['min_spend_krw'] == 50000                                  # 가장 작은 금액, 할인 상한 3만원은 아님
    assert [x['krw'] for x in f['x_burden']['min_spend']] == [50000, 100000]
    assert f['x_burden']['min_spend'][0]['element_id'] == 'c'
    assert _grades(f)[0]['S09'] == 4
    assert any(c['element_id'] == 'c' for c in f['x_condition_candidates'])
    assert 'conditions' not in f or f['conditions'] is None            # 조건 목록(S19)은 자동으로 채우지 않음


def test_no_min_spend_sentence_is_unmeasured(tmp_path, browser_available):
    f = _run(tmp_path, '<h1>연말 쿠폰</h1><p>최대 3만원 할인</p><button id="go">쿠폰 받기</button>')
    assert f['min_spend_krw'] is None
    g, unconfirmed = _grades(f)
    assert 'S09' not in g and 'S09' in unconfirmed


def test_invite_and_payout_patterns():
    from pipo.harness import _invite, _paid_after
    assert _invite('친구 3명을 초대하면 5천원')[0] == 3 and _invite('친구 1명이 가입 완료 시') == (1, False, 'signup')
    assert _invite('인스타그램에 공유하면 응모 완료')[:2] == (None, True) and _invite('공유하기')[:2] == (None, False)
    h = lambda t: _paid_after(t)[0]
    assert h('쿠폰은 즉시 발급됩니다') == 0 and h('참여 후 7일 이내 적립') == 168 and h('3영업일 이내 지급') == 72
    for t in ('2027.01.06(수) 일괄 지급됩니다', '1월 6일 일괄 지급', '익월 10일 지급', '당첨자 발표 후 2주 이내 발송', '적립금 5,000원 지급', '즉시 할인'):
        assert h(t) is None, t                                          # 날짜만 있거나 기준이 참여 완료가 아니면 모름


def test_invite_event_page_and_benefit_payout(tmp_path, browser_available):
    f = _run(tmp_path, '<h1>친구 초대 이벤트</h1><p id="b">친구 3명을 초대하면 적립금 5,000원 즉시 지급</p><button id="go">친구 초대하기</button>')
    assert f['invite'] == {'share_required': True, 'invite_count': 3, 'invitee_action': None}
    assert _by_id(f)['b']['benefit']['paid_after_hours'] == 0
    g, _ = _grades(f)
    assert g['S23'] == 4
    # 친구 초대 이벤트가 아닌 페이지의 초대 언급: 최상위 사실로 올리지 않고 근거에만 남김
    f = _run(tmp_path, '<h1>연말 쿠폰</h1><p>친구 3명을 초대하면 추가 혜택</p><button id="go">쿠폰 받기</button>')
    assert f['invite'] is None and f['x_burden']['invite'][0]['invite_count'] == 3
