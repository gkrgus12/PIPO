"""브라우저의 단일 파일 저장본(.mhtml)을 받는다. 페이지는 전부 직접 만든 작은 합성 페이지.

.mhtml은 업로드 폴더에 `<이름>.html`과 `<이름>_files/`로 풀어 놓고(pipo.mhtml), 그 뒤는 하네스가 HTML 저장본과 똑같이 읽는다.
브라우저로 찍는 테스트는 합성 페이지를 Playwright Chromium에서 열어(직접 만든 페이지라 스크립트 실행) 단일 파일로 저장한다.
주소 site.invalid는 route가 안에서 내려 주는 가짜 주소라 밖으로 나가는 요청이 없다.
"""
import base64
import io
import json
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from pipo import mhtml
from pipo.app.analysis_input import StoredUpload, save_html

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==')
SITE = 'https://site.invalid/ev/'
HEAD = '<!doctype html><html><head><meta charset="utf-8"><title>합성</title>'


def build(parts, url=SITE + 'index.html', boundary='----합성경계'.encode('ascii', 'ignore').decode() + '----BOUNDARY----'):
    """손으로 만든 .mhtml. parts = [(Content-Type, Content-Location, 본문 bytes, Content-ID 또는 None), ...]"""
    out = [f'From: <Saved by Test>\r\nSnapshot-Content-Location: {url}\r\nSubject: test\r\nMIME-Version: 1.0\r\n'
           f'Content-Type: multipart/related;\r\n\ttype="text/html";\r\n\tboundary="{boundary}"\r\n\r\n']
    for ctype, location, body, cid in parts:
        out.append(f'\r\n--{boundary}\r\nContent-Type: {ctype}\r\n' + (f'Content-ID: <{cid}>\r\n' if cid else '')
                   + f'Content-Transfer-Encoding: base64\r\nContent-Location: {location}\r\n\r\n'
                   + base64.encodebytes(body).decode().replace('\n', '\r\n'))
    out.append(f'\r\n--{boundary}--\r\n')
    return ''.join(out).encode()


def simple(body='<h1 class="t">겨울 이벤트</h1><a id="go" class="btn" href="https://site.invalid/ev/next.html">신청하기</a>', extra=()):
    html = (HEAD + '<link rel="stylesheet" href="cid:css-1@mhtml.blink"><link rel="stylesheet" href="https://site.invalid/ev/css/site.css"></head>'
            f'<body>{body}</body></html>').encode()
    return build([('text/html', SITE + 'index.html', html, 'frame-1@mhtml.blink'),
                  ('text/css', 'cid:css-1@mhtml.blink', b'.t{font-size:40px}', None),
                  ('text/css', SITE + 'css/site.css', b'.btn{display:inline-block;width:300px;height:60px;background:url("../img/bg.png")}', None),
                  ('image/png', SITE + 'img/bg.png', PNG, None), *extra])


@pytest.fixture(scope='module')
def browser_available():
    pw = pytest.importorskip('playwright.sync_api')
    with pw.sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():
            pytest.skip('Chromium runtime not installed')


def snapshot(site, path='index.html', probe=None):
    """합성 사이트(경로 -> (종류, 본문))를 Chromium에서 열어 (.mhtml bytes, 화면에서 잰 값, 스크립트 실행 뒤의 문서 글)."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={'width': 1440, 'height': 900}, device_scale_factor=1)

        def serve(route):
            u = urlsplit(route.request.url)
            hit = site.get(u.path.removeprefix('/ev/')) if u.hostname == 'site.invalid' else None
            if hit:
                route.fulfill(status=200, content_type=hit[0], body=hit[1])
            else:
                route.abort()
        page.route('**/*', serve)
        page.goto(SITE + path)
        seen = page.evaluate(probe) if probe else None
        data = page.context.new_cdp_session(page).send('Page.captureSnapshot', {'format': 'mhtml'})['data']
        text = page.content()
        browser.close()
    return data.encode('utf-8'), seen, text


def read(tmp_path, files):
    from pipo.harness import extract_page
    sources = save_html([StoredUpload(n, d) for n, d in files], tmp_path / 'db.duckdb')
    return sources, extract_page(sources, (1440, 900))


BOX = "() => {const r=document.querySelector('#go').getBoundingClientRect(); return [r.x, r.y, r.width, r.height]}"
CARDS = ''.join(f'<div class="card k{i}"><p class="card-t t{i}">혜택 {i}</p></div>' for i in range(8))


# ---------- 풀어 놓기 (브라우저 없이) ----------

def test_unpack_writes_html_and_renamed_files_and_rewrites_only_bundled_addresses(tmp_path):
    body = ('<h1 class="t" style="background:url(img/bg.png)">제목</h1><img src="https://site.invalid/ev/img/bg.png" alt="그림">'
            '<img src="https://site.invalid/ev/img/none.png" alt="없음"><a id="go" href="https://site.invalid/ev/next.html">신청하기</a>'
            '<form action="https://site.invalid/ev/send"><button>보내기</button></form><iframe src="cid:frame-2@mhtml.blink"></iframe>')
    data = simple(body, extra=[('text/html', SITE + 'frame.html', b'<p>inner</p>', 'frame-2@mhtml.blink'),
                               ('application/javascript', SITE + 'app.js', b'document.body.innerHTML=""', None)])
    page = mhtml.unpack(data, tmp_path, 'page.mhtml')
    assert page == tmp_path / 'page.mhtml.html'
    assert sorted(p.name for p in (tmp_path / 'page.mhtml_files').iterdir()) == ['r0001.css', 'r0002.css', 'r0003.png']   # 스크립트·안쪽 문서는 풀지 않음
    html = page.read_text(encoding='utf-8-sig')
    assert html.startswith('<!doctype html>\n<!-- saved from url=(0034)https://site.invalid/ev/index.html -->')    # 원래 주소: HTML 저장과 같은 주석
    assert 'href="page.mhtml_files/r0001.css"' in html and 'href="page.mhtml_files/r0002.css"' in html
    assert 'src="page.mhtml_files/r0003.png"' in html and 'url(page.mhtml_files/r0003.png)' in html.replace('&quot;', '')
    assert 'src="https://site.invalid/ev/img/none.png"' in html                # 묶음에 없는 주소: 그대로
    assert 'href="https://site.invalid/ev/next.html"' in html and 'action="https://site.invalid/ev/send"' in html   # 목적지: 그대로
    assert 'src="cid:frame-2@mhtml.blink"' in html                             # 안에 든 다른 문서: 합치지 않음
    assert 'url("r0003.png")' in (tmp_path / 'page.mhtml_files' / 'r0002.css').read_text(encoding='utf-8')         # CSS 안의 주소


def test_css_import_and_relative_addresses_resolve_against_their_own_location(tmp_path):
    html = (HEAD + '<link rel="stylesheet" href="https://cdn.invalid/a/b/site.css"></head><body><p class="x">글</p></body></html>').encode()
    data = build([('text/html', SITE + 'index.html', html, None),
                  ('text/css', 'https://cdn.invalid/a/b/site.css', b'@charset "utf-8";@import url("more.css");@import "../c/third.css";.x{background:url(../i/bg.png)}', None),
                  ('text/css', 'https://cdn.invalid/a/b/more.css', b'.x{color:red}', None),
                  ('text/css', 'https://cdn.invalid/a/c/third.css', b'.x{margin:0}', None),
                  ('image/png', 'https://cdn.invalid/a/i/bg.png', PNG, None)])
    page = mhtml.unpack(data, tmp_path, 'p.mhtml')
    css = (tmp_path / 'p.mhtml_files' / 'r0001.css').read_text(encoding='utf-8')
    assert '@import url("r0002.css")' in css and '@import "r0003.css"' in css and 'url("r0004.png")' in css and '@charset' not in css
    assert 'href="p.mhtml_files/r0001.css"' in page.read_text(encoding='utf-8-sig')


def test_names_inside_the_file_cannot_place_anything_outside_the_folder(tmp_path):
    """묶음에 적힌 주소는 파일 이름이 되지 않는다: 폴더 밖을 가리키는 주소가 있어도 새로 붙인 이름으로만 풀린다."""
    inner = tmp_path / 'uploads' / 'x'
    inner.mkdir(parents=True)
    html = (HEAD + '<link rel="stylesheet" href="../../evil.css"><link rel="stylesheet" href="file:///C:/Windows/evil2.css"></head><body><p>글</p></body></html>').encode()
    data = build([('text/html', SITE + 'index.html', html, None),
                  ('text/css', '../../evil.css', b'p{color:red}', None),
                  ('text/css', 'file:///C:/Windows/evil2.css', b'p{margin:0}', None),
                  ('text/css', 'C:\\Users\\Public\\evil3.css', b'p{padding:0}', None),
                  ('image/png', SITE + 'a/../../../evil.png', PNG, '../../cid-evil')])
    mhtml.unpack(data, inner, 'p.mhtml')
    made = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob('*') if p.is_file())
    assert made == ['uploads/x/p.mhtml.html', 'uploads/x/p.mhtml_files/r0001.css', 'uploads/x/p.mhtml_files/r0002.css',
                    'uploads/x/p.mhtml_files/r0003.css', 'uploads/x/p.mhtml_files/r0004.png']
    for bad in ('../p.mhtml', 'a/b.mhtml', '..', '.hidden.mhtml', 'a b.mhtml', ''):
        with pytest.raises(mhtml.MhtmlError):
            mhtml.unpack(data, inner, bad)                # 부르는 쪽이 준 이름도 경로가 될 수 없음


def test_broken_files_are_refused_with_the_reason(tmp_path):
    good = simple()
    cases = {'묶음(multipart)이 아니거나': b'<html><body>just html</body></html>',
             '경계를 찾지 못했습니다': good.replace(b'--BOUNDARY----\r\nContent-Type', b'--OTHER----\r\nContent-Type'),
             '본문 HTML 조각이 없습니다': build([('text/css', SITE + 'a.css', b'p{}', None)]),
             '본문 HTML이 비어 있습니다': build([('text/html', SITE + 'index.html', b'  ', None)])}
    for reason, data in cases.items():
        with pytest.raises(mhtml.MhtmlError) as err:
            mhtml.unpack(data, tmp_path, 'p.mhtml')
        assert reason in str(err.value) and isinstance(err.value, ValueError)      # ValueError: 앱이 글을 그대로 보여 줌
    with pytest.raises(ValueError, match='빈 파일이 아닌 50MB 이하'):
        save_html([StoredUpload('p.mhtml', b'  ')], tmp_path / 'db.duckdb')
    assert not list(tmp_path.rglob('*.html'))                                       # 거부한 것은 아무것도 남기지 않음


def test_limits_are_stated_when_exceeded(tmp_path, monkeypatch):
    assert (mhtml.MAX_FILE, mhtml.MAX_PARTS, mhtml.MAX_UNPACKED, mhtml.MAX_PART) == (50 * 1024 ** 2, 1500, 80 * 1024 ** 2, 10 * 1024 ** 2)
    data = simple()
    monkeypatch.setattr(mhtml, 'MAX_FILE', len(data) - 1)
    with pytest.raises(mhtml.MhtmlError, match='한 개에 0MB 이하'):
        mhtml.unpack(data, tmp_path, 'p.mhtml')
    with pytest.raises(ValueError, match='빈 파일이 아닌 0MB 이하'):
        save_html([StoredUpload('p.mhtml', data)], tmp_path / 'db.duckdb')
    monkeypatch.setattr(mhtml, 'MAX_FILE', 50 * 1024 ** 2)
    monkeypatch.setattr(mhtml, 'MAX_PARTS', 3)
    with pytest.raises(mhtml.MhtmlError, match='조각이 너무 많습니다 .4개.. 3개까지'):
        mhtml.unpack(data, tmp_path, 'p.mhtml')
    monkeypatch.setattr(mhtml, 'MAX_PARTS', 1500)
    monkeypatch.setattr(mhtml, 'MAX_UNPACKED', 300)
    with pytest.raises(mhtml.MhtmlError, match='풀린 크기 0MB까지'):
        mhtml.unpack(data, tmp_path, 'p.mhtml')
    monkeypatch.setattr(mhtml, 'MAX_UNPACKED', 80 * 1024 ** 2)
    monkeypatch.setattr(mhtml, 'MAX_PART', 20)                                      # 한도를 넘는 딸린 파일: 풀지 않고 주소를 그대로 둠
    page = mhtml.unpack(data, tmp_path, 'p.mhtml')
    assert [p.name for p in (tmp_path / 'p.mhtml_files').iterdir()] == ['r0001.css']
    assert 'href="https://site.invalid/ev/css/site.css"' in page.read_text(encoding='utf-8-sig')
    import pipo.app.analysis_input as A
    monkeypatch.setattr(A, 'MAX_MHTML_TOTAL', len(data) * 2 - 1)
    with pytest.raises(ValueError, match='모두 합쳐 100MB 이하'):
        save_html([StoredUpload('a.mhtml', data), StoredUpload('b.mhtml', data)], tmp_path / 'db.duckdb')


def test_upload_accepts_single_several_and_zip_in_the_same_order_as_html(tmp_path):
    """받는 모양 세 가지. 순서 규칙은 HTML과 같다: 여러 개는 올린 순서, ZIP은 경로 이름순(0_landing, 1_step)."""
    one, two = simple(), simple('<h1 class="t">둘째 장</h1>')
    single = save_html([StoredUpload('행사 페이지.mhtml', one)], tmp_path / 'db.duckdb')
    assert [Path(s.ref).name for s in single] == ['행사_페이지.mhtml.html'] and single[0].kind == 'html'
    several = save_html([StoredUpload('z_first.mhtml', one), StoredUpload('a_second.mhtml', two), StoredUpload('m_third.html', b'<p>plain</p>')],
                        tmp_path / 'db.duckdb')
    assert [Path(s.ref).name for s in several] == ['z_first.mhtml.html', 'a_second.mhtml.html', 'm_third.html']    # 올린 순서 (HTML과 섞여도 됨)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('1_step/둘째.mhtml', two)
        z.writestr('0_landing/첫째.mhtml', one)
        z.writestr('2_done/index.html', '<p>끝</p>')
        z.writestr('2_done/index_files/site.css', 'p{}')
    packed = save_html([StoredUpload('bundle.zip', buf.getvalue())], tmp_path / 'db.duckdb')
    root = Path(packed[0].ref).parents[1]
    assert [Path(s.ref).relative_to(root).as_posix() for s in packed] == ['0_landing/첫째.mhtml.html', '1_step/둘째.mhtml.html', '2_done/index.html']
    assert (root / '0_landing' / '첫째.mhtml_files' / 'r0001.css').is_file() and not list(root.rglob('*.mhtml'))
    with pytest.raises(ValueError, match='단일 파일..mhtml. 저장본만'):
        save_html([StoredUpload('a.pdf', b'x')], tmp_path / 'db.duckdb')
    bad = io.BytesIO()
    with zipfile.ZipFile(bad, 'w') as z:
        z.writestr('0/a.mhtml', b'<p>not mhtml</p>')
    with pytest.raises(mhtml.MhtmlError, match='올바른 .mhtml 파일이 아닙니다'):
        save_html([StoredUpload('bad.zip', bad.getvalue())], tmp_path / 'db.duckdb')


# ---------- 하네스로 읽기 ----------

def test_script_left_in_the_file_is_not_run(tmp_path, browser_available):
    """남이 만든 .mhtml에 스크립트가 남아 있어도 실행하지 않는다 (하네스의 원칙 그대로)."""
    body = ('<h1 class="t">겨울 이벤트</h1><a id="go" class="btn" href="https://site.invalid/ev/next.html">신청하기</a>'
            '<script>document.body.innerHTML="<p>스크립트가 바꾼 화면</p>"</script><script src="https://site.invalid/ev/app.js"></script>')
    data = simple(body, extra=[('application/javascript', SITE + 'app.js', b'document.body.innerHTML="<p>x</p>"', None)])
    sources, facts = read(tmp_path, [('p.mhtml', data)])
    assert not list(Path(sources[0].ref).parent.rglob('*.js'))
    texts = [e.get('text') for e in facts['elements']]
    assert '겨울 이벤트' in texts and not any('스크립트가 바꾼' in (t or '') for t in texts)
    go = next(e for e in facts['elements'] if e['element_id'] == 'go')
    assert go['bbox'][2:] == [300, 60]                       # 묶음 안의 CSS가 걸림 (cid 주소와 원래 주소 둘 다)


def test_script_made_styles_survive_in_mhtml_but_not_in_html_save(tmp_path, browser_available):
    """화면 모양을 스크립트가 만드는 페이지: .mhtml로는 화면에 보이던 크기·위치가 그대로 재지고, HTML 저장본은 읽기에서 멈춘다."""
    from pipo.harness import StyleLostError, extract_page
    script = ("<script>const s=document.createElement('style');document.head.appendChild(s);"
              "['.wrap{max-width:960px;margin:0 auto}','.title{font-size:40px;margin:24px 0}','.card{padding:16px;border:1px solid #ddd}',"
              "'.card-t{color:#333;font-size:15px}','.btn{display:inline-block;width:300px;height:60px;margin:20px 0 0 40px;background:#0558e1;color:#fff}']"
              ".forEach(r=>s.sheet.insertRule(r,s.sheet.cssRules.length));</script>")
    page = (HEAD + script + '</head><body><div class="wrap"><h1 class="title">겨울 이벤트</h1>' + CARDS
            + '<a id="go" class="btn" href="next.html">신청하기</a></div></body></html>')
    data, seen, saved_html = snapshot({'index.html': ('text/html', page.encode())}, probe=BOX)
    assert seen[2:] == [300, 60]
    _, facts = read(tmp_path, [('styled.mhtml', data)])
    go = next(e for e in facts['elements'] if e['element_id'] == 'go')
    assert go['bbox'] == [round(v, 2) for v in seen]                               # 화면에 보이던 값과 같음
    assert facts['x_style']['pages'][0]['verdict'] == 'ok' and facts['x_style']['pages'][0]['lost'] == 0
    assert '<style></style>' in saved_html                                         # 같은 페이지의 HTML 저장: 스크립트가 넣은 규칙이 글로 남지 않음
    html = tmp_path / 'saved.html'
    html.write_text(saved_html, encoding='utf-8')
    from pipo.contracts import PageSource
    with pytest.raises(StyleLostError, match='단일 파일..mhtml.'):
        extract_page([PageSource('html', str(html))], (1440, 900))


PLAIN_CSS = ('.wrap{max-width:960px;margin:0 auto}.title{font-size:40px;margin:24px 0}.card{padding:16px;border:1px solid #ddd}'
             '.card-t{color:#333;font-size:15px}.btn{display:inline-block;padding:14px 28px;background:#0558e1;color:#fff}')


def plain(n, link):
    return (HEAD + '<link rel="stylesheet" href="site.css"></head><body><div class="wrap">' + f'<h1 class="title">겨울 이벤트 {n}</h1>' + CARDS
            + f'<img src="a.png" width="120" height="80" alt="경품"><a id="go{n}" class="btn" href="{link}">신청하기</a></div></body></html>')


FACT_KEYS = ('kind', 'text', 'bbox', 'font_px', 'font_weight', 'fg', 'bg', 'contrast', 'y_top_pct', 'destination', 'role')


def facts_of(doc):
    return [{k: e.get(k) for k in FACT_KEYS} for e in doc['elements']]


def test_plain_page_gives_the_same_facts_from_html_and_mhtml(tmp_path, browser_available):
    """스크립트를 안 쓰는 평범한 두 장짜리 페이지: HTML 저장본과 .mhtml에서 요소 사실이 같다. 세 번 읽어도 같다."""
    from pipo.harness import extract_page
    from pipo.contracts import PageSource
    files = {'index.html': ('text/html', plain(1, 'step.html').encode()), 'step.html': ('text/html', plain(2, '#').encode()),
             'site.css': ('text/css', PLAIN_CSS.encode()), 'a.png': ('image/png', PNG)}
    folder = tmp_path / 'html'
    folder.mkdir()
    for name, (_, body) in files.items():
        (folder / name).write_bytes(body)
    from_html = extract_page([PageSource('html', str(folder / 'index.html')), PageSource('html', str(folder / 'step.html'))], (1440, 900))
    first, _, _ = snapshot(files, 'index.html')
    second, _, _ = snapshot(files, 'step.html')
    sources, from_mhtml = read(tmp_path / 'a', [('index.mhtml', first), ('step.mhtml', second)])
    assert facts_of(from_mhtml) == facts_of(from_html)
    assert [e['element_id'] for e in from_mhtml['elements']] == [e['element_id'] for e in from_html['elements']]
    go = next(e for e in from_mhtml['elements'] if e['element_id'] == 'go1')
    assert go['kind'] == 'cta' and go['destination'] == 'funnel_step_1'            # 다음 장으로 가는 링크: 원래 주소로 맞춤
    assert from_mhtml['x_style']['pages'] == from_html['x_style']['pages']
    again = [read(tmp_path / f'r{i}', [('index.mhtml', first), ('step.mhtml', second)])[1] for i in range(2)]
    assert all(json.dumps(x, ensure_ascii=False, sort_keys=True) == json.dumps(from_mhtml, ensure_ascii=False, sort_keys=True) for x in again)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('0_landing/page.mhtml', first)
        z.writestr('1_step/page.mhtml', second)
    _, zipped = read(tmp_path / 'z', [('bundle.zip', buf.getvalue())])
    assert facts_of(zipped) == facts_of(from_mhtml)                                # ZIP으로 넣어도 단계가 같게 잡힘
