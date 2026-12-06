import io,os,zipfile
from pathlib import Path
import pytest
from pipo.app.analysis_input import StoredUpload,save_html
from pipo.paths import filesystem_path


def test_long_package_paths_preserve_css_and_images(tmp_path):
    from PIL import Image
    from pipo.harness import extract_page
    folder='a_saved_web_page_with_a_very_long_descriptive_title_'*2+'_files'
    picture='product_with_a_very_long_descriptive_filename_'*3+'.png'
    png=io.BytesIO();Image.new('RGB',(80,40),'blue').save(png,format='PNG')
    raw=io.BytesIO()
    with zipfile.ZipFile(raw,'w') as z:
        z.writestr('index.html',f'<meta charset="utf-8"><link rel="stylesheet" href="{folder}/style.css"><p id="hidden">hidden</p><img src="{folder}/{picture}" width="80" height="40"><button id="join">참여하기</button>')
        z.writestr(folder+'/style.css','#hidden{display:none}button{width:160px;height:50px}')
        z.writestr(folder+'/'+picture,png.getvalue())
    sources=save_html([StoredUpload('long.zip',raw.getvalue())],tmp_path/'db.duckdb')
    root=Path(sources[0].ref).parent
    assert (root/folder/picture).read_bytes()==png.getvalue()
    assert len(str(root/folder/picture))>260
    facts=extract_page(sources)
    assert facts['x_capture']['resources_verified']
    assert not any(e['element_id']=='hidden' for e in facts['elements'])
    assert any(e['element_id']=='join' for e in facts['elements'])
    assert not any('불러오지 못했' in w for w in facts.get('warnings',[]))


@pytest.mark.skipif(os.name!='nt',reason='Windows extended paths')
def test_windows_extended_path_is_idempotent_and_root_check_still_works(tmp_path):
    root=filesystem_path(tmp_path)
    assert str(root).startswith('\\\\?\\')
    assert filesystem_path(root)==root
    assert (root/'asset.css').resolve().is_relative_to(root.resolve())
    assert not (root/'..'/'outside.css').resolve().is_relative_to(root.resolve())
