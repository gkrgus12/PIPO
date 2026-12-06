"""시뮬레이션 없이 저장 로그의 흐름 보존과 문서 구조 확인."""
import re
from html.parser import HTMLParser
from pipo.report import visuals as V


def sample():
    facts={'elements':[{'element_id':'cta','kind':'cta','phase':'landing','order_idx':0,'label':'참여'}],
           'page_height_px':100,'viewport':{'w':375,'h':812}}
    sessions=[{'persona_uuid':str(i),'submitted':i<6,'end_type':'convert_click' if i<6 else 'unseen',
               'end_element_id':'cta' if i<6 else None} for i in range(10)]
    events=[{'persona_uuid':str(i),'seq':j,'step':step,'outcome':outcome,'element_id':'cta'}
            for i in range(6) for j,(step,outcome) in enumerate([('1_see','seen'),('5_decide','click')])]
    return V.collect(facts,sessions,events,{})


def test_flow_conserves_all_people_in_each_transition():
    html=V.render_paths(sample())
    assert '<svg ' in html and 'v-ribbon-good' in html
    # Three transitions each partition the same complete population.
    counts=[int(x) for x in re.findall(r': (\d+)명 \(',html)]
    assert sum(counts)==30
    assert counts.count(6)==3 and counts.count(4)==3
    assert '60.0%' in html and '40.0%' in html


def test_map_keeps_unknown_exit_location_separate():
    html=V.render_map(sample())
    assert '특정 페이지 요소로 위치를 확인할 수 없는 이탈 4명' in html
    assert 'v-evidence' in html


def test_failed_button_operation_does_not_count_as_participation_judgment():
    v=sample()
    s=v['sessions'][-1];s['n_cta_judged']=0
    v['by_uid'][s['persona_uuid']]=[{'step':'5_decide','outcome':'cta_op_failed'}]
    html=V.render_paths(v)
    assert '판단 전 종료' in html
    assert '4명 (40.0%)' in html


def test_export_is_readable_without_comparison_or_embedded_replay_data(monkeypatch):
    from pipo.app import report_view
    monkeypatch.setattr(report_view,'render_report',lambda m:'<article class="pipo-report"><section class="r-section"></section><footer class="r-foot"></footer></article>')
    html=V.document({'n':10},sample())
    class Check(HTMLParser):
        def __init__(self):super().__init__();self.inside=False;self.checked=False
        def handle_starttag(self,tag,attrs):
            if tag=='article':self.inside=True
            if dict(attrs).get('id')=='save-report':assert self.inside;self.checked=True
        def handle_endtag(self,tag):
            if tag=='article':self.inside=False
    p=Check();p.feed(html);assert p.checked
    assert 'pipo-report-data' not in html
    assert 'mode=compare' not in html
    assert '기존 비교 분석' not in html


PNG='data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=='


def fixed_sample():
    """화면에 고정된 요소가 든 캡처: 아래쪽 고정 참여 버튼, 위쪽 고정 보조 요소, 본문 요소."""
    cap=lambda box,fixed=False:{'image':PNG,'page_index':0,'bbox':box,**({'fixed':True} if fixed else {})}
    facts={'page_height_px':3000,'viewport':{'w':1440,'h':900},
           'x_capture':{'version':1,'resources_verified':True,'pages':[{'page_index':0,'width':1440,'height':3000,'image':PNG,'title':'시험'}]},
           'elements':[
               {'element_id':'top_bar','kind':'text','phase':'landing','order_idx':0,'text':'상단 띠 안내','sticky':True,'bbox':[0,0,1440,40],'x_capture':cap([0,0,1440,40],True)},
               {'element_id':'body','kind':'text','phase':'landing','order_idx':1,'text':'본문 안내','bbox':[100,500,600,80],'x_capture':cap([100,500,600,80])},
               {'element_id':'bar','kind':'cta','phase':'landing','order_idx':2,'label':'카드 혜택 보기','sticky':True,'bbox':[0,827,1440,73],'x_capture':cap([0,827,1440,73],True)}]}
    sessions=[{'persona_uuid':str(i),'end_type':'deferred','end_element_id':'bar' if i<3 else 'body'} for i in range(5)]
    return V.collect(facts,sessions,[],{})


def test_fixed_elements_go_to_the_fixed_area_instead_of_a_box_on_the_page_capture():
    v=fixed_sample();page=v['facts']['x_capture']['pages'][0]
    by={r['id']:r for r in v['elements']}
    assert V.page_region(by['bar']['element'],page) is None and V.page_region(by['top_bar']['element'],page) is None
    assert V.page_region(by['body']['element'],page)==[100,500,600,80]
    items=V.fixed_items(v['elements'],0,900)
    assert [(x['id'],x['edge'],x['primary']) for x in items]==[('bar','bottom',True),('top_bar','top',False)]   # 참여 버튼 먼저
    fixed=V.render_map(v,'bar',show_overview=False)
    assert 'class="v-rect"' not in fixed                               # 본문 캡처의 빈자리에 박스를 그리지 않음
    assert V.FIXED_TITLE in fixed and V.FIXED_NOTE in fixed
    assert fixed.index('v-fixed-top')<fixed.index('class="v-window"')<fixed.index('v-fixed-bottom')   # 틀의 위·아래 가장자리
    assert 'v-fixed-selected" data-fixed-id="bar"' in fixed           # 고른 고정 요소가 그 칸에서 강조됨
    assert '본문 캡처에는 표시하지 않습니다' in fixed
    body=V.render_map(v,'body',show_overview=False)
    assert 'class="v-rect"' in body and 'v-fixed-selected' not in body
    assert 'data-fixed-id="bar"' in body and V.FIXED_TITLE in body     # 본문 요소를 골라도 고정 영역 칸은 보임


def test_many_fixed_elements_show_participation_buttons_first_and_fold_the_rest():
    items=[{'id':f'x{i}','name':f'고정 {i}','image':PNG,'edge':'bottom','primary':False} for i in range(3)]
    items.insert(1,{'id':'cta','name':'참여 버튼','image':PNG,'edge':'bottom','primary':True})
    html=V.render_fixed(sorted(items,key=lambda x:not x['primary']),'bottom')
    assert html.index('data-fixed-id="cta"')<html.index('<details')
    assert '그 밖의 고정 요소 3개' in html and V.render_fixed(items,'top')==''
    only=V.render_fixed(items[:1],'bottom')                            # 참여 버튼이 없으면 첫 요소 하나는 펼쳐 둠
    assert 'data-fixed-id="x0"' in only and '<details' not in only
