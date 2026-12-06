"""PIPO 마케터 화면 (Streamlit). 화면 파일: `pipo/app/streamlit_app.py` (`python -m pipo app`이 띄움)."""

from __future__ import annotations

from importlib import resources as _ir
from pathlib import Path
import os


def script_path() -> Path:
    """streamlit run 에 넘길 화면 파일 경로 (설치본·저장소 공통)."""
    return Path(os.fspath(_ir.files(__name__).joinpath("streamlit_app.py")))
