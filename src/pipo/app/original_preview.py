"""업로드된 HTML에서 동적 스타일 저장 누락을 확인. 원본 파일을 변경하지 않음."""
from pathlib import Path
import re
import streamlit as st
from pipo.paths import filesystem_path


@st.cache_data(show_spinner=False)
def _missing_dynamic_style(path,mtime):
    try:
        html=Path(path).read_text(encoding='utf-8-sig')
    except (OSError,UnicodeError):return False
    return bool(re.search(r'<style\b[^>]*data-styled[^>]*>\s*</style>',html,re.I))


def warning(db,run):
    root=filesystem_path(Path(db).parent/'uploads').resolve()
    for source in (run.get('config') or {}).get('sources') or []:
        if source.get('kind')!='html':continue
        path=filesystem_path(source.get('ref') or '').resolve()
        if path.is_relative_to(root) and path.is_file() and _missing_dynamic_style(str(path),path.stat().st_mtime_ns):
            return '저장된 HTML에 동적으로 생성된 스타일 내용이 비어 있습니다. 이 캡처는 실제 웹 디자인과 다를 수 있으며, 요소 위치와 도달 분석에도 영향을 줍니다. 스타일을 보존한 HTML로 다시 분석해야 원본 디자인 기준의 결과를 얻을 수 있습니다.'
    return None
