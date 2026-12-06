"""단일 분석과 열람용 다운로드에 비교 기능이 다시 섞이지 않도록 검사."""
from pathlib import Path
import pytest
from streamlit.testing.v1 import AppTest
from test_pipeline import manifest
from pipo import pool
from pipo.store import open_store
from pipo.contracts import PageSource,RunRequest
from pipo.pipeline import run_simulation
from pipo.report.presentation import build_report
from pipo.report import visuals as V,tables as T


def test_single_report_download_has_results_without_replay_or_comparison(tmp_path,manifest,monkeypatch):
    pw=pytest.importorskip('playwright.sync_api')
    db=tmp_path/'single.duckdb';repo=open_store(db);pool.install(repo,manifest)
    try:
        html=tmp_path/'landing.html'
        html.write_text('<!doctype html><meta charset="utf-8"><title>시험 페이지</title><h1>가입 혜택</h1><p>신규 가입 고객 5천원 할인</p><button id="join" data-bibo-destination="in_place">쿠폰 받기</button>',encoding='utf-8')
        req=RunRequest(pages=(PageSource('html',str(html)),),age_range=(20,49),topic='shopping',n=30,seed=42,placeholders=True)
        result=run_simulation(req,repo);run=repo.get_run(result.run_id);facts=repo.get_page(run['page_id']);sessions=repo.get_sessions(result.run_id)
        attrs=T.bot_attrs(repo.get_bots(result.run_id),run['config']['cohort_snapshot'])
        visual=V.collect(facts,sessions,repo.get_events(result.run_id),attrs)
        doc=V.document(build_report(facts,sessions,run),visual)
        assert 'pipo-report-data' not in doc and '전후 비교' not in doc and '기존 비교 분석' not in doc
        path=tmp_path/'report.html';path.write_text(doc,encoding='utf-8')
        with pw.sync_playwright() as p:
            b=p.chromium.launch(headless=True);page=b.new_page(accept_downloads=True)
            page.goto(path.as_uri())
            with page.expect_download() as download:page.locator('#save-report').click()
            saved=Path(download.value.path()).read_text(encoding='utf-8')
            assert '가입 혜택' in saved and 'pipo-report-data' not in saved
            assert page.locator('footer a[href*="compare"]').count()==0
            b.close()
    finally:repo.close()
    monkeypatch.setenv('PIPO_DB',str(db))
    app=AppTest.from_file(str(Path(__file__).parents[1]/'src/pipo/app/streamlit_app.py'),default_timeout=30)
    app.query_params['run']=result.run_id;app.query_params['baseline']='removed-baseline'
    app.run()
    assert not app.exception
    assert len(app.get('download_button'))==1
    assert not any('기존 비교' in b.label for b in app.button)
    assert not any('새로운 집단에서도' in x.value for x in app.get('html'))
    next(b for b in app.button if b.label=='새 분석으로 돌아가기').click().run()
    assert not app.exception
    assert [x.label for x in app.get('file_uploader')]==['HTML 입력']
