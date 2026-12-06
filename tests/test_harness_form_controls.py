"""입력 칸을 세는 방식 (dom-capture-v6): 요소 하나에 칸 하나, 하나를 고르는 묶음은 칸 하나, 칸의 종류를 사실로.

페이지는 전부 문제를 재현하는 작은 합성 HTML이다 (가상 양식). 등급은 엔진·규칙표를 그대로 쓴다.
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


LANDING = '<h1>적립금 이벤트</h1><a id="go" href="page1.html">적립금 신청하기</a>'


def _run(tmp_path, page):
    from pipo.harness import extract_page
    sources = []
    for i, html in enumerate((LANDING, page)):
        p = tmp_path / f'page{i}.html'
        p.write_text('<!doctype html><meta charset="utf-8">' + html, encoding='utf-8')
        sources.append(PageSource('html', str(p)))
    facts = extract_page(sources, (1440, 900))
    assert facts['harness_version'] == 'dom-capture-v12'
    return facts


def _by_id(facts):
    return {e['element_id']: e for e in facts['elements']}


def _fields(facts, eid='p1_f'):
    return _by_id(facts)[eid]['fields']


def _s14(facts):
    sg = S.grade_slots(facts, S.load_slot_rulebook(config_path('config/slot_rulebook_v1.csv')))
    return {S.SLOT_NO[k]: g.level for k, g in sg.page.items()}.get('S14')


def test_radios_with_the_same_name_are_one_choice(tmp_path, browser_available):
    """표로 짠 양식의 라디오 두 묶음: 선택지 4개가 아니라 선택 2개. 이름은 같은 줄의 th, 선택지는 따로."""
    page = ('<form id="f"><table>'
            '<tr><th>배송 방법</th><td><ul><li><input type="radio" name="ship" id="s1" checked><label for="s1">택배<br>무료</label></li>'
            '<li><input type="radio" name="ship" id="s2"><label for="s2">방문 수령</label></li></ul></td></tr>'
            '<tr><th>알림 받기</th><td><input type="radio" name="noti" id="n1"><label for="n1">신청</label>'
            '<input type="radio" name="noti" id="n2"><label for="n2">신청안함</label></td></tr>'
            '</table><button>다음</button></form>')
    f = _run(tmp_path, page)
    got = _fields(f)
    assert [(x['name'], x['control'], x['options'], x['group']) for x in got] == [
        ('배송 방법', 'choice', ['택배 무료', '방문 수령'], 'ship'), ('알림 받기', 'choice', ['신청', '신청안함'], 'noti')]
    assert all(x['type'] == 'radio' and x['data_category'] == 'none' for x in got)
    assert sum('하나를 고르는 묶음(선택지 2개)을 칸 하나로 셈' in x for x in _by_id(f)['p1_f']['evidence']) == 2


@pytest.mark.parametrize('wrap,name', [
    ('<fieldset><legend>결제 수단</legend>{r}</fieldset>', '결제 수단'),                 # fieldset 의 legend
    ('<div><h3>받는 방법</h3><div>{r}</div></div>', '받는 방법'),                         # 묶음 바로 위 제목
    ('<div><h3>받는 방법</h3>{r}</div>', '받는 방법'),                                    # 제목과 선택지가 같은 상자
    ('<div><p>아래에서 고르세요</p><div>{r}</div></div>', '카드 / 계좌이체'),              # 제목 요소가 아님: 선택지를 이어 붙임
    ('<div>{r}</div>', '카드 / 계좌이체'),
])
def test_choice_name_comes_from_the_group_title_or_the_options(tmp_path, browser_available, wrap, name):
    radios = '<label><input type="radio" name="pay">카드</label><label><input type="radio" name="pay">계좌이체</label>'
    f = _run(tmp_path, '<form id="f">' + wrap.format(r=radios) + '<label>메모<input name="memo"></label><button>다음</button></form>')
    choice = _fields(f)[0]
    assert (choice['name'], choice['control'], choice['options']) == (name, 'choice', ['카드', '계좌이체'])
    untitled = any('묶음 제목이 없어 선택지 이름을 이어 붙임' in x for x in _by_id(f)['p1_f']['evidence'])
    assert untitled == (name == '카드 / 계좌이체')


def test_legend_of_a_fieldset_that_holds_other_inputs_is_not_the_title(tmp_path, browser_available):
    """양식 전체를 감싼 fieldset 의 legend 는 묶음의 제목이 아니다 (다른 칸도 들어 있음)."""
    page = ('<form id="f"><fieldset><legend>신청서</legend><label>이름<input name="n"></label>'
            '<label><input type="radio" name="pay">카드</label><label><input type="radio" name="pay">계좌이체</label></fieldset><button>다음</button></form>')
    assert [x['name'] for x in _fields(_run(tmp_path, page))] == ['이름', '카드 / 계좌이체']


def test_radiogroup_role_is_one_choice(tmp_path, browser_available):
    """role=radiogroup: 표준 radio 가 들어 있든(name 이 달라도) 역할만 표시한 선택지든 선택 하나. 선택지는 버튼으로 세지 않음."""
    page = ('<form id="f"><div role="radiogroup" aria-label="수령 요일">'
            '<label><input type="radio" name="d1">평일</label><label><input type="radio" name="d2">주말</label></div>'
            '<div role="radiogroup" aria-labelledby="t2"><span id="t2">포장</span>'
            '<button type="button" role="radio" aria-checked="true">기본</button><button type="button" role="radio" aria-checked="false">선물</button></div>'
            '<button>다음</button></form>'
            '<h2 id="h">옵션</h2><div id="rg" role="radiogroup" aria-label="색상" style="width:300px">'
            '<div role="radio" aria-checked="true" tabindex="0">검정</div><div role="radio" aria-checked="false" tabindex="0">라임</div></div>')
    f = _run(tmp_path, page)
    assert [(x['name'], x['control'], x['options']) for x in _fields(f)] == [
        ('수령 요일', 'choice', ['평일', '주말']), ('포장', 'choice', ['기본', '선물'])]
    k = _by_id(f)
    assert k['p1_rg']['kind'] == 'input'
    assert [(x['name'], x['control'], x['options']) for x in k['p1_rg']['fields']] == [('색상', 'choice', ['검정', '라임'])]
    labels = [e.get('label') or e.get('text') for e in f['elements'] if e['kind'] == 'cta' and e.get('step_no') == 1]
    assert not {'기본', '선물', '검정', '라임'} & set(labels)


def test_radios_outside_a_form_are_one_element(tmp_path, browser_available):
    page = ('<h2>구독 주기</h2><div><label><input type="radio" name="cycle" id="c1">매주</label>'
            '<label><input type="radio" name="cycle" id="c2">매달</label></div><a id="next" href="#">다음으로</a>')
    f = _run(tmp_path, page)
    inputs = [e for e in f['elements'] if e['kind'] == 'input']
    assert len(inputs) == 1
    assert [(x['name'], x['control'], x['options']) for x in inputs[0]['fields']] == [('구독 주기', 'choice', ['매주', '매달'])]


def test_one_element_is_one_field_whatever_names_it(tmp_path, browser_available):
    """이름표(for), placeholder, title, 감싼 label, 같은 줄의 th 가 모두 있어도 입력 요소 하나는 칸 하나."""
    page = ('<form id="f"><table><tr><th>연락처</th><td><div><label for="tel">휴대폰 번호</label>'
            '<input id="tel" name="tel" placeholder="숫자만 입력" title="휴대폰 번호 입력"></div></td></tr></table>'
            '<label>이름 <span>한글</span><input name="nm" placeholder="홍길동"></label><button>다음</button></form>')
    got = _fields(_run(tmp_path, page))
    assert [(x['name'], x['control'], x['options']) for x in got] == [('휴대폰 번호', 'text', None), ('이름 한글', 'text', None)]


def test_select_and_text_input_in_one_row_stay_separate_and_carry_their_kind(tmp_path, browser_available):
    """통신사 선택 상자와 번호 입력 칸: 서로 다른 요소라 칸 둘. 이름이 비슷해도 종류로 구분된다."""
    page = ('<form id="f"><table><tr><th><label for="co">휴대폰번호</label></th><td>'
            '<div style="width:120px;height:40px"><span>통신사</span><select id="co" name="co" style="display:none"><option>가 통신</option><option>나 통신</option></select></div>'
            '<input name="no" placeholder="휴대폰번호 숫자만 입력"></td></tr>'
            '<tr><th>약관</th><td><input type="checkbox" id="ag" name="ag"><label for="ag">전체 동의</label></td></tr>'
            '</table><button>인증번호 받기</button></form>')
    got = _fields(_run(tmp_path, page))
    assert [(x['name'], x['control']) for x in got] == [('휴대폰번호', 'select'), ('휴대폰번호 숫자만 입력', 'text'), ('전체 동의', 'checkbox')]
    assert got[0]['options'] == ['가 통신', '나 통신'] and got[1]['options'] is None and got[2]['options'] is None
    assert [x['data_category'] for x in got] == ['contact', 'contact', 'none']


def test_hidden_inputs_and_hidden_options_are_not_counted(tmp_path, browser_available):
    """보이지 않는 입력은 세지 않는다: 숨긴 구역의 라디오 묶음은 칸이 아니고, 묶음 안의 숨은 선택지는 선택지 목록에서 빠진다."""
    page = ('<form id="f"><div><label><input type="radio" name="a">가</label><label><input type="radio" name="a">나</label></div>'
            '<div style="display:none"><div><div><label><input type="radio" name="a">다</label></div></div></div>'
            '<div style="display:none"><div><div><input type="radio" name="ghost" id="g1"><input type="radio" name="ghost" id="g2">'
            '<input name="t" aria-label="숨은 칸"></div></div></div><input type="hidden" name="token" value="x"><button>다음</button></form>')
    f = _run(tmp_path, page)
    assert [(x['name'], x['options']) for x in _fields(f)] == [('가 / 나', ['가', '나'])]
    assert any('보이지 않는 입력 칸 4개' in w for w in f['warnings'])


def test_required_count_counts_a_choice_once(tmp_path, browser_available):
    """S14: 필수 표시가 있는 라디오 묶음 하나 + 글자 입력 하나 = 필수 2개 (선택지 수만큼 세지 않음)."""
    page = ('<form id="f"><fieldset><legend>수령 방법 *</legend>'
            '<label><input type="radio" name="how" required>택배</label><label><input type="radio" name="how">방문</label>'
            '<label><input type="radio" name="how">퀵</label></fieldset><label>이름 *<input name="n" required></label><button>다음</button></form>')
    f = _run(tmp_path, page)
    assert [(x['name'], x['required']) for x in _fields(f)] == [('수령 방법 *', True), ('이름 *', True)]
    assert S.page_slot_facts(f)['required_field_count'] == 2
    assert _s14(f) == 2
