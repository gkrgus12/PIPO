"""네이티브 컨트롤의 밝은/어두운 모드 공통 상태. 리포트 HTML은 제외."""

CSS='''
.stApp [data-testid="stWidgetLabel"] p{color:var(--pipo-ink);}
.stApp [data-testid="stCaptionContainer"]{opacity:1;color:var(--pipo-sub);}
.stApp [data-testid="stCaptionContainer"] p{color:var(--pipo-sub);}
.stApp [data-testid="stExpander"] details{background:transparent;border-color:var(--pipo-line);}
.stApp [data-testid="stExpander"] summary{background:transparent!important;color:var(--pipo-ink);}
.stApp [data-testid="stExpander"] summary p{color:inherit;}
.stApp [data-testid="stExpander"] summary:hover,.stApp [data-testid="stExpander"] details[open]>summary{background:var(--pipo-panel)!important;}
.stApp [data-testid="stExpanderDetails"]{background:transparent;color:var(--pipo-ink);}
.stApp [data-testid="stExpanderDetails"] [data-testid="stMarkdownContainer"]{color:var(--pipo-ink);}
.stApp [data-testid="stExpanderDetails"] a{color:var(--pipo-ink);text-underline-offset:3px;}
.stApp :is([data-testid="stSelectbox"],[data-testid="stMultiSelect"]) [role="group"]{background:var(--pipo-panel);color:var(--pipo-ink);border:1px solid var(--pipo-line);border-radius:4px;min-height:44px;}
.stApp :is([data-testid="stSelectbox"],[data-testid="stMultiSelect"]) [role="combobox"]{color:var(--pipo-ink);background:transparent;}
.stApp :is([data-testid="stSelectbox"],[data-testid="stMultiSelect"]) [role="combobox"]::placeholder{color:var(--pipo-sub);opacity:1;}
.stApp :is([data-testid="stSelectbox"],[data-testid="stMultiSelect"]) button{color:var(--pipo-ink);background:transparent;}
.stApp [data-testid="stMultiSelect"] [role="group"][aria-label="Selected values"]{min-height:0;border:0;background:transparent;}
.stApp [data-testid="stMultiSelect"] [data-tag]{background:var(--pipo-accent);color:#20251c;}
.stApp [data-testid="stMultiSelect"] [data-tag] :is(span,button){color:#20251c;}
.stApp [data-testid="stBaseButton-secondary"]{color:var(--pipo-ink);background:var(--pipo-panel);border:1px solid var(--pipo-line);border-radius:4px;}
.stApp [data-testid="stBaseButton-secondary"]:hover{background:var(--pipo-paper);border-color:var(--pipo-ink);}
.stApp [data-testid="stBaseButton-secondary"]:disabled{color:var(--pipo-sub);background:var(--pipo-paper);opacity:1;}
.stApp [data-testid="stAlert"]{background:var(--pipo-panel);color:var(--pipo-ink);border:1px solid var(--pipo-line);}
.stApp [data-testid="stAlert"] [data-testid="stMarkdownContainer"]{color:var(--pipo-ink);}
.stApp [data-testid="stAlertContainer"]{background:var(--pipo-panel);color:var(--pipo-ink);}
.stApp :is([data-testid="stTextInput"],[data-testid="stNumberInput"]) input{color:var(--pipo-ink);background:var(--pipo-panel);}
.stApp [data-testid="stRadio"] label,.stApp [data-testid="stCheckbox"] label,.stApp [data-testid="stToggle"] label{color:var(--pipo-ink);}
[role="tooltip"]{color:var(--pipo-ink);background:var(--pipo-panel);border-color:var(--pipo-line);}
[role="listbox"]{background:var(--pipo-panel);color:var(--pipo-ink);border-color:var(--pipo-line);}
[role="option"],[role="option"] [data-item-hl]{color:var(--pipo-ink);}
[role="option"][data-focused],[role="option"][data-selected]{background:var(--pipo-paper);}
'''
