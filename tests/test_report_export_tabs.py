"""저장 HTML도 탭으로 열고 인쇄에서는 전체 결과를 보존."""
from pipo.report import visuals as V
from pipo.report.presentation import build_report


def test_export_tabs_keep_metrics_and_print_all_panels(tmp_path):
    from playwright.sync_api import sync_playwright,expect
    facts={'elements':[{'element_id':'cta','kind':'cta','label':'참여','phase':'landing'}]}
    sessions=[{'persona_uuid':str(i),'end_element_id':'cta','submitted':i<20,'clicked':i<20,
               'end_type':'convert_click' if i<20 else 'deferred'} for i in range(40)]
    v=V.collect(facts,sessions,[],{})
    file=tmp_path/'report.html';file.write_text(V.document(build_report(facts,sessions,{'n_bots':40}),v,'cta'),encoding='utf-8')
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True);page=browser.new_page(viewport={'width':390,'height':844})
        page.goto(file.as_uri())
        expect(page.locator('.r-conversion-rate')).to_have_text('50.0%')
        expect(page.locator('#panel-exits')).to_be_visible()
        expect(page.locator('#panel-flow')).to_be_hidden()
        page.locator('label[for="report-flow"]').click()
        expect(page.locator('#panel-flow')).to_be_visible()
        expect(page.locator('#panel-exits')).to_be_hidden()
        page.locator('label[for="report-groups"]').click()
        expect(page.locator('#panel-groups')).to_be_visible()
        expect(page.locator('.r-conversion-rate')).to_be_visible()
        page.emulate_media(media='print')
        for panel in ['exits','flow','groups']:expect(page.locator('#panel-'+panel)).to_be_visible()
        expect(page.locator('.v-export-tabs')).to_be_hidden()
        browser.close()
