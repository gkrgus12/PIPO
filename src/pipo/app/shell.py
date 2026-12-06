"""분석 작업 화면의 공통 틀. 리포트 내부 스타일은 report_view에서 관리."""
import streamlit as st

CSS='''
:root{--pipo-paper:#f8f9f5;--pipo-panel:#ffffff;--pipo-ink:#20251c;--pipo-sub:#535e49;--pipo-line:#d6ddce;--pipo-accent:#c6f24a;}
.stApp{--pipo-paper:#f8f9f5;--pipo-panel:#ffffff;--pipo-ink:#20251c;--pipo-sub:#535e49;--pipo-line:#d6ddce;--pipo-accent:#c6f24a;background:var(--pipo-paper);color:var(--pipo-ink);font-family:'Pretendard','Malgun Gothic',sans-serif;}
.block-container{max-width:1080px;padding:28px 32px 48px;}
[data-testid="stHeader"]{display:none;}
[data-testid="stToolbar"]{display:none;}
.pipo-masthead{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--pipo-line);padding:0 0 22px;margin-bottom:42px;gap:20px;}
.pipo-wordmark{display:flex;align-items:baseline;gap:18px;}.pipo-wordmark strong{font-size:25px;letter-spacing:-.04em;line-height:1;font-weight:700;}.pipo-wordmark span{font-size:13px;color:var(--pipo-sub);}
.pipo-masthead a{color:var(--pipo-sub);font-size:14px;text-decoration:none;border-bottom:1px solid var(--pipo-line);padding-bottom:3px;}
.pipo-intro{margin-bottom:26px;}.pipo-intro h1{font-size:32px;font-weight:550;letter-spacing:-.035em;line-height:1.35;margin:0 0 12px;}.pipo-intro p{font-size:16px;color:var(--pipo-sub);line-height:1.7;margin:0;max-width:65ch;}
.st-key-analysis_workspace{border:1px solid var(--pipo-line);border-radius:8px;background:var(--pipo-panel);padding:28px;}
.st-key-analysis_workspace [data-testid="stWidgetLabel"] p{font-size:14px;font-weight:600;color:var(--pipo-ink);}
.st-key-confirm_workspace{border:1px solid var(--pipo-line);border-radius:8px;background:var(--pipo-panel);padding:28px;margin-bottom:20px;}
.st-key-confirm_workspace [data-testid="stWidgetLabel"] p{font-size:15px;font-weight:600;color:var(--pipo-ink);}
.st-key-confirm_workspace :is(.st-key-confirm_q_fields,.st-key-confirm_q_context) [data-testid="stWidgetLabel"] p{font-size:14px;font-weight:500;}
.st-key-confirm_workspace [data-testid="stCaptionContainer"] p{font-size:13px;color:var(--pipo-sub);line-height:1.6;}
.st-key-confirm_workspace hr{margin:14px 0;border-color:var(--pipo-line);}
.st-key-confirm_workspace [role="radiogroup"]{gap:6px 20px;}
@media(max-width:767px){.st-key-confirm_workspace{padding:20px 16px;}}
.st-key-upload_panel [data-testid="stFileUploader"] [data-testid="stWidgetLabel"] p{font-size:18px;font-weight:550;margin-bottom:12px;}
.st-key-analysis_workspace h3{font-size:18px;font-weight:550;letter-spacing:-.02em;margin:0 0 18px;padding:0;}
.st-key-analysis_workspace [data-testid="stCaptionContainer"] p{font-size:13px;color:var(--pipo-sub);line-height:1.6;}
.st-key-analysis_workspace [data-testid="stCaptionContainer"]{opacity:1;}
.st-key-analysis_workspace [data-testid="stFileUploaderDropzone"]{min-height:236px;border:1px dashed var(--pipo-line);border-radius:5px;background:var(--pipo-paper);padding:24px 14px;display:flex;flex-direction:column;justify-content:center;gap:18px;transition:border-color .15s;}
.st-key-analysis_workspace [data-testid="stFileUploaderDropzone"]:focus-within,.st-key-analysis_workspace [data-testid="stFileUploaderDropzone"]:hover{border-color:var(--pipo-ink);}
.st-key-analysis_workspace [data-testid="stFileUploaderDropzoneInstructions"]{text-align:center;align-items:center;}
.st-key-analysis_workspace [data-testid="stFileUploaderDropzoneInstructions"] *{color:var(--pipo-sub);font-size:13px;}
.st-key-analysis_workspace [data-testid="stFileUploaderDropzone"]>span{align-self:center;}
.st-key-analysis_workspace [data-testid="stFileUploaderDropzone"] button{background:var(--pipo-panel);border:1px solid var(--pipo-line);color:var(--pipo-ink);min-height:40px;border-radius:4px;}
.st-key-analysis_workspace [data-baseweb="select"]>div{min-height:46px;background:var(--pipo-panel);border-color:var(--pipo-line);border-radius:4px;color:var(--pipo-ink);}
.st-key-analysis_workspace [data-testid="stSelectbox"] [role="group"]{background:var(--pipo-panel);border:1px solid var(--pipo-line);border-radius:4px;min-height:46px;}
.st-key-analysis_workspace [data-testid="stSelectbox"] [role="combobox"]{background:transparent;color:var(--pipo-ink);}
.st-key-analysis_workspace [data-testid="stSelectbox"] [role="combobox"]::placeholder{color:var(--pipo-sub);opacity:1;}
.st-key-analysis_workspace [data-testid="stSelectbox"] button{background:transparent;color:var(--pipo-ink);}
[data-rac][role="listbox"]{background:var(--pipo-panel);color:var(--pipo-ink);border:1px solid var(--pipo-line);}
[data-rac][role="option"]{color:var(--pipo-ink);}
[data-rac][role="option"] [data-item-hl]{color:inherit;background:transparent;}
[data-rac][role="option"][data-focused],[data-rac][role="option"][data-selected]{background:var(--pipo-paper);color:var(--pipo-ink);}
.st-key-analysis_workspace [data-testid="stSlider"]{padding-top:10px;}
.st-key-analysis_workspace [data-testid="stSlider"] [role="slider"]{background:var(--pipo-ink);}
.st-key-analysis_workspace [data-testid="stSliderTickBarMin"],.st-key-analysis_workspace [data-testid="stSliderTickBarMax"]{color:var(--pipo-sub);}
.st-key-analysis_workspace hr{margin:16px 0 12px;border-color:var(--pipo-line);}
[data-testid="stBaseButton-primary"],[data-testid="stDownloadButton"] button[kind="primary"]{background:var(--pipo-accent);color:#20251c;border:1px solid var(--pipo-accent);border-radius:4px;min-height:46px;font-weight:600;}
[data-testid="stBaseButton-primary"]:not(:disabled):hover{filter:brightness(.95);color:#20251c;border-color:var(--pipo-ink);}
[data-testid="stBaseButton-primary"]:disabled{background:var(--pipo-paper);color:var(--pipo-sub);border:1px solid var(--pipo-line);opacity:1;filter:none;transform:none;transition:none;cursor:default;}
[data-testid="stBaseButton-primary"]:disabled:is(:hover,:active,:focus){background:var(--pipo-paper);color:var(--pipo-sub);border-color:var(--pipo-line);filter:none;box-shadow:none;transform:none;transition:none;cursor:default;}
.st-key-app_header{border-bottom:1px solid var(--pipo-line);padding-bottom:22px;margin-bottom:42px;}
.st-key-app_header .pipo-masthead{border:0;padding:0;margin:0;min-height:46px;}
.st-key-app_header button{background:transparent!important;color:var(--pipo-sub)!important;border:0!important;min-height:46px;white-space:nowrap;}
.st-key-app_header button:hover{text-decoration:underline;text-underline-offset:5px;}
.st-key-brand_wordmark{display:flex!important;flex-direction:row!important;align-items:center;gap:18px;}
.st-key-brand_wordmark>[data-testid="stElementContainer"]{width:auto!important;flex:0 0 auto;}
.st-key-app_header .st-key-brand_wordmark button{color:var(--pipo-ink)!important;padding:0;}
.st-key-brand_wordmark button p{font-size:25px;font-weight:700;letter-spacing:-.04em;}
.pipo-home-caption{font-size:13px;color:var(--pipo-sub);white-space:nowrap;}
@media(max-width:767px){.pipo-home-caption{display:none;}}
.st-key-report_group_tabs [role="radiogroup"]{display:flex;flex-wrap:nowrap;overflow-x:auto;border-bottom:1px solid var(--pipo-line);gap:16px;max-width:100%;}
.st-key-report_group_tabs button{border:0!important;border-radius:0!important;background:transparent!important;color:var(--pipo-sub)!important;white-space:nowrap;padding:12px 4px;}
.st-key-report_group_tabs button{flex-shrink:0;}
.st-key-report_group_tabs button[aria-checked="true"]{color:var(--pipo-ink)!important;border-bottom:2px solid var(--pipo-accent)!important;}
.stMainBlockContainer div:has(>.st-key-report_metrics){position:sticky;top:0;z-index:30;background:var(--pipo-paper);}
.st-key-report_metrics{background:var(--pipo-paper);border-bottom:1px solid var(--pipo-line);}
.st-key-report_metrics .pipo-report{padding:0;}
.st-key-report_metrics .pipo-report .r-results{padding:16px 0;border:0;gap:8px 32px;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);}
.st-key-report_metrics .pipo-report .r-results h2{font-size:16px;line-height:1.5;margin:0;}
.st-key-report_metrics .pipo-report .r-results .r-conversion-rate{font-size:72px;line-height:1.1;margin:4px 0;}
.st-key-report_metrics .pipo-report .r-results .r-exit-rate{font-size:32px;margin:4px 0;}
.st-key-report_metrics .pipo-report .r-results>div{padding:0;border:0;}
.st-key-report_metrics .pipo-report .r-result-basis{font-size:12px;}
.st-key-report_sections [role="tablist"]{gap:24px;border-bottom:1px solid var(--pipo-line);overflow-x:auto;}
.st-key-report_sections button[role="tab"]{font-size:15px;font-weight:500;color:var(--pipo-sub);background:transparent;border:0;border-radius:0;padding:14px 4px;white-space:nowrap;border-bottom:2px solid transparent;scroll-margin-top:240px;}
.st-key-report_sections button[role="tab"][aria-selected="true"]{color:var(--pipo-ink);border-bottom-color:var(--pipo-accent);}
.st-key-report_sections [data-baseweb="tab-highlight"]{display:none;}
@media(max-width:767px){.st-key-report_metrics .pipo-report .r-results{gap:8px 16px;}.st-key-report_metrics .pipo-report .r-results h2{font-size:13px;}.st-key-report_metrics .pipo-report .r-results .r-conversion-rate{font-size:48px;}.st-key-report_metrics .pipo-report .r-results .r-exit-rate{font-size:28px;}.st-key-report_metrics .pipo-report .r-results .r-sub{font-size:11px;}.st-key-report_sections [role="tablist"]{gap:16px;}.st-key-report_sections button[role="tab"]{font-size:13px;}}
.st-key-element_pagination{overflow-x:auto;padding:8px 0;}
.st-key-element_pagination [data-testid="stHorizontalBlock"]{flex-wrap:nowrap;gap:0;justify-content:flex-start;}
.st-key-element_pagination [data-testid="stColumn"]{flex:0 0 36px!important;width:36px!important;min-width:0!important;}
.st-key-element_pagination button{padding:0!important;width:36px;min-width:0;min-height:36px;border:0!important;border-radius:0;background:transparent!important;box-shadow:none!important;color:var(--pipo-sub);font-weight:400;white-space:nowrap;}
.st-key-element_pagination button[kind="primary"]{color:var(--pipo-accent)!important;font-weight:600;}
.st-key-element_pagination button:hover{color:var(--pipo-ink);filter:none!important;}
.st-key-element_pagination button:focus-visible{outline:1px solid var(--pipo-accent);outline-offset:-2px;}
.st-key-report_elements [data-testid="stMarkdownContainer"] h3{font-size:18px;font-weight:500;line-height:1.5;padding:0;}
.st-key-upload_panel [data-testid="stFileUploaderDropzoneInstructions"]{display:none;}
[role="dialog"]{background:var(--pipo-paper);color:var(--pipo-ink);border:1px solid var(--pipo-line);}
[role="dialog"] [data-testid="stMarkdownContainer"],[role="dialog"] [data-testid="stCaptionContainer"]{color:var(--pipo-ink);}
[role="dialog"] [data-testid="stCaptionContainer"] p{color:var(--pipo-sub);}
@media(max-width:767px){.st-key-app_header{margin-bottom:30px;padding-bottom:18px;}.st-key-app_header [data-testid="stHorizontalBlock"]{flex-wrap:nowrap;}.st-key-app_header [data-testid="stColumn"]{min-width:0!important;}.st-key-app_header [data-testid="stColumn"]:first-child{flex:1;}.st-key-app_header [data-testid="stColumn"]:last-child{flex:0 0 125px;}}
.stApp button:focus-visible,.stApp a:focus-visible{outline:2px solid var(--pipo-ink);outline-offset:3px;}
.st-key-analysis_guide{margin-top:12px;}.st-key-analysis_guide details,.st-key-analysis_history details{border:0;border-bottom:1px solid var(--pipo-line);border-radius:0;background:transparent;}
.st-key-analysis_guide summary p,.st-key-analysis_history summary p{font-size:14px;color:var(--pipo-sub);}
.st-key-analysis_history summary{background:transparent!important;color:var(--pipo-ink);}
.st-key-analysis_history summary:hover{background:var(--pipo-panel)!important;}
.st-key-analysis_history [data-testid="stSelectbox"] [role="group"]{min-height:46px;background:var(--pipo-panel);border:1px solid var(--pipo-line);border-radius:4px;}
.st-key-analysis_history [role="combobox"]{background:transparent;color:var(--pipo-ink);}
.st-key-analysis_history [role="combobox"]::placeholder{color:var(--pipo-sub);opacity:1;}
.st-key-analysis_history [data-testid="stSelectbox"] button{background:transparent;color:var(--pipo-ink);}
.st-key-analysis_history [data-testid="stBaseButton-secondary"]{min-height:46px;background:var(--pipo-panel);color:var(--pipo-ink);border:1px solid var(--pipo-line);border-radius:4px;}
.st-key-analysis_history [data-testid="stBaseButton-secondary"]:hover{background:var(--pipo-paper);border-color:var(--pipo-ink);}
.pipo-app-note{font-size:12px;color:var(--pipo-sub);margin:28px 0 0;line-height:1.7;}
.st-key-analysis_loading{max-width:640px;margin:100px auto;text-align:center;padding:32px 0;}
.st-key-analysis_loading h1{font-size:30px;font-weight:550;}
.st-key-analysis_loading [data-testid="stSpinner"]{justify-content:center;}
.pipo-loading-track{height:4px;margin:36px auto 24px;background:var(--pipo-line);overflow:hidden;max-width:420px;}
.pipo-loading-track span{display:block;width:30%;height:100%;background:var(--pipo-accent);animation:pipo-loading 1.6s ease-in-out infinite;}
@keyframes pipo-loading{from{transform:translateX(-110%)}to{transform:translateX(440%)}}
@media(prefers-reduced-motion:reduce){.pipo-loading-track span{animation:none;width:100%;}}
.st-key-analysis_workspace ::selection{color:#20251c;background:var(--pipo-accent);}
@media(prefers-color-scheme:dark){:root,.stApp{--pipo-paper:#171717;--pipo-panel:#202020;--pipo-ink:#f4f4f4;--pipo-sub:#bcbcbc;--pipo-line:#414141;--pipo-accent:#d4ff63;}}
@media(max-width:767px){.block-container{padding:20px 18px 32px;}.pipo-masthead{margin-bottom:30px;padding-bottom:18px;}.pipo-wordmark{gap:12px;}.pipo-wordmark span{display:none;}.pipo-intro h1{font-size:27px;}.pipo-intro p{font-size:14px;}.st-key-analysis_workspace{padding:20px 16px;}.st-key-analysis_workspace [data-testid="stFileUploaderDropzone"]{min-height:190px;}}
@media(prefers-reduced-motion:reduce){.st-key-analysis_workspace *{transition:none!important;}}
'''


def setup():
    from pipo.app.controls import CSS as CONTROLS_CSS
    st.set_page_config(page_title='PIPO 페이지 분석',layout='wide')
    st.html('<style>'+CSS+CONTROLS_CSS+'</style>')


def header(report=False):
    from pipo.app.navigation import new_analysis
    with st.container(key='app_header'):
        brand,help_button=st.columns([3,1],vertical_alignment='center')
        with brand:
            with st.container(key='brand_wordmark'):
                st.button('PIPO',key='pipo_home',on_click=new_analysis,help='새 분석 화면으로 이동')
                st.html('<span class="pipo-home-caption">프로모션 페이지 분석</span>')
        if not report and help_button.button('파일 준비 안내',width='stretch',key='open_upload_guide'):
            from pipo.app.upload_guide import show
            show()


def introduction():
    st.html('<div class="pipo-intro"><h1>페이지 분석</h1><p>HTML 파일로 프로모션 페이지를 분석합니다.<br>가상 사용자의 이탈 지점과 행동 경로를 확인하세요.</p></div>')
