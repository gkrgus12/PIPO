import io
import zipfile
from pathlib import Path
import pytest
from streamlit.testing.v1 import AppTest
from pipo.app.analysis_input import save_html


class Upload:
    def __init__(self,name,data):self.name=name;self.data=data
    def getvalue(self):return self.data


def package(entries):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w') as z:
        for name,data in entries.items():z.writestr(name,data)
    return Upload('site.zip',buf.getvalue())


def test_package_preserves_relative_assets_and_page_order(tmp_path):
    files=package({'1_step/order.html':'<button>완료</button>','0_landing/index.html':'<link rel="stylesheet" href="page_files/style.css"><p>안내</p>',
                   '0_landing/page_files/style.css':'p{color:black}'})
    sources=save_html([files],tmp_path/'db.duckdb')
    assert len(sources)==2 and '0_landing' in sources[0].ref
    from pathlib import Path
    assert (Path(sources[0].ref).parent/'page_files/style.css').is_file()


def test_package_rejects_parent_paths_before_writing(tmp_path):
    with pytest.raises(ValueError,match='파일 경로'):
        save_html([package({'../outside.css':'body{}','index.html':'<p>안내</p>'})],tmp_path/'db.duckdb')
    assert not (tmp_path/'uploads').exists()


def test_mac_metadata_does_not_become_an_html_page(tmp_path):
    apple_double=b'\x00\x05\x16\x07'+bytes(41)+b'\x90'
    entries={'index.html':'<p>정상 페이지</p>','__MACOSX/._index.html':apple_double,
             '._other.html':apple_double,'__MACOSX/._files/style.css':apple_double}
    sources=save_html([package(entries)],tmp_path/'db.duckdb')
    assert len(sources)==1
    assert not (Path(sources[0].ref).parent/'__MACOSX').exists()


def test_mac_legacy_utf8_zip_names_load_saved_korean_css(tmp_path):
    import unicodedata
    from pipo.harness import extract_page
    # macOS에서 관찰한 UTF-8 이름 / 플래그 누락과 분해형 한글 경로 재현.
    class MacInfo(zipfile.ZipInfo):
        def _encodeFilenameFlags(self):
            return self.filename.encode('utf-8'), self.flag_bits & ~0x800
    name=unicodedata.normalize('NFD','프로모션')
    buf=io.BytesIO()
    html=f'<meta charset="utf-8"><link rel="stylesheet" href="./{name}_files/style.css"><h1>가입 혜택</h1><button id="join">참여하기</button>'
    with zipfile.ZipFile(buf,'w') as z:
        z.writestr(MacInfo(name+'.html'),html)
        z.writestr(MacInfo(name+'_files/style.css'),'h1{height:200px}button{width:240px;height:80px}')
        z.writestr(MacInfo('__MACOSX/._'+name+'.html'),b'\x00\x05\x16\x07'+bytes(41)+b'\x90')
    sources=save_html([Upload('mac.zip',buf.getvalue())],tmp_path/'db.duckdb')
    assert len(sources)==1
    assert Path(sources[0].ref).name=='프로모션.html'
    assert (Path(sources[0].ref).parent/'프로모션_files/style.css').exists()
    facts=extract_page(sources)
    assert facts['x_capture']['resources_verified']
    assert next(e for e in facts['elements'] if e['element_id']=='join')['bbox'][2]>=240


def test_first_screen_has_only_three_analysis_inputs_and_discards_old_mode():
    code="""from pipo.app.analysis_input import show
show('/tmp/not-used.duckdb',lambda db:{'pools':[]},lambda:None,lambda:42)
"""
    app=AppTest.from_string(code).run()
    assert not app.exception
    assert not app.radio and [x.label for x in app.select_slider]==['봇 수']   # 옛 분석 방식 고르기는 없고, 봇 수는 드래그 막대
    labels=[x.label for x in app.get('file_uploader')]
    assert labels==['HTML 입력']
    assert any(x.label=='주제 입력' for x in app.selectbox)
    assert any(x.label=='타깃 입력' for x in app.slider)
    app.session_state['compare_mode']=True
    app.session_state['analysis_mode']='기존 비교 분석'
    app.run()
    assert not app.exception
    assert [x.label for x in app.get('file_uploader')]==['HTML 입력']
    assert any(x.label=='타깃 입력' for x in app.slider)
