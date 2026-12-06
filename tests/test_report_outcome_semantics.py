"""전환, 미완료, 경로 미확인과 마지막 노출 기록을 구분."""
from pipo.report.presentation import build_report
from pipo.report import visuals as V
from pipo.app.report_view import render_report


def test_conversion_and_unknown_are_excluded_from_exit_even_at_same_cta():
    facts={'elements':[{'element_id':'cta','kind':'cta','label':'쿠폰 받고 구독하기'}]}
    sessions=[{'persona_uuid':str(i),'end_element_id':'cta','clicked':clicked,
               'submitted':False,'end_type':end} for i,(clicked,end) in enumerate([
                   (True,'convert_click'),(False,'deferred'),(True,'exit_patience'),(True,'pass_partial')])]
    model=build_report(facts,sessions,{'n_bots':4})
    assert (model['completed'],model['exited'],model['unconfirmed'])==(1,2,1)
    assert sum(r['count'] for r in model['outcomes'])==4
    assert model['locations'][0]['count']==2
    v=V.collect(facts,sessions,[],{})
    row=v['elements'][0]
    assert (row['conversions'],row['ended'],row['unconfirmed'])==(1,2,1)
    assert (row['unclicked_ended'],row['clicked_ended'])==(1,1)
    assert v['segments'][0]['completed']==1
    only_unknown=build_report(facts,[sessions[-1]],{})
    assert '전원 참여 완료' not in render_report(only_unknown)


def test_unseen_stops_link_to_last_exposure_without_fabricating_exit_location():
    facts={'elements':[{'element_id':'image','kind':'image','order_idx':0},
                       {'element_id':'text','kind':'text','order_idx':1},
                       {'element_id':'go','kind':'cta','order_idx':2}]}   # 못 본 참여 버튼 (미도달 종료는 참여 버튼이 있는 페이지에서만 생김)
    sessions=[{'persona_uuid':'a','end_type':'unseen','end_element_id':None}]
    events=[{'persona_uuid':'a','seq':3,'step':'1_see','outcome':'unseen','element_id':'text'},
            {'persona_uuid':'a','seq':1,'step':'1_see','outcome':'seen','element_id':'image'}]
    v=V.collect(facts,sessions,events,{})
    assert [r['seen'] for r in v['elements']]==[1,0,0]
    assert [r['ended'] for r in v['elements']]==[0,0,0]
    assert [r['reach_stopped_after'] for r in v['elements']]==[1,0,0]
    assert v['elements'][0]['exits']==1
    assert v['elements'][0]['exit_rate']==1
    html=V.render_map(v,'image')
    assert '참여 버튼 도달 전 이탈 1명' in html
    assert '정확한 이탈 위치는 기록되지 않았습니다' in html
    assert '1<small>명 이탈' in html


def test_reach_exits_affect_visible_rate_and_sort_without_double_counting():
    from pipo.app.element_picker import ordered_rows
    facts={'elements':[{'element_id':'image','kind':'image','order_idx':0},
                       {'element_id':'cta','kind':'cta','order_idx':1}]}
    sessions=[{'persona_uuid':str(i),'end_type':'unseen' if i<174 else 'convert_click',
               'end_element_id':None if i<174 else 'cta'} for i in range(1000)]
    events=[{'persona_uuid':str(i),'seq':0,'step':'1_see','outcome':'seen','element_id':'image'} for i in range(1000)]
    v=V.collect(facts,sessions,events,{})
    row=v['elements'][0]
    assert (row['ended'],row['exits'],row['exit_rate'])==(0,174,.174)
    assert ordered_rows(v['elements'],'','이탈 인원순')[0]['id']=='image'
    assert ordered_rows(v['elements'],'','이탈률순')[0]['id']=='image'
    assert '17.4%' in V.render_map(v,'image')
    model=build_report(facts,sessions,{'n_bots':1000})
    assert model['exited']==model['reach_exited']==174
    assert '참여 버튼 도달 전 이탈 <strong>174명</strong>' in render_report(model)
    # A recorded exact exit must not also be added as a last-exposure exit.
    sessions[0]['end_element_id']='image'
    v=V.collect(facts,sessions,events,{})
    assert v['elements'][0]['exits']==174


def test_original_capture_is_primary_and_crop_is_collapsed():
    source='data:image/png;base64,YQ=='
    facts={'elements':[{'element_id':'x','kind':'image','bbox':[400,1000,200,100],
                        'x_capture':{'image':source}}],
           'x_capture':{'pages':[{'page_index':0,'width':1440,'height':2000,'image':source}]}}
    html=V.render_map(V.collect(facts,[],[],{}))
    assert '<details class="v-context" open>' in html
    assert '<details class="v-zoom-crop">' in html
    assert html.index('v-context')<html.index('v-zoom-crop')
    assert V.page_region({'bbox':[1500,0,50,50]},facts['x_capture']['pages'][0]) is None
    assert V.page_region({'bbox':[float('nan'),0,50,50]},facts['x_capture']['pages'][0]) is None
    assert V.page_region({'bbox':[-10,0,50,50]},facts['x_capture']['pages'][0])==[0,0,40,50]


def test_auxiliary_button_is_unmodeled_instead_of_zero_click_claim():
    facts={'elements':[{'element_id':'share','kind':'button','label':'친구에게 공유하기','phase':'landing','interactive':False}]}
    sessions=[{'persona_uuid':'a','end_type':'deferred'}]
    events=[{'persona_uuid':'a','seq':1,'step':'1_see','outcome':'seen','element_id':'share'}]
    v=V.collect(facts,sessions,events,{})
    assert v['elements'][0]['click_unmodeled']
    html=V.render_map(v,'share')
    assert '클릭 시뮬레이션 미지원' in html
    assert '버튼 클릭 0명' not in html
    assert '1<small>명 도달' in html
