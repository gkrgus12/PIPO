"""실제 네이티브 컨트롤의 펼침·선택·안내 대비 회귀 검사."""
from pathlib import Path
import os,socket,subprocess,sys,time,urllib.request
import pytest

ROOT=Path(__file__).parents[1]


@pytest.fixture(scope='module')
def control_page(tmp_path_factory):
    pytest.importorskip('streamlit')
    pw=pytest.importorskip('playwright.sync_api')
    with pw.sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():pytest.skip('Chromium runtime not installed')
    app=tmp_path_factory.mktemp('control_app')/'app.py'
    app.write_text('import sys\nsys.path.insert(0,'+repr(str(ROOT/'src'))+')\n'+'''
import streamlit as st
from pipo.app.shell import setup
setup()
with st.expander('파일 준비 안내'):
    st.markdown('HTML과 CSS 파일을 함께 준비해 주세요.')
    st.caption('파일 형식 안내')
with st.expander('리포트 필터',expanded=True):
    st.selectbox('요소',['페이지 상단','참여 버튼'])
    st.multiselect('성별',['남자','여자'],default=['여자'])
st.button('열기')
st.download_button('리포트 다운로드',b'theme-check')
st.info('준비 안내')
st.warning('주의 안내')
st.error('오류 안내')
''',encoding='utf-8')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    process=subprocess.Popen([sys.executable,'-m','streamlit','run',str(app),'--server.address=127.0.0.1',
           f'--server.port={port}','--server.headless=true','--browser.gatherUsageStats=false'],
           cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
           creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    url=f'http://127.0.0.1:{port}'
    try:
        for _ in range(100):
            if process.poll() is not None:pytest.fail('Control test app failed to start')
            try:
                urllib.request.urlopen(url,timeout=.2).close();break
            except OSError:time.sleep(.1)
        else:pytest.fail('Control test app startup timeout')
        yield url
    finally:
        process.terminate()
        try:process.wait(timeout=5)
        except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)


def contrast(locator):
    fg,bg,opacity=locator.evaluate('''e=>{let n=e,bg=null,opacity=1;const fg=getComputedStyle(e).color;while(n){const s=getComputedStyle(n);opacity*=Number(s.opacity);if(!bg&&s.backgroundColor!=='rgba(0, 0, 0, 0)')bg=s.backgroundColor;n=n.parentElement;}return [fg,bg,opacity];}''')
    import re
    def rgb(s):return [float(x) for x in re.findall(r'[\d.]+',s)[:3]]
    a,b=rgb(fg),rgb(bg);a=[x*opacity+y*(1-opacity) for x,y in zip(a,b)]
    def lum(v):
        v=[x/255 for x in v];v=[x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4 for x in v]
        return sum(x*w for x,w in zip(v,[.2126,.7152,.0722]))
    x,y=sorted([lum(a),lum(b)])
    return (y+.05)/(x+.05)


@pytest.mark.parametrize('scheme',['dark','light'])
def test_native_controls_keep_readable_text_when_open_selected_or_focused(control_page,scheme):
    from playwright.sync_api import sync_playwright,expect
    with sync_playwright() as p:
        b=p.chromium.launch(headless=True);page=b.new_page(color_scheme=scheme,viewport={'width':1200,'height':1000})
        try:
            page.goto(control_page)
            page.get_by_text('파일 준비 안내',exact=True).click()
            summary=page.locator('summary').first
            expect(summary).to_have_css('background-color','rgb(32, 32, 32)' if scheme=='dark' else 'rgb(255, 255, 255)')
            for target in [summary,page.get_by_text('HTML과 CSS 파일을 함께 준비해 주세요.',exact=True),
                           page.get_by_text('파일 형식 안내',exact=True),page.get_by_role('combobox',name='요소'),
                           page.get_by_role('button',name='열기',exact=True),page.get_by_role('button',name='리포트 다운로드',exact=True),
                           page.get_by_text('준비 안내',exact=True),page.get_by_text('주의 안내',exact=True),page.get_by_text('오류 안내',exact=True),
                           page.locator('[data-tag]').last]:
                assert contrast(target)>=4.5,target.inner_text() or target.get_attribute('aria-label')
            page.get_by_role('combobox',name='요소').click()
            expect(page.get_by_role('option').first).to_be_visible()
            page.wait_for_function('''()=>{let n=document.querySelector('[role="listbox"]');if(!n)return false;while(n){if(Number(getComputedStyle(n).opacity)<.999)return false;n=n.parentElement;}return true;}''')
            assert contrast(page.get_by_role('option').first)>=4.5
            page.keyboard.press('Escape')
            page.get_by_role('button',name='열기',exact=True).focus()
            assert contrast(page.get_by_role('button',name='열기',exact=True))>=4.5
            page.set_viewport_size({'width':390,'height':844})
            assert page.locator('body').evaluate('e=>e.scrollWidth<=e.clientWidth')
        finally:b.close()
