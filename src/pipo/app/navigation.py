"""로고와 하단 버튼의 공통 새 분석 이동."""
import streamlit as st


def new_analysis():
    st.session_state.pop('view',None)
    st.session_state.pop('error',None)
    future=st.session_state.pop('analysis_future',None)
    if future is not None:future.cancel()
    for key in ('analysis_job','analysis_started','analysis_draft','restore_analysis_draft','confirm'):
        st.session_state.pop(key,None)
    st.query_params.clear()
