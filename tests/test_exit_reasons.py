from pipo.report import exit_reasons as R,visuals as V


def session(uid,end='deferred',target='cta',**kwargs):
    return {'persona_uuid':uid,'end_type':end,'end_element_id':target,**kwargs}


def event(uid,outcome,target='cta',seq=1):
    return {'persona_uuid':uid,'step':'5_decide','outcome':outcome,'element_id':target,'seq':seq}


def test_reasons_partition_exits_and_use_final_target_decision():
    sessions=[session('reach','unseen',None),session('fail'),session('no'),
              session('interest','exit_intent'),session('tired','exit_patience'),
              session('missing'),session('done','convert_click'),session('partial','pass_partial')]
    by_uid={'fail':[event('fail','no_click','other'),event('fail','cta_op_failed')],
            'no':[event('no','cta_op_failed',seq=1),event('no','no_click',seq=2)]}
    result=R.counts(sessions,by_uid)
    assert sum(r['count'] for r in result)==6
    assert {r['key']:r['count'] for r in result}==dict.fromkeys(['reach','operation','decision','intent','patience','deferred'],1)
    # Failure on an unrelated button must not become the final exit reason.
    assert R.classify(session('x'),[event('x','cta_op_failed','other')])=='deferred'


def test_element_reasons_follow_exit_and_last_exposure_and_filter_population():
    facts={'elements':[{'element_id':'image','kind':'image'},{'element_id':'cta','kind':'cta'}]}
    sessions=[session('reach','unseen',None),session('fail'),session('no'),session('done','convert_click')]
    events=[{'persona_uuid':'reach','element_id':'image','seq':0,'step':'1_see','outcome':'seen'},event('fail','cta_op_failed'),event('no','no_click')]
    v=V.collect(facts,sessions,events,{})
    image,cta=v['elements']
    assert image['reasons'][0]['key']=='reach'
    assert {r['key']:r['count'] for r in cta['reasons']}=={'operation':1,'decision':1}
    assert sum(r['count'] for r in v['exit_reasons'])==3
    filtered=V.collect(facts,sessions[1:2],events,{})
    assert [(r['key'],r['count']) for r in filtered['exit_reasons']]==[('operation',1)]
    assert '이 요소의 이탈 이유' in V.render_map(v,'cta')
    html=R.render(v['exit_reasons'])
    assert '이탈 3명 기준' in html and '33.3%' in html
    assert R.render([])==''


def test_export_contains_global_and_element_reasons(monkeypatch):
    from pipo.app import report_view
    monkeypatch.setattr(report_view,'render_report',lambda m:'<article class="pipo-report"><section class="r-section"></section><footer class="r-foot"></footer></article>')
    v=V.collect({'elements':[{'element_id':'cta','kind':'cta'}]},[session('a')],[event('a','no_click')],{})
    html=V.document({'n':1},v,'cta')
    assert '전체 이탈 이유' in html and '이 요소의 이탈 이유' in html
    assert '클릭 판단 후 미클릭' in html


def test_negative_drivers_show_recorded_factors_without_double_count_or_positive_effects():
    s=session('a','exit_intent')
    ev=[{'outcome':'privacy_burden','dM':-4},{'outcome':'privacy_burden','dM':-2},
        {'outcome':'purchase_burden','dM':3},{'outcome':'context_switch','dM':-1}]
    rows=R.counts([s],{'a':ev})
    assert rows[0]['count']==1
    assert rows[0]['drivers']==[{'name':'개인정보 입력 부담','count':1},{'name':'앱 설치·화면 전환 부담','count':1}]
    assert '감소가 기록된 요인' in R.render(rows)


def test_top_of_report_shows_largest_exit_reason_not_largest_element():
    """맨 위는 종료 인원이 가장 많은 요소가 아니라 인원이 가장 많은 이탈 사유 (요소 여러 개에 흩어진 사유도 1등이 됨)."""
    from pipo.report.presentation import build_report
    facts={'page_height_px':1000,'elements':[
        {'element_id':'cta','kind':'cta','label':'쿠폰 받기','phase':'landing','bbox':[0,100,10,10]},
        {'element_id':'f1','kind':'form','label':'이름 입력','phase':'funnel','step_no':1},
        {'element_id':'f2','kind':'form','label':'주소 입력','phase':'funnel','step_no':2},
        {'element_id':'f3','kind':'form','label':'약관 동의','phase':'funnel','step_no':3}]}
    # 요소 하나로는 cta(보류 4명)가 가장 많지만, 사유로는 진행 부담(2+2+1 = 5명)이 가장 많다
    sessions=[session(f'd{i}') for i in range(4)]
    sessions+=[session(f'p{i}','exit_patience',t,clicked=True) for i,t in enumerate(['f1','f1','f2','f2','f3'])]
    sessions+=[session('ok','convert_submit','f3',submitted=True,clicked=True)]
    events=[event(f'd{i}','no_click') for i in range(4)]
    events+=[{'persona_uuid':f'p{i}','step':'4_patience','outcome':'required_fields','element_id':'f1','seq':1,'dP':-1} for i in range(5)]
    v=V.collect(facts,sessions,events,{})
    top=v['exit_reasons'][0]
    assert (top['key'],top['count'])==('patience',5)
    assert top['location']['name']=='이름 입력' and top['location']['count']==2
    model=build_report(facts,sessions,{'n_bots':10})
    assert model['locations'][0]['id']=='cta'            # 요소 기준 1등은 그대로 (이탈 구간 상세용)
    html=V.document(model,v)
    start=html.index('<section class="r-exit-location">');head=html[start:html.index('</section>',start)]
    assert '가장 많은 이탈 사유' in head and '진행 부담 누적' in head and '5명' in head
    assert '선택 집단 10명 중' in head and '이탈 9명 중' in head
    assert '이름 입력' in head and '필수 입력 항목 5명' in head
    assert '이탈 원인이라는 뜻은 아닙니다' in head
    assert '쿠폰 받기' not in head


def _d20_report(doc):
    """엔진 v1.2로 합성 페이지를 돌려 리포트 재료를 만든다 (DB 없음)."""
    from test_engine_d20 import run_doc, BOTS
    from pipo.params import load_engine_params
    from pipo.report.presentation import build_report
    from conftest import ROOT
    params=load_engine_params((ROOT/'config/engine_params_v1.yaml').as_posix(),placeholders=True).values
    out=run_doc(doc,params);res=out[-1] if isinstance(out,tuple) else out
    v=V.collect(doc,res.sessions,res.events,{})
    return res,v,build_report(doc,res.sessions,{'n_bots':len(BOTS)})


def test_intent_exit_text_follows_the_kind_and_factors_count_only_after_the_last_judgment():
    """의향 이탈의 설명은 종류(넘어가는 버튼 / 끝)에 맞고, 요인은 마지막 판단 뒤에 깎인 것만 센다."""
    from test_engine_d20 import s4_doc
    res,v,_=_d20_report(s4_doc(s16=5))                       # 뒤 단계에 넘어가는 버튼이 있음: E5-REJUDGE-M
    row=next(r for r in v['exit_reasons'] if r['key']=='intent')
    kinds={R.intent_kind([e for e in res.events if e['persona_uuid']==s['persona_uuid']]) for s in res.sessions if s['end_type']=='exit_intent'}
    assert 'E5-REJUDGE-M' in kinds
    assert '다음으로 넘어가지 않았습니다' in row['description']
    assert row['drivers_label']=='마지막 판단 뒤 감소가 기록된 요인'
    assert [d['name'] for d in row['drivers']]==['개인정보 입력 부담']      # 클릭 전에 깎인 것은 섞이지 않음
    res,v,_=_d20_report(s4_doc(s16=5,submit_button=False))    # 버튼이 없음: 끝의 판단 E5-REJUDGE-END
    row=next(r for r in v['exit_reasons'] if r['key']=='intent')
    assert '제출하지 않았습니다' in row['description']
    assert row['location'] and row['location']['name']        # 종료 위치가 버튼이 아니어도 이름이 나옴
    mixed=R.intent_description({'E5-REJUDGE-M':5,'E5-EXIT-M':2})
    assert mixed=='참여 절차를 진행하다 참여 의향이 낮아져, 다음으로 넘어가지 않았습니다 (5명). 그 밖에 의향 값이 종료 기준에 도달 2명.'
    assert R.intent_description({'E5-EXIT-M':3})=='모델의 참여 의향 값이 종료 기준에 도달했습니다.'


def test_end_judgment_on_a_page_without_funnel_walk_is_shown_as_a_page_level_record():
    """참여 절차를 걷지 않은 페이지에서 끝의 판단으로 떠나면 종료 위치는 요소가 아니라 페이지 표시다. 리포트가 깨지지 않는다."""
    from test_engine_d20 import s4_doc
    from pipo.engine.walk import PAGE_ELEMENT
    doc=s4_doc(s16=5,in_place=True)
    res,v,model=_d20_report(doc)
    ended=[s for s in res.sessions if s['end_type']=='exit_intent' and s['end_element_id']==PAGE_ELEMENT]
    assert ended
    row=next(r for r in v['exit_reasons'] if r['key']=='intent')
    assert row['location']['name']=='페이지 전체'
    place=next(x for x in model['locations'] if x['id']==PAGE_ELEMENT)
    assert place['name']=='참여 버튼을 누른 뒤' and '페이지 첫인상' not in place['name']
    html=V.document(model,v)
    assert '제출하지 않았습니다' in html
    body=html.split('</style>',1)[1]
    assert PAGE_ELEMENT not in body                      # 내부 표시(@page)가 화면에 그대로 나오지 않음


def test_t7_axis_is_named_privacy_concern():
    from pipo.report.tables import AXIS_KO
    assert AXIS_KO['T7']=='개인정보 우려 성향'
