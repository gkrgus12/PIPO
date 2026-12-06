"""HTML 업로드 안내. 입력 화면과 분리해 필요한 때만 표시."""
from pathlib import Path
import streamlit as st

ASSETS = Path(__file__).with_name('assets') / 'upload-guide'


@st.dialog('HTML 파일 준비 방법', width='large')
def show():
    st.markdown('### 용량 제한')
    st.markdown('HTML, HTM은 **파일당 5MB**, 리소스가 포함된 ZIP은 **35MB**까지 업로드할 수 있습니다. 한 번에 HTML **1–12장**을 분석합니다.')
    st.markdown('단일 파일(.mhtml)은 **파일당 50MB**, 여러 개를 올리거나 ZIP에 넣을 때는 **모두 합쳐 100MB**까지 업로드할 수 있습니다.')
    st.markdown('### 준비 방법')
    st.markdown('Chrome에서 분석할 페이지를 열고 **웹페이지, 전부**로 저장하세요. HTML 파일과 함께 생성된 폴더를 **ZIP 파일 하나**로 압축해 올리면 됩니다.')
    st.caption('HTML만 저장하면 이미지나 스타일이 빠질 수 있습니다.')
    st.markdown('보통은 **웹페이지, 전부**로 저장하세요. 분석이 "화면 모양 정보가 빠져 있다"는 안내와 함께 멈추면, 같은 페이지를 **웹페이지, 단일 파일**(.mhtml)로 다시 저장해 그 파일을 그대로 올리세요 (ZIP으로 묶지 않아도 됩니다).')
    st.markdown('### 사진으로 따라 하기')
    st.caption('macOS의 Google Chrome 화면입니다. Windows에서도 같은 순서로 저장하며, 메뉴 이름은 버전에 따라 다를 수 있습니다.')
    st.markdown('**1. 페이지 저장 메뉴 열기**')
    st.markdown('Chrome 오른쪽 위 메뉴에서 **캐스팅, 저장, 공유 → 페이지를 다른 이름으로 저장**을 선택하세요. 단축키는 Windows `Ctrl+S`, Mac `⌘S`입니다.')
    st.image(str(ASSETS / 'chrome-save-menu.png'), caption='페이지를 다른 이름으로 저장 메뉴', width='stretch')
    st.markdown('**2. 저장 형식을 웹페이지, 전부로 선택**')
    st.markdown('파일 이름과 저장 위치를 지정하고, **형식: 웹페이지, 전부**를 선택한 뒤 **저장**을 누르세요. Windows에서는 같은 형식이 ‘웹페이지, 전체’로 표시될 수 있습니다.')
    st.image(str(ASSETS / 'chrome-save-format.png'), caption='저장 형식: 웹페이지, 전부', width='stretch')
    st.markdown('**3. HTML 파일과 폴더 확인**')
    st.markdown('저장한 위치에서 **`.html` 파일**과 **`_files` 폴더**를 확인하세요. 이름은 저장한 페이지에 따라 달라집니다.')
    st.image(str(ASSETS / 'saved-html-and-assets.png'), caption='HTML 파일과 리소스 폴더를 함께 준비', width='stretch')
    st.markdown('**4. 두 항목을 함께 ZIP으로 압축**')
    st.markdown('HTML 파일과 `_files` 폴더를 **둘 다 선택**하세요. Mac에서는 마우스 오른쪽 버튼의 **2개 항목 압축**, Windows에서는 **ZIP 파일로 압축**을 선택합니다. 만들어진 ZIP을 **HTML 입력**에 올려주세요.')
    st.caption('여러 페이지는 0_landing, 1_step처럼 폴더 이름순으로 분석합니다. 단일 파일(.mhtml)도 같은 폴더 규칙으로 ZIP에 넣거나, 여러 개를 순서대로 올릴 수 있습니다. 로그인 후 표시되거나 스크립트로 생성되는 화면은 저장한 파일에 포함되지 않을 수 있습니다.')


def age_label(age):
    """단일 연령과 연령 범위를 같은 기준으로 표시."""
    lo, hi = age
    return f'{lo}세' if lo == hi else f'{lo}–{hi}세'
