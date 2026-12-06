"""참여 버튼 후보를 항상 볼 수 있게 (dom-capture-v11). 페이지는 직접 만든 작은 합성 HTML과 손으로 만든 요소 사실.

1. 하네스: 반복 묶음 안에 누를 수 있는 것이 있으면 묶음을 후보 하나로 남긴다. 뒤 단계에서 참여 버튼에서 뺀 버튼도 후보로 남긴다.
   참여 버튼을 찾은 페이지에서도 후보 목록을 낸다. 자동으로 올리지 않는다.
2. 사실 덧붙이기: 사람이 묶음을 고르면 요소 하나로 계산에 들어가고, 버튼 크기·위치·글자 크기·색 대비는 못 잰 것으로 둔다.
3. 사실 확인 화면: 찾은 것(켜진 채)과 후보(꺼진 채)가 목록 하나에, 장별로, 많으면 "더 보기".
4. 리포트: 요소 하나가 첫 페이지 높이의 대부분이면 안내 한 줄.
"""
import copy
import json
from pathlib import Path

import pytest
from conftest import RULEBOOK, HashDice, sanity_bots
from test_not_cta import _el, doc

from pipo.app import fact_questions as Q
from pipo.contracts import PageSource
from pipo.facts_patch import FactsPatchError, apply_patch
from pipo.page import build_page, load_rulebook

RULES = load_rulebook(RULEBOOK)
HEAD = '<!doctype html><meta charset="utf-8"><style>body{margin:0;font-size:16px;color:#222}li{list-style:none;height:120px}</style>'
B = 'display:inline-block;width:160px;height:48px;border:0;font-size:16px;background:#0558e1;color:#fff;'


@pytest.fixture(scope='module')
def browser_available():
    pw = pytest.importorskip('playwright.sync_api')
    with pw.sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():
            pytest.skip('Chromium runtime not installed')


@pytest.fixture(scope='module')
def read(tmp_path_factory, browser_available):
    """첫 장: 참여 버튼 하나 + 누를 수 있는 카드 5개 묶음 + 누를 것이 없는 그림 4장 묶음. 둘째 장: 넘기는 버튼과 넘기지 않는 버튼."""
    from pipo.harness import extract_page
    root = tmp_path_factory.mktemp('cands')
    (root / '0_landing').mkdir()
    (root / '1_step').mkdir()
    cards = ''.join(f'<li class="card"><a href="https://shop.example.com/item/{i}">특가 상품 {i}</a></li>' for i in range(1, 6))
    plain = ''.join(f'<li class="pic"><img alt="그림 {i}" width="200" height="100" src="data:image/gif;base64,R0lGODlhAQABAAAAACw="></li>' for i in range(1, 5))
    a = root / '0_landing' / 'index.html'
    a.write_text(HEAD + f'<h1>겨울 이벤트</h1><a id="start" href="../1_step/index.html" style="{B}">신청하기</a>'
                 f'<ul id="deals">{cards}</ul><ul id="pics">{plain}</ul>', encoding='utf-8')
    b = root / '1_step' / 'index.html'
    b.write_text(HEAD + f'<h1>쿠폰 등록</h1><button type="button" id="use" style="{B}">쿠폰 사용하기</button>'
                 f'<form action="done.html"><label>이름 <input name="name" required></label><button id="go" style="{B}">다음</button></form>', encoding='utf-8')
    return extract_page([PageSource('html', str(a)), PageSource('html', str(b))], (1440, 900))


def test_harness_keeps_group_and_dropped_button_as_candidates(read):
    by = {e['element_id']: e for e in read['elements']}
    assert read['harness_version'] == 'dom-capture-v12'
    assert by['start']['kind'] == 'cta' and by['p1_go']['kind'] == 'cta'            # 찾은 참여 버튼은 그대로
    deals = by['deals']
    assert deals['kind'] == 'info' and deals['interactive'] is False               # 자동으로 올리지 않음
    assert deals['x_repeat'] == {'items': 5, 'clickable': 5, 'labels': ['특가 상품 1', '특가 상품 2', '특가 상품 3']}
    assert by['pics']['x_repeat'] == {'items': 4, 'clickable': 0, 'labels': []}
    assert by['p1_use']['kind'] == 'button' and any('뒤 단계에서 페이지를 넘기는 버튼이 아님' in x for x in by['p1_use']['evidence'])
    cands = {c['element_id']: c for c in read['x_cta_candidates']}
    assert list(cands) == ['deals', 'p1_use']                                       # 참여 버튼을 찾은 페이지에서도 후보가 남음. 누를 것 없는 묶음은 아님
    assert cands['deals']['group'] == deals['x_repeat'] and cands['deals']['page_index'] == 0 and cands['deals']['kind'] == 'info'
    assert cands['p1_use']['page_index'] == 1 and cands['p1_use']['label'] == '쿠폰 사용하기' and 'group' not in cands['p1_use']
    assert not any('참여 버튼을 찾지 못함' in w for w in read['warnings'])


def test_picked_group_goes_into_the_calculation_as_one_button(read, params):
    from pipo.engine import simulate
    cq, kq = Q.cta_question(read), Q.cta_check_question(read)
    assert Q.cta_title(kq, cq) == '참여 버튼 확인 (찾은 것 2개, 후보 2개)'
    item = next(it for it in cq['items'] if it['element_id'] == 'deals')
    assert item['label'] == '반복되는 카드 5개 묶음' and item['group']['clickable'] == 5 and '안에 누를 수 있는 것 5개' in item['where']
    answers = {'cta:deals': True}
    qs = Q.all_questions(read, RULES, Q.cta_picks(cq, answers), ())
    patch = Q.build_patch(qs, answers, record=True)
    assert patch['cta_elements'] == ['deals'] and 'not_cta_elements' not in patch
    assert {'question': '참여 버튼', 'answer': '직접 고름 1개: 반복되는 카드 5개 묶음', 'answered': True} in patch['answers']
    n, errors = Q.check_patch(read, patch, qs)
    assert not errors
    out, _ = apply_patch(read, patch)
    el = next(e for e in out['elements'] if e['element_id'] == 'deals')
    measured = next(e for e in read['elements'] if e['element_id'] == 'deals')['bbox']
    assert el['kind'] == 'cta' and el['interactive'] is True
    assert el['bbox'] is None and el['font_px'] is None and el['contrast'] is None and el['x_group_bbox'] == measured   # 못 잰 것으로 둠
    assert any('버튼 크기·위치·글자 크기·색 대비는 못 잰 것으로 둠' in x for x in el['evidence'])
    page = build_page(out, RULES)
    picked = next(e for e in page.elements if e.element_id == 'deals')
    assert picked.is_cta and not {'cta_size', 'cta_contrast', 'cta_font_size'} & set(picked.grades)      # 묶음 상자로 등급을 매기지 않음
    assert {'S01', 'S02', 'S03'} <= set(page.unconfirmed_slots)
    assert not next(e for e in build_page(read, RULES).elements if e.element_id == 'deals').is_cta       # 고르기 전에는 참여 버튼이 아님
    res = simulate(page, sanity_bots(300), params, HashDice(42))
    assert any(e['element_id'] == 'deals' and e['step'] == '2_op' for e in res.events)                   # 누르는 판정이 계산에 들어감
    back, problems, _ = Q.answers_from_patch(qs, patch)
    assert back['cta:deals'] is True and not problems


def test_dropped_step_button_can_be_switched_on(read):
    cq = Q.cta_question(read)
    use = next(it for it in cq['items'] if it['element_id'] == 'p1_use')
    assert use['page'] == 2 and use['step'] == 1 and use['label'] == '쿠폰 사용하기'
    answers = {'cta:p1_use': True, 'notcta:p1_go': True}
    kq = Q.cta_check_question(read)
    assert Q.emptied_steps(kq, {'notcta:p1_go': True}, cq) == [1] and Q.emptied_steps(kq, answers, cq) == []   # 후보를 켜면 그 단계에 버튼이 남음
    qs = Q.all_questions(read, RULES, Q.cta_picks(cq, answers), Q.cta_drops(kq, answers))
    out, _ = apply_patch(read, Q.build_patch(qs, answers, record=True))
    by = {e['element_id']: e for e in out['elements']}
    assert by['p1_use']['kind'] == 'cta' and by['p1_go']['kind'] == 'button'
    assert by['p1_use']['bbox'] == next(e for e in read['elements'] if e['element_id'] == 'p1_use')['bbox']   # 버튼 하나는 잰 값 그대로


def test_only_buttons_links_and_clickable_groups_can_be_picked(read):
    with pytest.raises(FactsPatchError, match='반복 묶음뿐'):
        apply_patch(read, {'schema_version': 'facts-patch-v1', 'cta_elements': ['pics']})       # 누를 것이 없는 묶음
    hero = next(e['element_id'] for e in read['elements'] if e['kind'] == 'hero')
    with pytest.raises(FactsPatchError, match='반복 묶음뿐'):
        apply_patch(read, {'schema_version': 'facts-patch-v1', 'cta_elements': [hero]})


def test_report_says_when_one_group_is_most_of_the_page():
    from pipo.report.presentation import DOMINANT_SHARE, dominant_note
    d = doc()
    assert DOMINANT_SHARE == 0.8 and dominant_note(d) is None
    d['page_height_px'] = 10000
    d['elements'].append(_el('deals', 'info', '상품', 900, bbox=[0, 900, 1440, 8100], x_repeat={'items': 19, 'clickable': 19, 'labels': []}))
    assert dominant_note(d) == '이 페이지는 반복되는 묶음 하나가 대부분이라 요소별 숫자가 나뉘지 않습니다 (첫 페이지 높이의 81%).'
    d['x_cta_candidates'] = [{'element_id': 'deals', 'label': '상품', 'kind': 'info', 'page_index': 0, 'bbox': [0, 900, 1440, 8100], 'sticky': False,
                              'destination': 'unknown', 'group': {'items': 19, 'clickable': 19, 'labels': []}}]
    picked, _ = apply_patch(d, {'schema_version': 'facts-patch-v1', 'cta_elements': ['deals']})
    assert '반복되는 묶음 하나가 대부분' in dominant_note(picked)                                 # 고른 뒤에도 잰 묶음 상자로 봄
    d['elements'][-1]['bbox'] = [0, 900, 1440, 7900]
    assert dominant_note(d) is None                                                             # 79%: 기준 미만
    from pipo.app.report_view import render_document
    from pipo.report.presentation import build_report
    sessions = [{'submitted': False, 'clicked': False, 'end_element_id': None, 'end_type': 'deferred'}] * 40
    html = render_document(build_report(picked, sessions, {'n_bots': 40, 'age_lo': 25, 'age_hi': 34, 'topic': 'shopping', 'seed': 42, 'run_id': 'r'}))
    assert '반복되는 묶음 하나가 대부분이라 요소별 숫자가 나뉘지 않습니다' in html


def _many():
    """찾은 참여 버튼 3개(두 장) + 첫 장 후보 8개 + 둘째 장 후보 1개."""
    d = doc()
    cands = []
    for i in range(8):
        d['elements'].append(_el(f'c{i}', 'link', f'둘러보기 {i}', 400 + i * 60, destination='external'))
        cands.append({'element_id': f'c{i}', 'label': f'둘러보기 {i}', 'kind': 'link', 'page_index': 0, 'bbox': [100, 400 + i * 60, 200, 48],
                      'sticky': False, 'destination': 'external'})
    d['elements'].append(_el('p1_use', 'button', '쿠폰 사용하기', 500, 'funnel', 1))
    cands.append({'element_id': 'p1_use', 'label': '쿠폰 사용하기', 'kind': 'button', 'page_index': 1, 'bbox': [100, 500, 200, 48],
                  'sticky': False, 'destination': 'unknown'})
    for i, e in enumerate(d['elements']):
        e['order_idx'] = i
    d['x_cta_candidates'] = cands
    return d


def test_confirm_screen_has_one_list_by_page_with_show_more(tmp_path):
    from streamlit.testing.v1 import AppTest
    from pipo.app.analysis_input import state_folder
    db = tmp_path / 'data' / 'pipo.duckdb'
    folder = state_folder(db, 'aa' * 32)
    folder.mkdir(parents=True)
    (folder / 'facts.json').write_text(json.dumps(_many(), ensure_ascii=False), encoding='utf-8')
    state = {'digest': 'aa' * 32, 'db': str(db), 'topic': 'shopping', 'age': [25, 34], 'seed': 42, 'n': 300, 'placeholders': True,
             'refs': [str(folder / 'page.html')], 'facts_path': str(folder / 'facts.json'), 'raw': [], 'answers': {}}

    def app(state):
        from pipo.app import confirm_facts
        for cached in (confirm_facts._facts, confirm_facts._prepared, confirm_facts._shots):
            cached.clear()
        confirm_facts.show(state)

    at = AppTest.from_function(app, args=(state,)).run(timeout=30)
    assert not at.exception
    box = next(e for e in at.expander if e.label == '참여 버튼 확인 (찾은 것 3개, 후보 9개)')
    assert box.proto.expanded is True                                           # 참여 버튼을 찾은 페이지에서도 항상 펼친 채
    on = {t.key[len('cf:on:'):]: t.value for t in at.toggle}
    assert on == {'start': True, 'c0': False, 'c1': False, 'c2': False, 'c3': False, 'c4': False, 'c5': False,
                  'p1_arrow': True, 'p1_apply': True, 'p1_use': False}          # 찾은 것은 켜진 채, 후보는 꺼진 채. 첫 장 후보는 6개까지만
    text = ' '.join(m.value for m in at.markdown)
    assert '1번째 장** (찾은 것 1개, 후보 8개)' in text and '2번째 장** (찾은 것 2개, 후보 1개)' in text
    assert '질문' in text and '참여 버튼을 찾지 못했습니다' not in text
    more = next(c for c in at.checkbox if c.label == '후보 2개 더 보기')
    more.check().run(timeout=30)
    assert {'cf:on:c6', 'cf:on:c7'} <= {t.key for t in at.toggle}
    next(t for t in at.toggle if t.key == 'cf:on:c7').set_value(True).run(timeout=30)
    next(c for c in at.checkbox if c.label.endswith('더 보기')).uncheck().run(timeout=30)
    assert not at.exception
    keys = {t.key for t in at.toggle}
    assert 'cf:on:c7' in keys and 'cf:on:c6' not in keys                         # 켠 후보는 접어도 보임
    assert next(e for e in at.expander if e.label.startswith('참여 버튼 확인')).proto.expanded is True
    assert any('켠 후보 1개는 참여 버튼으로 계산합니다' in c.value for c in at.caption)
    saved = json.loads((folder / 'pending.json').read_text(encoding='utf-8'))['answers']
    assert saved['cta:c7'] is True and saved['cta:c6'] is False and saved['notcta:start'] is False


# ---------------------------------------------------------------- 참여 버튼 확인을 놓치지 않게 (2026-12-06 밤)

def _low(found_y, cand_y=300, vh=900):
    """첫 페이지에 찾은 참여 버튼 하나(found_y)와 후보 하나(cand_y)."""
    d = doc()
    d['viewport']['h'] = vh
    d['page_height_px'] = 20000
    d['elements'] = [_el('h', 'hero', '겨울 이벤트', 50), _el('up', 'link', '무료체험 신청', cand_y, destination='external'),
                     _el('down', 'cta', '신청하기', found_y)]
    for i, e in enumerate(d['elements']):
        e['order_idx'] = i
    d['sources'] = d['sources'][:1]
    d['x_cta_candidates'] = [{'element_id': 'up', 'label': '무료체험 신청', 'kind': 'link', 'page_index': 0, 'bbox': [100, cand_y, 200, 48],
                              'sticky': False, 'destination': 'external'}]
    return d


def test_low_cta_note_uses_measured_position_only():
    """찾은 참여 버튼이 전부 3화면보다 더 스크롤해야 닿는 곳에만 있고 그보다 위에 후보가 있을 때만 알림. 기준은 S04의 가장 낮은 단계 경계와 같은 값."""
    from pipo.report.presentation import CTA_LOW_NOTE, CTA_LOW_SCREENS, cta_low_note
    from pipo.slots import element_slot_facts
    assert CTA_LOW_SCREENS == 3.0
    assert CTA_LOW_NOTE == '참여 버튼이 페이지 아래쪽에서만 찾아졌습니다. 위쪽에 참여 버튼이 더 있는지 확인해 주세요.'
    low = _low(16000)
    assert cta_low_note(low) == CTA_LOW_NOTE
    # 경계: 아래 끝이 정확히 3화면 스크롤이면 알리지 않음 (S04 2단계), 1px 더 아래면 알림 (S04 1단계)
    edge = _low(4 * 900 - 48)
    assert element_slot_facts(edge['elements'][2], 900)['scroll_screens'] == 3.0 and cta_low_note(edge) is None
    assert cta_low_note(_low(4 * 900 - 47)) == CTA_LOW_NOTE
    assert cta_low_note(_low(200)) is None                                       # 첫 화면에 있음
    assert cta_low_note(_low(16000, cand_y=17000)) is None                       # 후보가 찾은 것보다 아래에만 있음
    none = _low(16000)
    none['x_cta_candidates'] = []
    assert cta_low_note(none) is None                                            # 위에 후보가 없음
    two = _low(16000)
    two['elements'].append(_el('top', 'cta', '참여하기', 400))
    assert cta_low_note(two) is None                                             # 하나라도 위쪽에 있으면 알리지 않음
    fixed = _low(16000)
    fixed['elements'][2].update(sticky=True, bbox=[0, 830, 1440, 70])
    assert cta_low_note(fixed) is None                                           # 첫 화면에 고정된 버튼은 스크롤 0
    unknown = _low(16000)
    unknown['elements'].append(_el('g', 'cta', '묶음', 0, bbox=None))
    assert cta_low_note(unknown) is None                                         # 자리를 못 잰 참여 버튼이 있으면 "전부 아래쪽"이라 할 수 없음
    # 사실 확인 화면: 지금 켜고 끈 상태를 반영 (위의 후보를 켜면 사라지고, 아래 버튼을 끄면 참여 버튼이 없어 이 알림은 없음)
    assert cta_low_note(low, picks=['up']) is None and cta_low_note(low, drops=['down']) is None
    picked, _ = apply_patch(low, {'schema_version': 'facts-patch-v1', 'cta_elements': ['up']})
    assert cta_low_note(picked) is None
    no_cta = _low(16000)
    no_cta['elements'][2]['kind'] = 'button'
    assert cta_low_note(no_cta) is None                                          # 참여 버튼이 없는 페이지는 다른 안내(참여 버튼을 찾지 못함)


def test_low_cta_note_is_on_confirm_screen_and_report(tmp_path):
    from streamlit.testing.v1 import AppTest
    from pipo.app.analysis_input import state_folder
    from pipo.app.report_view import render_document
    from pipo.report.presentation import CTA_LOW_NOTE, build_report
    low = _low(16000)
    sessions = [{'submitted': False, 'clicked': False, 'end_element_id': None, 'end_type': 'unseen'}] * 40
    run = {'n_bots': 40, 'age_lo': 25, 'age_hi': 34, 'topic': 'shopping', 'seed': 42, 'run_id': 'r'}
    assert CTA_LOW_NOTE in render_document(build_report(low, sessions, run))
    assert CTA_LOW_NOTE not in render_document(build_report(_low(200), sessions, run))
    db = tmp_path / 'data' / 'pipo.duckdb'
    folder = state_folder(db, 'bb' * 32)
    folder.mkdir(parents=True)
    (folder / 'facts.json').write_text(json.dumps(low, ensure_ascii=False), encoding='utf-8')
    state = {'digest': 'bb' * 32, 'db': str(db), 'topic': 'shopping', 'age': [25, 34], 'seed': 42, 'n': 300, 'placeholders': True,
             'refs': [str(folder / 'page.html')], 'facts_path': str(folder / 'facts.json'), 'raw': [], 'answers': {}}

    def app(state):
        from pipo.app import confirm_facts
        for cached in (confirm_facts._facts, confirm_facts._prepared, confirm_facts._shots):
            cached.clear()
        confirm_facts.show(state)

    at = AppTest.from_function(app, args=(state,)).run(timeout=30)
    assert not at.exception
    box = next(e for e in at.expander if e.label == '참여 버튼 확인 (찾은 것 1개, 후보 1개)')
    assert box.proto.expanded is True
    assert any('참여 버튼이 맞아야 결과가 맞습니다' in m.value for m in at.markdown)
    assert [w.value for w in at.warning] == [CTA_LOW_NOTE]
    # 장 안에서는 페이지에 나오는 순서: 위의 후보(1번째 화면)가 아래의 찾은 버튼(18번째 화면)보다 먼저
    assert [t.key for t in at.toggle] == ['cf:on:up', 'cf:on:down'] and [t.value for t in at.toggle] == [False, True]
    assert any('1번째 장, 1번째 화면' in c.value for c in at.caption) and any('1번째 장, 18번째 화면' in c.value for c in at.caption)
    next(t for t in at.toggle if t.key == 'cf:on:up').set_value(True).run(timeout=30)
    assert not at.exception and not at.warning                                   # 위의 후보를 켜면 알림이 사라짐
