"""브라우저의 "웹페이지, 단일 파일(.mhtml)" 저장본을 HTML 저장본 모양으로 풀어 놓는다.

.mhtml은 본문 HTML과 딸린 파일(CSS, 이미지, 글꼴)을 한 파일에 담은 묶음이다 (multipart/related). 여기서는 그것을
`<이름>.html` 하나와 `<이름>_files/` 폴더로 풀고, HTML과 CSS 안의 주소 가운데 묶음에 든 것만 그 파일을 가리키게 바꾼다.
그 뒤는 하네스가 HTML 저장본과 똑같이 읽는다. 여기서는 아무것도 재거나 판단하지 않는다.

- 파일 이름은 묶음에 적힌 주소에서 가져오지 않고 순서대로 새로 붙인다 (r0001.css ...). 확장자는 정해 둔 종류표에서만 고른다.
- 스크립트, 안에 든 다른 문서(iframe), 종류표에 없는 것은 풀어 놓지 않는다. 묶음에 없는 주소는 바꾸지 않는다.
- 링크·폼의 목적지(a href, form action)는 건드리지 않는다. 원래 주소는 브라우저의 HTML 저장과 같은 주석으로 남긴다.
- 한도(MAX_*)는 설계 가정이다.
"""
from __future__ import annotations

import email
import email.header
import re
from html import escape, unescape
from pathlib import Path
from urllib.parse import urldefrag, urljoin

SUFFIXES = ('.mhtml', '.mht')
MAX_FILE = 50 * 1024 * 1024       # .mhtml 한 개의 크기 (이미지가 base64로 들어 있어 HTML 한도 5MB보다 큼)
MAX_PARTS = 1500                  # 묶음 안의 조각 수 (ZIP 묶음의 파일 수 한도와 같음)
MAX_UNPACKED = 80 * 1024 * 1024   # 풀어 놓는 파일의 합 (ZIP 묶음의 압축 해제 한도와 같음)
MAX_PART = 10 * 1024 * 1024       # 딸린 파일 하나 (하네스가 내려 주는 파일 한도와 같음. 넘는 것은 풀지 않음)
MAX_HTML = 5 * 1024 * 1024        # 풀린 본문 HTML (하네스의 HTML 한도와 같음)

# 풀어 놓는 종류: Content-Type -> 확장자. 여기에 없는 것(스크립트, 다른 문서 등)은 파일로 만들지 않음
TYPES = {'text/css': '.css', 'image/png': '.png', 'image/jpeg': '.jpg', 'image/jpg': '.jpg', 'image/gif': '.gif', 'image/webp': '.webp',
         'image/svg+xml': '.svg', 'image/x-icon': '.ico', 'image/vnd.microsoft.icon': '.ico',
         'font/woff': '.woff', 'font/woff2': '.woff2', 'font/ttf': '.ttf', 'font/otf': '.otf',
         'application/font-woff': '.woff', 'application/font-woff2': '.woff2', 'application/x-font-woff': '.woff',
         'application/x-font-ttf': '.ttf', 'application/x-font-otf': '.otf'}
HTML_TYPES = ('text/html', 'application/xhtml+xml')

_TAG = re.compile(r'''<([a-zA-Z][\w:-]*)((?:[^>"']|"[^"]*"|'[^']*')*)>''')
_ATTR = re.compile(r'''(\s)([\w:-]+)(\s*=\s*)(?:"([^"]*)"|'([^']*)'|([^\s>"']+))''')
_STYLE_BLOCK = re.compile(r'(<style\b[^>]*>)(.*?)(</style\s*>)', re.I | re.S)
_CSS_URL = re.compile(r'''url\(\s*(?:"([^"]*)"|'([^']*)'|([^)"'\s]*))\s*\)''', re.I)
_CSS_IMPORT = re.compile(r'''(@import\s+)(?:"([^"]*)"|'([^']*)')''', re.I)
_CHARSET = re.compile(r'^\s*@charset\s+"[^"]*"\s*;', re.I)
_DOCTYPE = re.compile(r'\s*<!doctype[^>]*>', re.I)
# 딸린 파일을 부르는 속성 (태그 -> 속성). a href·form action·iframe src는 여기에 없음: 목적지와 다른 문서는 그대로 둠
_REF_ATTRS = {'link': ('href',), 'img': ('src',), 'source': ('src',), 'input': ('src',), 'video': ('poster',), 'image': ('href', 'xlink:href')}
_SRCSET_TAGS = ('img', 'source')


class MhtmlError(ValueError):
    """.mhtml을 풀 수 없음 (깨진 파일, 본문 없음, 한도 초과). 글은 그대로 사용자에게 보여 줌."""


def is_mhtml(name) -> bool:
    return Path(str(name)).suffix.lower() in SUFFIXES


def _mb(n: int) -> str:
    return f'{n // (1024 * 1024)}MB'


def _header(part, name) -> str:
    """머리글 값 하나. 접힌 줄을 잇고 RFC 2047로 적힌 글자를 풂."""
    raw = part.get(name)
    if raw is None:
        return ''
    text = re.sub(r'\r?\n[ \t]+', '', str(raw)).strip()
    if '=?' in text:
        try:
            text = ''.join(b.decode(enc or 'utf-8', 'replace') if isinstance(b, bytes) else b for b, enc in email.header.decode_header(text))
        except (LookupError, ValueError):
            pass
    return text.strip()


def _text(data: bytes, charset=None) -> str:
    for enc in dict.fromkeys(x for x in (charset, 'utf-8', 'cp949') if x):
        try:
            return data.decode(enc)
        except (UnicodeError, LookupError):
            continue
    return data.decode('latin-1')


def _key(url: str) -> str:
    return urldefrag(url.strip())[0]


def _resolve(ref: str, base: str, names: dict):
    """주소 하나 -> 풀어 놓은 파일 이름. 묶음에 없으면 None."""
    ref = ref.strip()
    if not ref or ref.startswith('#') or ref[:5].lower() == 'data:':
        return None
    if ref[:4].lower() == 'cid:':
        return names.get(_key(ref))
    try:
        return names.get(_key(urljoin(base, ref)))
    except ValueError:
        return None


def _css(text: str, base: str, names: dict, prefix: str) -> str:
    """CSS 글 안의 url(...)과 @import "..."를 풀어 놓은 파일로 바꿈. 묶음에 없는 주소는 그대로."""
    def url(m):
        got = _resolve(next(g for g in m.groups() if g is not None), base, names)
        return f'url("{prefix}{got}")' if got else m[0]

    def imp(m):
        got = _resolve(m[2] if m[2] is not None else m[3], base, names)
        return f'{m[1]}"{prefix}{got}"' if got else m[0]

    return _CSS_IMPORT.sub(imp, _CSS_URL.sub(url, text))


def _html(text: str, base: str, names: dict, prefix: str) -> str:
    """본문 HTML에서 딸린 파일을 부르는 주소만 바꿈 (속성값의 다른 글자는 그대로)."""
    def attr(tag):
        refs = _REF_ATTRS.get(tag, ())

        def fix(m):
            name = m[2].lower()
            raw = next(g for g in m.groups()[3:] if g is not None)
            value = unescape(raw)
            if name in refs:
                got = _resolve(value, base, names)
                new = prefix + got if got else None
            elif name == 'srcset' and tag in _SRCSET_TAGS:
                parts, hit = [], False
                for item in value.split(','):
                    bits = item.split()
                    got = _resolve(bits[0], base, names) if bits else None
                    hit = hit or bool(got)
                    parts.append(' '.join([prefix + got] + bits[1:]) if got else item.strip())
                new = ', '.join(parts) if hit else None
            elif name == 'style' and 'url(' in value.lower():
                new = _css(value, base, names, prefix)
                new = None if new == value else new
            else:
                new = None
            return m[0] if new is None else f'{m[1]}{m[2]}{m[3]}"{escape(new, quote=True)}"'
        return fix

    def tag(m):
        return f'<{m[1]}{_ATTR.sub(attr(m[1].lower()), m[2])}>'

    out, pos = [], 0
    for block in _STYLE_BLOCK.finditer(text):       # <style> 안의 글은 CSS로, 그 밖은 태그 속성으로
        out.append(_TAG.sub(tag, text[pos:block.start()]))
        out.append(_TAG.sub(tag, block[1]) + _css(block[2], base, names, prefix) + block[3])
        pos = block.end()
    out.append(_TAG.sub(tag, text[pos:]))
    return ''.join(out)


def unpack(data: bytes, folder, name: str) -> Path:
    """.mhtml 한 개를 folder 아래 `<name>.html`과 `<name>_files/`로 풀고, 풀린 HTML의 경로를 돌려줌.

    name은 부르는 쪽이 정한 안전한 파일 이름(경로 없음). 묶음 안의 주소·이름은 파일 이름에 쓰지 않는다."""
    if len(data) > MAX_FILE:
        raise MhtmlError(f'.mhtml 파일은 한 개에 {_mb(MAX_FILE)} 이하만 지원합니다.')
    if not re.fullmatch(r'[\w.\-]{1,120}', name) or name.startswith('.'):
        raise MhtmlError('.mhtml 파일의 이름을 쓸 수 없습니다.')
    try:
        message = email.message_from_bytes(data)
    except Exception as exc:  # noqa: BLE001 - 어떤 모양으로 깨졌든 같은 안내
        raise MhtmlError('올바른 .mhtml 파일이 아닙니다: 묶음 형식(MIME)으로 읽을 수 없습니다.') from exc
    if not message.is_multipart():
        raise MhtmlError('올바른 .mhtml 파일이 아닙니다: 여러 조각으로 된 묶음(multipart)이 아니거나 조각을 나누는 경계를 찾지 못했습니다. '
                         'Chrome에서 "웹페이지, 단일 파일(.mhtml)"로 다시 저장해 주세요.')
    parts = [p for p in message.walk() if not p.is_multipart()]
    if len(parts) > MAX_PARTS:
        raise MhtmlError(f'.mhtml 안의 조각이 너무 많습니다 ({len(parts):,}개). {MAX_PARTS:,}개까지 지원합니다.')
    main = next((p for p in parts if p.get_content_type() in HTML_TYPES), None)
    if main is None:
        raise MhtmlError('올바른 .mhtml 파일이 아닙니다: 본문 HTML 조각이 없습니다.')
    body = main.get_payload(decode=True) or b''
    if not body.strip():
        raise MhtmlError('올바른 .mhtml 파일이 아닙니다: 본문 HTML이 비어 있습니다 (파일이 중간에 잘렸을 수 있습니다).')
    doc_url = _header(main, 'Content-Location') or _header(message, 'Snapshot-Content-Location')

    names: dict[str, str] = {}      # 묶음에 적힌 주소(Content-Location, cid:Content-ID) -> 새로 붙인 파일 이름
    files: list[tuple[str, bytes, str, object]] = []
    total = len(body)
    for part in parts:
        if part is main:
            continue
        suffix = TYPES.get(part.get_content_type())
        if suffix is None:
            continue                # 스크립트, 안에 든 다른 문서(iframe) 등: 풀어 놓지 않음
        payload = part.get_payload(decode=True) or b''
        if not payload or len(payload) > MAX_PART:
            continue
        total += len(payload)
        if total > MAX_UNPACKED:
            raise MhtmlError(f'.mhtml을 풀어 놓은 크기가 너무 큽니다. 풀린 크기 {_mb(MAX_UNPACKED)}까지 지원합니다.')
        file_name = f'r{len(files) + 1:04d}{suffix}'
        location = _header(part, 'Content-Location')
        cid = _header(part, 'Content-ID').strip('<>')
        for key in ([location] if location else []) + (['cid:' + cid] if cid else []):
            names.setdefault(_key(key), file_name)
        files.append((file_name, payload, location, part.get_content_charset()))

    from pipo.html_text import decode_html
    html = _html(decode_html(body), doc_url, names, f'{name}_files/')
    if doc_url[:7].lower() in ('http://', 'https:/') and '--' not in doc_url and not re.search(r'[\s<>]', doc_url):
        # 원래 주소: 브라우저의 HTML 저장이 남기는 것과 같은 주석 (하네스가 같은 페이지·다음 장 링크를 알아보는 데 씀)
        note = f'\n<!-- saved from url=({len(doc_url):04d}){doc_url} -->\n'
        m = _DOCTYPE.match(html)
        html = html[:m.end()] + note + html[m.end():] if m else html     # doctype 앞에는 넣지 않음 (그리는 방식이 달라짐)
    encoded = b'\xef\xbb\xbf' + html.encode('utf-8')
    if len(encoded) > MAX_HTML:
        raise MhtmlError(f'.mhtml 안의 본문 HTML이 너무 큽니다. {_mb(MAX_HTML)}까지 지원합니다.')

    folder = Path(folder)
    target = folder / f'{name}.html'
    target.write_bytes(encoded)
    if files:
        sub = folder / f'{name}_files'
        sub.mkdir(parents=True, exist_ok=True)
        for file_name, payload, location, charset in files:
            if file_name.endswith('.css'):
                # 주소가 cid:뿐인 CSS는 본문의 <style>에서 나온 것: 그 안의 상대 주소는 본문 주소를 기준으로 함
                base = location if location and location[:4].lower() != 'cid:' else doc_url
                css = _CHARSET.sub('', _text(payload, charset), count=1)
                payload = _css(css, base, names, '').encode('utf-8')
            (sub / file_name).write_bytes(payload)
    return target
