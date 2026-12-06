"""시작 페이지 안내, 단일 연령, 비활성 버튼의 실제 브라우저 동작."""
from pathlib import Path
import socket, subprocess, sys, time, urllib.request, os
import pytest

ROOT = Path(__file__).parents[1]


@pytest.fixture(scope='module')
def start_page(tmp_path_factory):
    app=tmp_path_factory.mktemp('start_feedback')/'app.py'
    app.write_text('import sys\nsys.path.insert(0,'+repr(str(ROOT/'src'))+')\n'+'''
import streamlit as st
from pipo.app.shell import setup,header,introduction
from pipo.app.analysis_input import show
setup(); header(); introduction()
if 'analysis_age' not in st.session_state: st.session_state['analysis_age']=(49,49)
show('/unused.duckdb',lambda db:{'pools':[{'topics':['shopping']}]},lambda:None,lambda:42)
''',encoding='utf-8')
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    p=subprocess.Popen([sys.executable,'-m','streamlit','run',str(app),f'--server.port={port}','--server.address=127.0.0.1','--server.headless=true','--browser.gatherUsageStats=false'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    url=f'http://127.0.0.1:{port}'
    try:
        for _ in range(100):
            try:urllib.request.urlopen(url,timeout=.2).close();break
            except OSError:time.sleep(.1)
        else:pytest.fail('Start page did not start')
        yield url
    finally:
        p.terminate();p.wait(timeout=10)


@pytest.mark.parametrize('width,scheme',[(1440,'dark'),(390,'dark'),(390,'light')])
def test_guide_age_and_disabled_button(start_page,width,scheme):
    from playwright.sync_api import sync_playwright,expect
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        page=browser.new_page(viewport={'width':width,'height':950},color_scheme=scheme)
        page.goto(start_page)
        button=page.get_by_role('button',name='분석 시작',exact=True)
        expect(button).to_be_disabled()
        expect(page.get_by_text('HTML, HTM은 파일당 5MB, ZIP은 35MB까지',exact=True)).to_have_count(0)
        values=page.get_by_test_id('stSliderThumbValue')
        assert [v.inner_text() for v in values.all() if v.is_visible()]==['49세','1,000명']   # 타깃 연령, 봇 수 막대
        style='e=>{const s=getComputedStyle(e);return [s.backgroundColor,s.color,s.borderColor,s.filter,s.transform,s.cursor]}'
        before=button.evaluate(style);button.hover();assert button.evaluate(style)==before
        page.get_by_role('button',name='파일 준비 안내',exact=True).click()
        dialog=page.get_by_role('dialog');expect(dialog).to_be_visible()
        headings=dialog.get_by_role('heading').all_text_contents()
        assert headings.index('용량 제한') < headings.index('준비 방법') < headings.index('사진으로 따라 하기')
        expect(dialog.locator('[data-testid="stImage"] img')).to_have_count(3)
        page.wait_for_function("Array.from(document.querySelectorAll('[role=dialog] [data-testid=stImage] img')).every(i=>i.complete&&i.naturalWidth>0)")
        assert dialog.evaluate('e=>e.scrollWidth<=e.clientWidth+1')
        browser.close()
