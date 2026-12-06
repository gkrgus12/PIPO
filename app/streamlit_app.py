"""저장소용 얇은 진입 파일. 화면 본체는 패키지 안 `src/pipo/app/streamlit_app.py`.

실행 (PIPO 폴더에서): python -I -X utf8 -m streamlit run app/streamlit_app.py
설치본에서는: python -I -X utf8 -m pipo app
"""

import sys
from pathlib import Path

try:
    import pipo  # noqa: F401  (editable 설치 또는 pip install 된 경우)
except ImportError:  # 설치하지 않은 저장소에서 바로 띄울 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pipo.app.streamlit_app import main

main()
