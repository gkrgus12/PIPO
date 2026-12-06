"""단일 실행의 캡처·행동 경로·세그먼트 리포트."""
import logging
import streamlit as st
from pipo.report import tables as T
from pipo.report.presentation import build_report
from pipo.report import visuals as V
from pipo.app.report_view import CSS as BASE_CSS,render_report,chapter,report_parts


def show(view,load_run,load_events):
    try:
        data=load_run(view['db'],view['run_id']);events=load_events(view['db'],view['run_id'])
    except Exception:
        logging.exception('Visual report loading failed');st.error('저장된 분석 기록을 불러오지 못했습니다.');return
    key=view['run_id'];attrs=data['attrs']
    style='<style>'+BASE_CSS+V.CSS+'</style>'
    if data['facts'].get('x_capture') and not data['facts']['x_capture'].get('resources_verified'):
        st.warning('과거 캡처의 스타일 리소스가 검증되지 않았습니다. 이 결과는 보존용이며, 원본 HTML과 리소스로 다시 분석해 주세요.')
    from pipo.report.cohort_view import render as render_cohort
    cohort_html=render_cohort(data['sessions'],attrs,data['run'])
    with st.expander('시뮬레이션 참여자와 난수 조건'):
        st.html(style+'<article class="pipo-report">'+cohort_html+'</article>')
    with st.expander('사용자 집단 필터'):
        a,b=st.columns(2)
        target=a.radio('연령 범위',['전체 집단','타깃 연령','주변 연령'],horizontal=True,key='target_'+key)
        sexes=sorted({x.get('sex') for x in attrs.values() if x.get('sex')})
        sex=b.multiselect('성별',sexes,key='sex_'+key,placeholder='전체')
        ages=st.multiselect('연령대',sorted({V.age_group(x.get('age')) for x in attrs.values()}),key='ages_'+key,placeholder='전체')
        cols=st.columns(2);levels={}
        for i,axis in enumerate(T.AXES):
            levels[axis]=cols[i%2].multiselect(T.AXIS_KO[axis],[1,2,3,4,5],placeholder='전체',key=axis+key,
                                              help='페르소나 서술에서 추정한 설정 단계')
    selected=T.filter_sessions(data['sessions'],attrs,target={'전체 집단':None,'타깃 연령':'in','주변 연령':'out'}[target],
                                sexes=sex or None,levels=levels,unscored_axes=T.run_banner(data['run'])['unscored_axes'])
    if ages:selected=[s for s in selected if V.age_group((attrs.get(s['persona_uuid']) or {}).get('age')) in ages]
    group=target+(' / '+', '.join(sex) if sex else '')+(' / 연령대 조건' if ages else '')+(' / 성향 조건' if any(levels.values()) else '')
    model=build_report(data['facts'],selected,data['run'],group)
    style='<style>'+BASE_CSS+V.CSS+'</style>'
    visual=V.collect(data['facts'],selected,events,attrs,'age')
    if visual['exit_reasons']:model['top_reason']=visual['exit_reasons'][0]   # 맨 위: 인원이 가장 많은 이탈 사유
    base=render_report(model)
    parts=report_parts(base)
    st.html(style+parts['header'])
    with st.container(key='report_metrics'):
        st.html(style+parts['metrics'])
    from pipo.report.exit_reasons import render as render_reasons

    visual['cohort_html']=cohort_html
    from pipo.app.original_preview import warning as preview_warning
    visual['preview_warning']=preview_warning(view['db'],data['run'])
    options=[r['id'] for r in visual['elements']]
    selected_id=st.session_state.get('element_'+key);uid=None
    with st.container(key='report_sections'):
        exits_tab,flow_tab,groups_tab=st.tabs(['이탈 이유','사용자 행동 흐름','집단별 결과'],key='report_tabs_'+key)
    with exits_tab:
        st.html(style+'<article class="pipo-report">'+parts['location']+render_reasons(visual['exit_reasons'],title='전체 이탈 이유')+V.render_scroll(visual)+'</article>')
        with st.container(key='report_elements'):
            if options:
                from pipo.app.element_picker import show as pick_element
                st.html(style+'<article class="pipo-report">'+chapter('요소별 분석','원본에서 위치를 선택하고, 해당 요소의 도달과 종료 기록을 확인하세요.')+'</article>')
                pages=(data['facts'].get('x_capture') or {}).get('pages') or []
                if pages:
                    from pipo.app.page_map import select_on_capture
                    page_index=st.selectbox('캡처 페이지',range(len(pages)),format_func=lambda i:pages[i].get('title') or f'페이지 {i+1}',key='capture_page_'+key) if len(pages)>1 else 0
                    page=pages[page_index]
                    page_rows=[r for r in visual['elements'] if (r['element'].get('x_capture') or {}).get('page_index',r['element'].get('step_no') or 0)==page['page_index']]
                    page_options=[r['id'] for r in page_rows]
                    if page_options and st.session_state.get('element_'+key) not in page_options:
                        st.session_state['element_'+key]=max(page_rows,key=lambda r:r.get('exits',r['ended']))['id']
                    if page_options:
                        selected_id=st.session_state['element_'+key]
                        st.markdown('### 원본 페이지에서 확인')
                        st.caption('저장한 원본 HTML 화면에서 선택 요소의 위치를 확인합니다. 분석용 요소 캡처는 아래에서 따로 펼쳐 볼 수 있습니다.')
                        if visual['preview_warning']:st.warning(visual['preview_warning'])
                        picked=select_on_capture(page,page_rows,selected_id,key='map_'+key,viewport_h=(data['facts'].get('viewport') or {}).get('h') or 0)
                        if picked in page_options and picked!=selected_id:
                            st.session_state['element_'+key]=picked
                            st.session_state['element_focus_'+key]=picked
                            st.rerun()
                        selected_id=pick_element(page_rows,key)
                        st.html(style+'<article class="pipo-report">'+V.render_map(visual,selected_id,show_overview=False,context_shown=True)+'</article>')
                else:
                    selected_id=pick_element(visual['elements'],key)
                    st.html(style+'<article class="pipo-report">'+V.render_map(visual,selected_id)+'</article>')
    with flow_tab:
        from pipo.app.report_flow import show as show_flow
        show_flow(V.render_paths(visual),key='flow_'+key)
        if visual['paths']:
            with st.expander('사용자별 행동 보기'):
                path_index=st.selectbox('주요 경로',range(len(visual['paths'])),format_func=lambda i:f"{visual['paths'][i]['count']}명 / "+' → '.join(visual['paths'][i]['nodes']),key='path_'+key)
                path=visual['paths'][path_index]
                chosen_uid=st.selectbox('가상 사용자',path['uids'],format_func=lambda u:f"가상 사용자 {path['uids'].index(u)+1} / {(attrs.get(u) or {}).get('age','?')}세",key='bot_'+key)
                if st.toggle('행동 기록 표시',key='timeline_'+key):
                    uid=chosen_uid;st.html(style+'<article class="pipo-report">'+V.render_timeline(visual,uid)+'</article>')
    with groups_tab:
        st.html(style+'<article class="pipo-report">'+chapter('집단별 결과','연령대와 성향에 따라 전환 결과를 나눠 봅니다.')+'</article>')
        with st.container(key='report_group_tabs'):
            dimension=st.segmented_control('집단 구분',['age',*T.AXES],default='age',format_func=lambda x:'연령대' if x=='age' else T.AXIS_KO[x],key='dimension_'+key,label_visibility='collapsed') or 'age'
        visual['segments']=V.segment_rows(selected,attrs,dimension)
        visual['dimension']='연령대' if dimension=='age' else T.AXIS_KO[dimension]
        st.html(style+'<article class="pipo-report">'+V.render_segments(visual)+'</article>')
    st.divider()
    content=V.document(model,visual,selected_id,uid).encode('utf-8')
    st.download_button('리포트 다운로드',content,file_name=f'pipo-report-{key[:8]}.html',mime='text/html',
                       width='stretch',help='현재 선택한 집단의 분석 결과와 캡처를 HTML 파일로 저장')
    from pipo.app.navigation import new_analysis
    st.button('새 분석으로 돌아가기',width='stretch',on_click=new_analysis,key='report_new_analysis')
    with st.expander('계산 조건과 전체 기록'):
        st.caption(f"난수 재현 번호 {data['run']['seed']} / 봇 집단 {data['run'].get('pool_version')}")
        st.dataframe([{'구간':r['position'],'요소':r['name'],'도달':r['seen'],'이탈':r.get('exits',r['ended']),
                       '도달 전 이탈(마지막 노출 기준)':r.get('reach_stopped_after',0),'이탈률':r.get('exit_rate',r['local_rate'])} for r in visual['elements']],hide_index=True,width='stretch')
        for note in model['warnings']:st.caption(note)
