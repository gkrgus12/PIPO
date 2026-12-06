"""정렬과 원본 선택에 연동되는 분석 요소 목록."""
import hashlib
import math
import unicodedata
import streamlit as st


def ordered_rows(rows,query,order):
    def norm(value):return unicodedata.normalize('NFC',str(value)).casefold()
    needle=norm(query).strip()
    found=[(i,r) for i,r in enumerate(rows) if needle in norm(r['name']+' '+r['position'])]
    if order in ('종료 인원순','이탈 인원순'):found.sort(key=lambda x:(-x[1].get('exits',x[1]['ended']),-x[1]['seen'],x[0]))
    elif order=='이탈률순':found.sort(key=lambda x:(-(x[1].get('exit_rate',x[1]['local_rate']) if x[1].get('exit_rate',x[1]['local_rate']) is not None else -1),-x[1]['seen'],x[0]))
    return [r for _,r in found]


def _choose(state_key,eid):
    st.session_state[state_key]=eid


def _set_page(key,page):
    st.session_state[key]=page


def show(rows,key):
    state_key='element_'+key
    valid={r['id'] for r in rows}
    if st.session_state.get(state_key) not in valid:
        st.session_state[state_key]=max(rows,key=lambda r:r.get('exits',r['ended']))['id']
    st.markdown('### 분석 요소 목록')
    query=''
    order=st.radio('정렬',['이탈 인원순','이탈률순','페이지순'],horizontal=True,key='element_order_'+key)
    found=ordered_rows(rows,query,order)
    st.caption(f'전체 {len(rows):,}개. 원본 페이지에서 선택한 요소가 목록에서도 선택됩니다. 이탈률은 해당 요소 도달 인원 기준입니다.')
    reach_stops=sum(r.get('reach_stopped_after',0) for r in rows)
    if reach_stops:st.caption(f'참여 버튼 도달 전 이탈 {reach_stops:,}명도 이탈 인원과 정렬에 포함합니다. 위치는 마지막 노출 요소 기준입니다.')
    if not found:
        st.info('검색 결과가 없습니다. 다른 이름이나 위치로 검색해 주세요.')
        return st.session_state[state_key]
    pages=math.ceil(len(found)/10)
    token=hashlib.sha256((query+'\0'+order).encode()).hexdigest()[:12]
    page_key='element_page_'+key+token
    focus=st.session_state.pop('element_focus_'+key,None)
    if focus in {r['id'] for r in found}:
        st.session_state[page_key]=next(i for i,r in enumerate(found) if r['id']==focus)//10+1
    page=min(max(int(st.session_state.get(page_key,1)),1),pages)
    from pipo.app.element_table import show as show_table
    with st.container(key='element_results'):
        picked=show_table(found[(page-1)*10:page*10],st.session_state[state_key],key='element_table_'+key)
        if picked in valid and picked!=st.session_state[state_key]:
            st.session_state[state_key]=picked
            st.rerun()
    if pages>1:
        start=((page-1)//10)*10+1
        numbers=list(range(start,min(pages,start+9)+1))
        with st.container(key='element_pagination'):
            before=1 if start>1 else 0
            after=1 if start+9<pages else 0
            columns=st.columns(len(numbers)+before+after)
            if before:columns[0].button('‹',key=page_key+'_prev',on_click=_set_page,args=(page_key,start-1),width='stretch',help='이전 페이지 묶음')
            for col,number in zip(columns[before:before+len(numbers)],numbers):
                col.button(str(number),type='primary' if number==page else 'secondary',key=page_key+'_'+str(number),on_click=_set_page,args=(page_key,number),width='stretch',help=f'{number}페이지')
            if after:columns[-1].button('›',key=page_key+'_next',on_click=_set_page,args=(page_key,start+10),width='stretch',help='다음 페이지 묶음')
    return st.session_state[state_key]
