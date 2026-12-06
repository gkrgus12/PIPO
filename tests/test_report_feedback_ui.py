"""저장 결과 렌더링만 검증. 시뮬레이션은 실행하지 않음."""
from pathlib import Path
import json,os,socket,subprocess,sys,time,urllib.request
import pytest

ROOT=Path(__file__).parents[1]


@pytest.fixture(scope='module')
def report_page(tmp_path_factory):
    users=[str(i) for i in range(100)]
    data={'run':{'run_id':'qa','n_bots':100,'age_lo':25,'age_hi':34,'topic':'shopping','seed':7,'pool_version':'qa','config':{}},
          'facts':{'page_id':'qa','page_height_px':1000,'elements':[{'element_id':'join','label':'참여하기','kind':'cta','phase':'landing','order_idx':0,'bbox':[0,300,200,50]}]},
          'sessions':[{'persona_uuid':u,'submitted':i<40,'clicked':i<55,'end_type':'convert_click' if i<40 else 'deferred','end_element_id':'join','n_cta_judged':1} for i,u in enumerate(users)],
          'attrs':{u:{'age':20+i%50,'sex':'여자' if i%2 else '남자','in_target':i<80,'levels':{'T1':i%5+1},'trait_status':{'T1':'scored'}} for i,u in enumerate(users)}}
    events=[{'persona_uuid':u,'element_id':'join','seq':0,'step':'1_see','outcome':'seen'} for u in users]
    events += [{'persona_uuid':u,'element_id':'join','seq':1,'step':'5_decide','outcome':'click'} for u in users[:55]]
    events += [{'persona_uuid':u,'element_id':'join','seq':1,'step':'5_decide','outcome':'no_click'} for u in users[55:70]]
    events += [{'persona_uuid':u,'element_id':'join','seq':1,'step':'5_decide','outcome':'cta_op_failed'} for u in users[70:]]
    from PIL import Image
    import base64,io
    png=io.BytesIO();Image.new('RGB',(1440,2200),'#f7eabc').save(png,format='PNG')
    image='data:image/png;base64,'+base64.b64encode(png.getvalue()).decode()
    data['facts']['x_capture']={'resources_verified':True,'pages':[{'page_index':0,'width':1440,'height':2200,'image':image}]}
    data['facts']['elements'][0]['bbox']=[600,1600,240,70]
    data['facts']['elements'] += [{'element_id':f'extra{i}','kind':'text','text':f'안내 요소 {i:02}',
                                   'phase':'landing','order_idx':i,'bbox':[600,50*i,240,25]} for i in range(1,23)]
    data['facts']['elements'][5]['text']='긴 설명이 포함된 안내 문구의 전체 내용은 선택 후 상세에서 확인할 수 있습니다. '*4
    app=tmp_path_factory.mktemp('report_feedback')/'app.py'
    app.write_text('import sys,json\nsys.path.insert(0,'+repr(str(ROOT/'src'))+')\n'+
                   'import streamlit as st\nfrom pipo.app.shell import setup,header,introduction\nfrom pipo.app.visual_report import show\nsetup()\nif "qa_boot" not in st.session_state:\n st.session_state["qa_boot"]=True\n st.session_state["view"]={"db":"unused","run_id":"qa"}\n st.query_params["run"]="qa"\nheader(report=bool(st.session_state.get("view")))\ndata=json.loads('+repr(json.dumps(data))+')\nevents=json.loads('+repr(json.dumps(events))+')\nif st.session_state.get("view"):\n show(st.session_state["view"],lambda *a:data,lambda *a:events)\nelse:\n introduction()\n',encoding='utf-8')
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    p=subprocess.Popen([sys.executable,'-m','streamlit','run',str(app),f'--server.port={port}','--server.address=127.0.0.1','--server.headless=true','--browser.gatherUsageStats=false','--theme.primaryColor=#c6f24a'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    url=f'http://127.0.0.1:{port}'
    try:
        for _ in range(100):
            try:urllib.request.urlopen(url,timeout=.2).close();break
            except OSError:time.sleep(.1)
        else:pytest.fail('Report preview did not start')
        yield url
    finally:p.terminate();p.wait(timeout=10)


@pytest.mark.parametrize('width',[1440,390])
def test_report_shows_svg_and_keeps_whole_cohort_separate_from_filter(report_page,width):
    from playwright.sync_api import sync_playwright,expect
    with sync_playwright() as pw:
        b=pw.chromium.launch(headless=True);page=b.new_page(viewport={'width':width,'height':1000},color_scheme='dark')
        page.set_default_timeout(5000)
        page.goto(report_page)
        page.get_by_role('tab',name='사용자 행동 흐름',exact=True).click()
        expect(page.locator('.v-flow')).to_be_visible()
        assert page.locator('.v-flow path').count()>0
        page.get_by_role('tab',name='이탈 이유',exact=True).click()
        results=page.locator('.r-results');expect(results).to_contain_text('40명');expect(results).to_contain_text('60명')
        rate=page.locator('.r-conversion-rate')
        expect(rate).to_have_text('40.0%')
        reasons=page.get_by_role('region',name='전체 이탈 이유',exact=True)
        expect(reasons).to_contain_text('이탈 60명 기준')
        expect(reasons).to_contain_text('버튼 조작 실패')
        expect(reasons).to_contain_text('클릭 판단 후 미클릭')
        expect(page.get_by_role('region',name='이 요소의 이탈 이유',exact=True)).to_contain_text('이탈 60명 기준')
        assert rate.evaluate('e=>parseFloat(getComputedStyle(e).fontSize)')>=48
        assert rate.evaluate('e=>getComputedStyle(e).color')=='rgb(212, 255, 99)'
        page.get_by_text('시뮬레이션 참여자와 난수 조건',exact=True).click()
        expect(page.get_by_role('heading',name='시뮬레이션 참여자 100명')).to_be_visible()
        page.get_by_text('사용자 집단 필터',exact=True).click()
        page.get_by_test_id('stRadioGroup').get_by_text('타깃 연령',exact=True).click()
        expect(results).to_contain_text('분석 사용자 80명')
        expect(reasons).to_contain_text('이탈 40명 기준')
        expect(page.get_by_role('heading',name='시뮬레이션 참여자 100명')).to_be_visible()
        page.get_by_role('tab',name='집단별 결과',exact=True).click()
        page.locator('.st-key-report_group_tabs').get_by_text('디지털 숙련도',exact=True).click()
        expect(page.get_by_role('heading',name='디지털 숙련도별 전환 차이')).to_be_visible()
        expect(reasons).to_be_hidden()
        page.get_by_role('heading',name='디지털 숙련도별 전환 차이').scroll_into_view_if_needed()
        expect(results).to_be_in_viewport()
        assert page.locator('.st-key-report_metrics').evaluate('e=>getComputedStyle(e.parentElement).position')=='sticky'
        assert page.locator('.st-key-report_metrics').bounding_box()['y']>=0
        page.get_by_role('tab',name='이탈 이유',exact=True).click()
        page.wait_for_function('''()=>{const find=r=>r.querySelector('#capture-map')||[...r.querySelectorAll('*')].map(e=>e.shadowRoot).filter(Boolean).map(find).find(Boolean);const root=find(document);return root&&Math.abs(root.querySelector('.canvas').clientWidth-(root.clientWidth-4))<3;}''')
        save=page.get_by_role('button',name='리포트 다운로드',exact=True)
        back=page.get_by_role('button',name='새 분석으로 돌아가기',exact=True)
        records=page.get_by_text('계산 조건과 전체 기록',exact=True)
        expect(page.get_by_role('heading',name='리포트 저장',exact=True)).to_have_count(0)
        sb,bb,rb=save.bounding_box(),back.bounding_box(),records.bounding_box()
        assert abs(sb['width']-bb['width'])<2
        assert sb['y']<bb['y']<rb['y']
        if width==1440:page.get_by_role('button',name='PIPO',exact=True).click()
        else:back.click()
        expect(page.get_by_role('heading',name='페이지 분석',exact=True)).to_be_visible()
        assert 'run=' not in page.url
        b.close()


@pytest.mark.parametrize('width',[1440,390])
def test_chapters_pagination_and_original_capture_selection(report_page,width):
    from playwright.sync_api import sync_playwright,expect
    with sync_playwright() as pw:
        b=pw.chromium.launch(headless=True);page=b.new_page(viewport={'width':width,'height':1000},color_scheme='dark')
        page.set_default_timeout(8000);page.goto(report_page)
        expect(page.get_by_role('textbox',name='요소 검색')).to_have_count(0)
        for name in ['이탈 이유','사용자 행동 흐름','집단별 결과']:
            expect(page.get_by_role('tab',name=name,exact=True)).to_be_visible()
        expect(page.get_by_role('heading',name='요소별 분석',exact=True)).to_be_visible()
        expect(page.locator('.v-flow')).to_be_hidden()
        assert page.get_by_role('heading',name='원본 페이지에서 확인',exact=True).evaluate('e=>parseFloat(getComputedStyle(e).fontSize)')<28
        for name,suffix in [('페이지 분석 리포트','summary'),('전체 이탈 이유','reasons'),('요소별 분석','elements')]:
            page.get_by_role('heading',name=name,exact=True).scroll_into_view_if_needed()
            page.screenshot(path=str(ROOT.parent/'frontend-review/shots'/f'report-chapters-{width}-{suffix}.png'))
        rows=page.locator('.st-key-element_results')
        expect(rows.get_by_role('button')).to_have_count(10)
        heights=rows.locator('.element-row').evaluate_all('es=>es.map(e=>e.getBoundingClientRect().height)')
        assert len(heights)==10 and max(heights)-min(heights)<2
        assert rows.locator('.element-metric').count()==40
        rows.get_by_role('button').first.scroll_into_view_if_needed()
        page.screenshot(path=str(ROOT.parent/'frontend-review/shots'/f'element-table-{width}.png'))
        pager=page.locator('.st-key-element_pagination')
        pager.get_by_role('button',name='3',exact=True).click()
        expect(rows.get_by_role('button')).to_have_count(3)
        expect(pager.get_by_role('button')).to_have_count(3)
        current=pager.get_by_role('button',name='3',exact=True)
        assert current.evaluate('e=>getComputedStyle(e).backgroundColor')=='rgba(0, 0, 0, 0)'
        assert current.evaluate('e=>getComputedStyle(e).borderTopWidth')=='0px'
        # Paging the list does not silently change the selected CTA.
        region=page.locator('#capture-map button.selected')
        expect(region).to_have_attribute('aria-label','참여하기 / 클릭 55명 / 이탈 60명')
        page.get_by_role('button',name='원본 크기',exact=True).click()
        page.wait_for_function('''()=>{const find=r=>r.querySelector('#capture-map')||[...r.querySelectorAll('*')].map(e=>e.shadowRoot).filter(Boolean).map(find).find(Boolean);const root=find(document);if(!root)return false;const box=root.querySelector('.selected').getBoundingClientRect(),v=root.getBoundingClientRect();return box.top>=v.top&&box.bottom<=v.bottom&&box.left>=v.left&&box.right<=v.right;}''')
        assert page.locator('#capture-map .canvas').evaluate('e=>e.clientWidth')==1440
        page.get_by_role('button',name='전체 너비',exact=True).click()
        page.wait_for_function('''()=>{const find=r=>r.querySelector('#capture-map')||[...r.querySelectorAll('*')].map(e=>e.shadowRoot).filter(Boolean).map(find).find(Boolean);const root=find(document);return root&&root.querySelector('.canvas').clientWidth<=root.clientWidth;}''')
        page.get_by_role('button',name='안내 요소 15 / 클릭 0명 / 이탈 0명',exact=True).click()
        expect(page.locator('#capture-map button.selected')).to_have_attribute('aria-label','안내 요소 15 / 클릭 0명 / 이탈 0명')
        expect(rows.get_by_role('button',name='안내 요소 15 / 페이지 하단',exact=True)).to_be_visible()
        expect(pager.get_by_role('button',name='2',exact=True)).to_have_attribute('kind','primary')
        # The original viewer precedes the list, and remains linked both ways.
        assert page.locator('#capture-map').bounding_box()['y']<rows.bounding_box()['y']
        rows.get_by_role('button',name='안내 요소 14 / 페이지 하단',exact=True).click()
        expect(page.locator('#capture-map button.selected')).to_have_attribute('aria-label','안내 요소 14 / 클릭 0명 / 이탈 0명')
        page.get_by_role('tab',name='사용자 행동 흐름',exact=True).click()
        expect(page.locator('.v-flow')).to_be_visible()
        expect(rows).to_be_hidden()
        page.get_by_role('tab',name='집단별 결과',exact=True).click()
        expect(page.get_by_role('heading',name='연령대별 전환 차이',exact=True)).to_be_visible()
        page.get_by_role('tab',name='이탈 이유',exact=True).click()
        expect(rows.get_by_role('button',name='안내 요소 14 / 페이지 하단',exact=True)).to_have_attribute('aria-pressed','true')
        page.screenshot(path=str(ROOT.parent/'frontend-review/shots'/f'report-chapters-{width}.png'),full_page=True)
        b.close()
