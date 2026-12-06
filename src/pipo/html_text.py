"""저장 HTML의 BOM·명시한 charset을 존중하는 문자 디코딩."""
import codecs
import re
from html.parser import HTMLParser


class _Charset(HTMLParser):
    def __init__(self):super().__init__();self.encoding=None
    def handle_starttag(self,tag,attrs):
        if tag!='meta' or self.encoding:return
        data=dict(attrs)
        if data.get('charset'):self.encoding=data['charset'].strip()
        elif str(data.get('http-equiv','')).lower()=='content-type':
            match=re.search(r'charset\s*=\s*[\"\x27]?([a-zA-Z0-9._-]+)',data.get('content') or '',re.I)
            if match:self.encoding=match[1]


def decode_html(content: bytes) -> str:
    for bom,encoding in [(codecs.BOM_UTF32_LE,'utf-32'),(codecs.BOM_UTF32_BE,'utf-32'),
                         (codecs.BOM_UTF16_LE,'utf-16'),(codecs.BOM_UTF16_BE,'utf-16'),(codecs.BOM_UTF8,'utf-8-sig')]:
        if content.startswith(bom):return content.decode(encoding)
    parser=_Charset();parser.feed(content[:8192].decode('latin-1'))
    declared=parser.encoding
    if declared and declared.casefold().replace('_','-') in ('euc-kr','windows-949'):declared='cp949'
    if declared and declared.casefold() in ('iso-8859-1','latin1','latin-1'):declared='windows-1252'
    for encoding in dict.fromkeys(x for x in (declared,'utf-8','cp949') if x):
        try:return content.decode(encoding)
        except (UnicodeError,LookupError,TypeError):continue
    raise ValueError('HTML 문자 인코딩을 읽지 못했습니다. 브라우저에서 페이지를 다시 저장하거나 UTF-8로 저장해 주세요.')
