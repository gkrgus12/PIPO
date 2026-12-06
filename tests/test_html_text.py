import codecs
import pytest
from pipo.html_text import decode_html


def test_declared_windows_1252_preserves_norwegian_letters():
    html='<meta http-equiv="Content-Type" content="text/html; charset=windows-1252"><title>Nøkkelring blå</title>'
    assert decode_html(html.encode('cp1252'))==html


@pytest.mark.parametrize('encoding',['utf-8','utf-8-sig','utf-16','utf-32'])
def test_unicode_encodings_and_bom_override_legacy_meta(encoding):
    html='<meta charset="windows-1252"><p>쿠폰 받기</p>'
    # UTF-8 without BOM must declare its actual encoding.
    if encoding=='utf-8':html=html.replace('windows-1252','utf-8')
    assert decode_html(html.encode(encoding))==html


def test_korean_legacy_and_meta_in_comments_are_handled():
    html='<!-- <meta charset="windows-1252"> --><meta charset="euc-kr"><p>참여하기</p>'
    assert decode_html(html.encode('cp949'))==html
    assert decode_html('<p>할인 안내</p>'.encode('cp949'))=='<p>할인 안내</p>'


def test_invalid_text_has_a_useful_error_instead_of_cp949_traceback():
    with pytest.raises(ValueError,match='UTF-8'):decode_html(b'\x81')
