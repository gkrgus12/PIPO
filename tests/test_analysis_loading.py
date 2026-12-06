"""분석 로딩 화면 전환과 실패 후 입력 보존. 실제 엔진은 실행하지 않음."""
from pathlib import Path
import os,socket,subprocess,sys,time,urllib.request
import pytest

ROOT=Path(__file__).parents[1]


@pytest.fixture(scope='module')
def loading_app(tmp_path_factory):
    folder=tmp_path_factory.mktemp('loading_ui');app=folder/'app.py'
    app.write_text('import sys\nsys.path.insert(0,'+repr(str(ROOT/'src'))+')\n'+'''
import time
from types import SimpleNamespace
import streamlit as st
from pipo.app.shell import setup,header,introduction
from pipo.app import analysis_input as A
from pipo import store
store.open_store=lambda *args:SimpleNamespace(close=lambda:None)
from pipo.app import confirm_facts
def fake(req,repo):
    time.sleep(2)
    assert all(p.facts_override for p in req.pages)   # 계산 단계는 읽어 둔 요소 사실을 그대로 씀
    assert req.facts_patch is None
    if st_topic[0]=='game':raise ValueError('시험 오류: 계산을 마치지 못했습니다.')
    return SimpleNamespace(run_id='preview-result')
def fake_extract(sources,viewport,*a,**k):
    time.sleep(2)
    if st_topic[0]=='game' and job.get('confirm',True):raise ValueError('시험 오류: 파일을 확인해 주세요.')
    els=[] if 'no-cta' in str(sources[0].ref) else [{'element_id':'go','order_idx':0,'phase':'landing','kind':'cta','label':'test','bbox':[0,0,200,50]}]
    return {'schema_version':'v1','page_id':'loading-test','viewport':{'w':1440,'h':900},'page_height_px':900,'elements':els}
st_topic=[None]
A.run_simulation=fake
A.harness_adapter.extract=fake_extract
job=st.session_state.get('analysis_job')
if job:st_topic[0]=job['topic']
setup();header(report=bool(st.session_state.get('view')) or bool(job))
if job:A.run_pending(lambda:None)
elif st.session_state.get('view'):st.title('리포트 준비 완료')
elif st.session_state.get('confirm'):confirm_facts.show(st.session_state['confirm'])
else:
    area=st.empty()
    with area.container():
        introduction()
        A.show('''+repr(str(folder/'db.duckdb'))+''',lambda db:{'pools':[{'topics':['shopping','game']}]},lambda:None,lambda:42,workspace=area)
        if st.session_state.get('error'):st.error(st.session_state['error'])
''',encoding='utf-8')
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    p=subprocess.Popen([sys.executable,'-m','streamlit','run',str(app),f'--server.port={port}','--server.address=127.0.0.1','--server.headless=true','--browser.gatherUsageStats=false'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    url=f'http://127.0.0.1:{port}'
    try:
        for _ in range(100):
            try:urllib.request.urlopen(url,timeout=.2).close();break
            except OSError:time.sleep(.1)
        else:pytest.fail('Loading preview did not start')
        yield url
    finally:p.terminate();p.wait(timeout=10)


@pytest.mark.parametrize('topic,success',[('쇼핑',True),('게임',False)])
def test_loading_replaces_inputs_and_failure_preserves_file(loading_app,topic,success):
    from playwright.sync_api import sync_playwright,expect
    with sync_playwright() as pw:
        b=pw.chromium.launch(headless=True);page=b.new_page(viewport={'width':1280,'height':900})
        page.goto(loading_app)
        page.locator('input[type=file]').set_input_files({'name':'loading-test.html','mimeType':'text/html','buffer':b'<button>test</button>'})
        page.get_by_role('combobox',name='주제 입력').click()
        page.get_by_role('option',name=topic,exact=True).click()
        page.get_by_role('button',name='분석 시작',exact=True).click()
        expect(page.get_by_role('heading',name='페이지를 분석 중입니다',exact=True)).to_be_visible()
        expect(page.get_by_role('region',name='HTML 입력')).to_have_count(0)
        expect(page.get_by_role('progressbar')).not_to_have_attribute('aria-valuenow')
        if success:
            expect(page.get_by_role('heading',name='사실 확인',exact=True)).to_be_visible(timeout=10000)
            page.get_by_role('button',name='확인 없이 바로 분석',exact=True).click()
            expect(page.get_by_role('heading',name='페이지를 분석 중입니다',exact=True)).to_be_visible()
            expect(page.get_by_role('heading',name='리포트 준비 완료')).to_be_visible(timeout=10000)
        else:
            expect(page.get_by_text('시험 오류: 파일을 확인해 주세요.',exact=True)).to_be_visible(timeout=10000)
            expect(page.get_by_text('이전에 선택한 파일: loading-test.html',exact=True)).to_be_visible()
            expect(page.get_by_role('button',name='분석 시작',exact=True)).to_be_enabled()
        b.close()


@pytest.mark.parametrize('topic,success',[('쇼핑',True),('게임',False)])
def test_confirm_off_goes_straight_to_calculation_and_keeps_the_choice_after_an_error(loading_app,topic,success):
    """사실 확인을 끄면 확인 화면 없이 계산으로 넘어간다. 계산에서 멈추면 입력 화면으로 돌아오고 고른 값이 남는다."""
    from playwright.sync_api import sync_playwright,expect
    with sync_playwright() as pw:
        b=pw.chromium.launch(headless=True);page=b.new_page(viewport={'width':1280,'height':900})
        page.goto(loading_app)
        page.locator('input[type=file]').set_input_files({'name':'loading-test.html','mimeType':'text/html','buffer':b'<button>test</button>'})
        page.get_by_role('combobox',name='주제 입력').click()
        page.get_by_role('option',name=topic,exact=True).click()
        box=page.get_by_role('checkbox',name='분석 전에 자동으로 못 읽은 항목을 직접 확인하기')
        expect(box).to_be_checked()                                   # 기본은 켜짐
        page.get_by_text('분석 전에 자동으로 못 읽은 항목을 직접 확인하기',exact=True).click()
        expect(box).not_to_be_checked()
        seen=[]
        page.on('framenavigated',lambda f:None)
        page.get_by_role('button',name='분석 시작',exact=True).click()
        expect(page.get_by_text('페이지를 다 읽으면 바로 계산하고 리포트가 열립니다.',exact=True)).to_be_visible()
        end=page.get_by_role('heading',name='리포트 준비 완료') if success else page.get_by_text('시험 오류: 계산을 마치지 못했습니다.',exact=True)
        deadline=time.monotonic()+15
        while time.monotonic()<deadline and not end.is_visible():
            seen.append(page.get_by_role('heading',name='사실 확인',exact=True).count());page.wait_for_timeout(100)
        expect(end).to_be_visible()
        assert not any(seen)                                          # 사실 확인 화면이 한 번도 열리지 않음
        if not success:
            expect(page.get_by_text('이전에 선택한 파일: loading-test.html',exact=True)).to_be_visible()
            expect(page.get_by_role('checkbox',name='분석 전에 자동으로 못 읽은 항목을 직접 확인하기')).not_to_be_checked()
        b.close()


def test_confirm_off_without_participation_button_stops_before_calculation(loading_app):
    """사실 확인을 끈 채 참여 버튼이 0개면 계산하지 않고, 입력 화면에서 사실 확인을 켜도록 알린다. 고른 값은 남는다."""
    from playwright.sync_api import sync_playwright,expect
    with sync_playwright() as pw:
        b=pw.chromium.launch(headless=True);page=b.new_page(viewport={'width':1280,'height':900})
        page.goto(loading_app)
        page.locator('input[type=file]').set_input_files({'name':'no-cta.html','mimeType':'text/html','buffer':b'<p>test</p>'})
        page.get_by_role('combobox',name='주제 입력').click()
        page.get_by_role('option',name='쇼핑',exact=True).click()
        page.get_by_text('분석 전에 자동으로 못 읽은 항목을 직접 확인하기',exact=True).click()
        page.get_by_role('button',name='분석 시작',exact=True).click()
        expect(page.get_by_text('참여 버튼을 찾지 못했습니다. 이대로는 참여 완료를 계산할 수 없어 분석을 시작하지 않았습니다.',exact=False)).to_be_visible(timeout=15000)
        expect(page.get_by_role('heading',name='리포트 준비 완료')).to_have_count(0)
        expect(page.get_by_text('이전에 선택한 파일: no-cta.html',exact=True)).to_be_visible()
        expect(page.get_by_role('button',name='분석 시작',exact=True)).to_be_enabled()
        b.close()


def test_report_top_says_which_unconfirmed_items_were_left_out():
    from pipo.report.presentation import build_report
    from pipo.app.report_view import render_report
    facts={'elements':[{'element_id':'cta','kind':'cta','phase':'landing','order_idx':0,'label':'참여'}],'page_height_px':900,'viewport':{'w':1440,'h':900}}
    sessions=[{'persona_uuid':str(i),'submitted':False,'clicked':True,'end_type':'convert_click','end_element_id':'cta'} for i in range(4)]
    warning='원본 미확인 슬롯(못 잰 슬롯, 효과 없이 계산): S09, S19'
    run={'n_bots':4,'config':{'warnings':[warning],'engine_info':{'unconfirmed_slots':['S09','S19']}}}
    model=build_report(facts,sessions,run);html=render_report(model)
    top=html[:html.index('</header>')]
    assert '자동으로도, 직접 입력으로도 확인하지 못한 항목 2개는 계산에서 빠졌습니다.' in top
    assert '참여에 필요한 최소 지출, 참여 조건의 수' in top and '직접 확인한 사실' not in top
    assert 'S09(참여에 필요한 최소 지출), S19(참여 조건의 수)' in html[html.index('계산 조건 및 기록'):]   # 아래 기록은 번호 옆에 이름
    assert run['config']['warnings']==[warning]                    # 저장된 경고 문구는 그대로
    run['config']['warnings'].append('사람이 입력한 사실 7개를 덧붙였습니다.')
    assert '직접 확인한 사실 7개' in render_report(build_report(facts,sessions,run))
    assert 'r-facts-note' not in render_report(build_report(facts,sessions,{'n_bots':4}))
