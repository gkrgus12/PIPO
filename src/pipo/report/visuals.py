"""요소 도달과 경로·집단의 관측 집계. 원인 또는 개선 효과 추정 제외."""
from collections import Counter, defaultdict
from html import escape
import re
import math

from pipo.report.presentation import element_name, position, is_conversion, is_unconfirmed
from pipo.report import presentation as P
from pipo.app.report_view import chapter
from pipo.report.tables import AXIS_KO, END_KO
from pipo.report import exit_reasons as R

CSS = R.CSS+"""
.pipo-report .v-section {margin-top:38px;}
.v-export-metrics{position:sticky;top:0;z-index:20;background:#f8f9f5;}
.v-export-metrics .pipo-report{padding:0;}
.v-export-metrics .r-results{padding:16px 0;gap:8px 24px;border:0;grid-template-columns:1.6fr 1fr;}
.v-export-metrics .r-results h2{font-size:15px;margin:0;}
.v-export-metrics .r-results .r-conversion-rate{font-size:72px;margin:4px 0;}
.v-export-metrics .r-results .r-exit-rate{font-size:32px;margin:4px 0;}
.v-export-metrics .r-result-basis{font-size:12px;}
.pipo-report .v-tab-choice{position:absolute;width:1px;height:1px;clip-path:inset(50%);overflow:hidden;}
.pipo-report .v-export-tabs{display:flex;gap:24px;border-bottom:1px solid var(--line);overflow:auto;}
.pipo-report .v-export-tabs label{padding:14px 4px;border-bottom:2px solid transparent;white-space:nowrap;cursor:pointer;font-size:15px;color:var(--sub);}
.pipo-report .v-tab-panel{display:none;}
#report-exits:checked~.v-export-tabs label[for="report-exits"],#report-flow:checked~.v-export-tabs label[for="report-flow"],#report-groups:checked~.v-export-tabs label[for="report-groups"]{border-bottom-color:var(--accent);color:var(--ink);}
#report-exits:checked~.v-export-panels #panel-exits,#report-flow:checked~.v-export-panels #panel-flow,#report-groups:checked~.v-export-panels #panel-groups{display:block;}
.pipo-report .v-tab-choice:focus-visible~.v-export-tabs{outline:1px solid var(--accent);}
@media(prefers-color-scheme:dark){.v-export-metrics{background:#171717;}}
@media(max-width:767px){.v-export-metrics .r-results{gap:8px 16px;}.v-export-metrics .r-results>div{border:0;padding:0;}.v-export-metrics .r-results h2{font-size:13px;}.v-export-metrics .r-results .r-conversion-rate{font-size:48px;}.v-export-metrics .r-results .r-exit-rate{font-size:28px;}.pipo-report .v-export-tabs{gap:16px;}.pipo-report .v-export-tabs label{font-size:13px;}}
@media print{.v-export-metrics{position:static;}.pipo-report .v-tab-panel{display:block!important;}.pipo-report .v-export-tabs{display:none;}}
.pipo-report .v-section>p {margin:7px 0 20px;color:var(--sub);font-size:14px;}
.pipo-report .v-map {display:grid;grid-template-columns:minmax(120px,.65fr) minmax(0,1.8fr);gap:28px;align-items:start;}
.pipo-report .v-page {position:relative;margin:auto;max-width:100%;}
.pipo-report .v-page img {display:block;width:100%;height:auto;}
.pipo-report .v-rect {position:absolute;border:2px solid var(--ink);outline:2px solid var(--accent);pointer-events:none;}
.pipo-report .v-crop {padding:16px;background:var(--panel);text-align:center;}
.pipo-report .v-crop img {max-width:100%;max-height:360px;object-fit:contain;vertical-align:middle;}
.pipo-report .v-missing {padding:32px 14px;text-align:center;border:1px dashed var(--line);color:var(--sub);}
.pipo-report .v-stats {display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;margin:18px 0;}
.pipo-report .v-stats b {display:block;font-size:30px;font-weight:300;}
.pipo-report .v-stats span {font-size:14px;color:var(--sub);}
.pipo-report .v-note {font-size:14px;color:var(--sub);margin-top:12px;}
.pipo-report .v-path {border-bottom:1px solid var(--line);padding:16px 0;}
.pipo-report .v-path-head {display:flex;justify-content:space-between;gap:16px;margin-bottom:12px;}
.pipo-report .v-nodes {display:flex;gap:0;align-items:center;overflow-x:auto;padding:4px 0 10px;}
.pipo-report .v-node {padding:10px 12px;border:1px solid var(--line);min-width:100px;max-width:160px;flex-shrink:0;font-size:14px;}
.pipo-report .v-node:last-child {background:var(--accent);color:#20251c;border-color:var(--accent);}
.pipo-report .v-link {width:24px;flex-shrink:0;background:var(--ink);}
.pipo-report .v-group {display:grid;grid-template-columns:130px minmax(0,1fr) 150px;gap:18px;align-items:center;padding:14px 0;}
.pipo-report .v-group .v-gbar {height:12px;background:var(--ink);min-width:0;}
.pipo-report .v-group .v-num {text-align:right;font-size:14px;}
.pipo-report .v-group .v-num b {font-size:20px;font-weight:500;display:block;}
.pipo-report .v-timeline {display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:20px;}
.pipo-report .v-timeline figure {margin:0;border-top:1px solid var(--line);padding-top:12px;}
.pipo-report .v-timeline img {width:100%;height:110px;object-fit:contain;background:var(--panel);}
.pipo-report .v-timeline figcaption {font-size:14px;line-height:1.5;margin-top:8px;}
.pipo-report .v-pair {display:grid;grid-template-columns:1fr 1fr;gap:20px;}
.pipo-report .v-pair img {width:100%;max-height:260px;object-fit:contain;background:var(--panel);}
@media(max-width:767px){
 .pipo-report .v-map {grid-template-columns:1fr;gap:20px;}
 .pipo-report .v-page {max-height:260px;width:auto;overflow:hidden;}
 .pipo-report .v-stats {gap:8px;}.pipo-report .v-stats b{font-size:24px;}
 .pipo-report .v-group {grid-template-columns:95px minmax(0,1fr) 110px;gap:8px;}
 .pipo-report .v-group .v-num b{font-size:18px;}
 .pipo-report .v-pair {grid-template-columns:1fr;}
}
.pipo-report .v-evidence{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr);gap:28px;padding:28px 0;border-top:1px solid var(--line);align-items:start;}
.pipo-report .v-evidence-pic{min-width:0;background:var(--panel);padding:16px;}
.pipo-report .v-evidence-pic>img{display:block;max-width:100%;max-height:420px;width:auto;height:auto;margin:auto;object-fit:contain;}
.pipo-report .v-evidence-data{min-width:0;}
.pipo-report .v-evidence{justify-items:center;}
.pipo-report .v-evidence-pic,.pipo-report .v-evidence-data{width:100%;text-align:center;}
.pipo-report .v-evidence-pic>img{margin-left:auto;margin-right:auto;}
.pipo-report .v-evidence-selected{grid-template-columns:minmax(0,1fr);max-width:900px;margin-left:auto;margin-right:auto;}
.pipo-report .v-cta-results{display:flex;justify-content:center;gap:40px;margin:22px 0;}
.pipo-report .v-cta-results b{display:block;font-size:36px;font-weight:400;}
.pipo-report .v-cta-results>div:last-child b{color:var(--accent);}
.pipo-report .v-cta-results span{font-size:14px;color:var(--sub);}
.pipo-report .v-step-results{gap:28px;flex-wrap:wrap;}
.pipo-report .v-step-results>div:last-child b{color:inherit;}
.pipo-report .v-scroll .v-group{grid-template-columns:170px minmax(0,1fr) 190px;}
.pipo-report .v-scroll .v-group small{font-size:13px;color:var(--sub);}
.pipo-report .v-scroll-target{font-size:13px;border-bottom:2px solid var(--accent);white-space:nowrap;}
.pipo-report .v-exit-number{font-size:58px;line-height:1.3;margin:20px 0 8px;font-weight:300;}
.pipo-report .v-exit-number small{font-size:18px;margin-left:10px;}
.pipo-report .v-context{margin-top:18px;font-size:14px;}
.pipo-report summary{cursor:pointer;padding:12px 0;font-size:15px;font-weight:500;}
.pipo-report .v-window{overflow:auto;max-width:100%;background:#fff;border:1px solid var(--line);}
.pipo-report .v-original{position:relative;max-width:none;}
.pipo-report .v-fixed{border:1px solid var(--line);background:var(--panel);padding:10px 12px;text-align:left;}
.pipo-report .v-fixed-top{border-bottom:0;}.pipo-report .v-fixed-bottom{border-top:0;}
.pipo-report .v-fixed-title{font-size:13px;margin:0 0 8px;}.pipo-report .v-fixed-title span{color:var(--sub);margin-left:6px;}
.pipo-report .v-fixed-item{margin:0 0 8px;padding:6px;border:1px solid transparent;}
.pipo-report .v-fixed-item img{display:block;max-width:100%;max-height:120px;width:auto;height:auto;margin:0 auto;}
.pipo-report .v-fixed-item figcaption{font-size:12px;color:var(--sub);margin-top:4px;text-align:center;}
.pipo-report .v-fixed-item.v-fixed-selected{border:2px solid var(--ink);outline:2px solid var(--accent);}
.pipo-report .v-fixed-item.v-fixed-selected figcaption{color:var(--ink);font-weight:600;}
.pipo-report .v-fixed-more summary{font-size:13px;padding:6px 0;}
.pipo-report .v-original img{display:block;width:100%;height:auto;}
.pipo-report .v-zoom-crop>div{max-height:560px;overflow:auto;background:var(--paper);}.pipo-report .v-zoom-crop img{display:block;max-width:none;max-height:none;width:auto;height:auto;}
.pipo-report .v-footer-actions{border-top:1px solid var(--line);margin-top:24px;padding-top:20px;}.pipo-report .v-footer-action{display:inline-block;font:inherit;color:var(--ink);background:var(--panel);border:1px solid var(--line);padding:10px 16px;margin:16px 12px 12px 0;text-decoration:none;cursor:pointer;}.pipo-report .v-table-scroll{overflow-x:auto;margin:20px 0;}.pipo-report .v-compare-table{border-collapse:collapse;width:100%;min-width:520px;text-align:left;}.pipo-report .v-compare-table th,.pipo-report .v-compare-table td{border-bottom:1px solid var(--line);padding:14px 10px;font-size:14px;font-weight:400;}.pipo-report .v-compare-table thead{background:var(--panel);}
.pipo-report .v-context a{color:var(--ink);display:inline-block;margin-top:12px;}
.pipo-report .v-flow-scroll{overflow-x:auto;border-top:1px solid var(--line);padding-top:24px;}
.pipo-report .v-flow{display:block;width:100%;min-width:940px;color:var(--ink);}
.pipo-report .v-flow text{fill:var(--ink);font-family:inherit;font-size:14px;font-weight:500;}
.pipo-report .v-flow .v-flow-count{font-size:12px;font-weight:400;}
.pipo-report .v-flow .v-flow-stage{fill:var(--sub);font-size:13px;}
.pipo-report .v-ribbon{fill:var(--sub);fill-opacity:.23;stroke:var(--paper);stroke-width:1;}
.pipo-report .v-ribbon-good{fill:var(--accent);fill-opacity:.65;}
.pipo-report .v-ribbon:hover{fill-opacity:.9;}
.pipo-report .v-route-list{border-top:1px solid var(--line);margin-top:20px;}
.pipo-report .v-route-detail{display:grid;grid-template-columns:140px minmax(0,1fr);gap:20px;border-top:1px solid var(--line);padding:16px 0;font-size:14px;}
.pipo-report .v-pair{grid-template-columns:repeat(2,minmax(0,1fr));}
.pipo-report .v-pair>div{min-width:0;}
.pipo-report .v-pair img{display:block;width:auto;max-width:100%;height:auto;max-height:360px;margin:16px auto;}
@media(max-width:767px){.pipo-report .v-evidence{grid-template-columns:1fr;gap:16px;}.pipo-report .v-exit-number{font-size:44px;margin:8px 0;}.pipo-report .v-pair{grid-template-columns:1fr;}.pipo-report .v-route-detail{grid-template-columns:1fr;gap:8px;}}

"""


def esc(value):return escape(str(value),quote=True)


def image_src(value):
    return value if isinstance(value,str) and len(value)<16*1024*1024 and re.fullmatch(r'data:image/png;base64,[A-Za-z0-9+/=]+',value) else None


def age_group(age):
    if age is None:return '나이 정보 없음'
    if age<25:return '19-24세'
    if age<35:return '25-34세'
    if age<45:return '35-44세'
    if age<55:return '45-54세'
    if age<65:return '55-64세'
    return '65세 이상'


FIXED_TITLE='화면에 고정된 영역'
FIXED_NOTE='스크롤해도 화면에 계속 보이는 요소입니다.'
PARTICIPATION=('cta','auth','app_install')


def is_fixed(element):
    """화면에 고정된 요소: 하네스가 전체 페이지 캡처에서 숨기고 첫 화면에서 따로 찍은 것 (x_capture.fixed)."""
    return bool((element.get('x_capture') or {}).get('fixed'))


def fixed_items(rows,page_index,viewport_h):
    """캡처 한 장의 고정 요소. 참여 버튼 먼저, 그다음 문서 순서. edge = 실제 화면에서 붙어 있는 쪽(top·bottom)."""
    out=[]
    for r in rows:
        el=r['element'];cap=el.get('x_capture') or {}
        if not cap.get('fixed') or cap.get('page_index',el.get('step_no') or 0)!=page_index:continue
        box=cap.get('bbox') or el.get('bbox') or [0,0,0,0]
        try:middle=float(box[1])+float(box[3])/2
        except (TypeError,ValueError,IndexError):middle=0
        edge='bottom' if viewport_h and middle>=float(viewport_h)/2 else 'top'
        out.append({'id':r['id'],'name':r['name'],'image':image_src(cap.get('image')),'edge':edge,
                    'primary':el.get('kind') in PARTICIPATION,
                    'label':f"{r['name']} / 화면 고정 / 이탈 {r.get('exits',r['ended'])}명"})
    return sorted(out,key=lambda x:not x['primary'])


def render_fixed(items,edge,selected_id=None):
    """고정 영역 칸 (열람용 HTML). 따로 찍은 캡처를 따로 보여 준다: 본문 캡처에 합성하지 않음."""
    mine=[x for x in items if x['edge']==edge]
    if not mine:return ''
    # 참여 버튼을 먼저 보여 주고 나머지는 접음. 참여 버튼이 없으면 첫 요소 하나만 펼침. 고른 요소는 항상 펼침
    shown=[x for x in mine if x['primary'] or x['id']==selected_id] or mine[:1]
    rest=[x for x in mine if x not in shown]
    def item(x):
        pic=f'<img src="{x["image"]}" alt="{esc(x["name"])} 화면 고정 요소 캡처">' if x['image'] else '<span class="v-missing">캡처 미확보</span>'
        chosen=' v-fixed-selected' if x['id']==selected_id else ''
        return f'<figure class="v-fixed-item{chosen}" data-fixed-id="{esc(x["id"])}">{pic}<figcaption>{esc(x["name"])}</figcaption></figure>'
    more=f'<details class="v-fixed-more"><summary>그 밖의 고정 요소 {len(rest):,}개</summary>'+''.join(map(item,rest))+'</details>' if rest else ''
    where='위쪽' if edge=='top' else '아래쪽'
    return (f'<div class="v-fixed v-fixed-{edge}" role="group" aria-label="{FIXED_TITLE} ({where})"><p class="v-fixed-title"><b>{FIXED_TITLE}</b> '
            f'<span>화면 {where}. {FIXED_NOTE}</span></p>'+''.join(map(item,shown))+more+'</div>')


def page_region(element,page):
    if is_fixed(element):return None   # 고정 요소는 본문 캡처에 없음: 박스를 그리지 않고 고정 영역 칸에 따로 보여 줌
    box=(element.get('x_capture') or {}).get('bbox') or element.get('bbox')
    try:
        if len(box)!=4:return None
        x,y,w,h=map(float,box);pw=float(page['width']);ph=float(page['height'])
        if not all(math.isfinite(v) for v in (x,y,w,h,pw,ph)) or min(w,h,pw,ph)<=0:return None
        left,top=max(0,x),max(0,y);right,bottom=min(pw,x+w),min(ph,y+h)
        return [left,top,right-left,bottom-top] if right>left and bottom>top else None
    except (TypeError,ValueError,KeyError):return None


def segment_rows(sessions,attrs,dimension='age'):
    groups=defaultdict(list)
    for s in sessions:
        a=attrs.get(s['persona_uuid']) or {}
        if dimension=='age':key=age_group(a.get('age'))
        elif (a.get('trait_status') or {}).get(dimension)!='scored':key='미채점'
        else:
            level=(a.get('levels') or {}).get(dimension)
            key='낮음 (1-2)' if level in (1,2) else '중간 (3)' if level==3 else '높음 (4-5)' if level in (4,5) else '미채점'
        groups[key].append(s)
    return [{'name':k,'n':len(v),'completed':sum(is_conversion(x) for x in v),
             'rate':sum(is_conversion(x) for x in v)/len(v)} for k,v in sorted(groups.items())]


def collect(facts,sessions,events,attrs,dimension='age'):
    uids={s['persona_uuid'] for s in sessions};evs=[e for e in events if e['persona_uuid'] in uids]
    by_uid=defaultdict(list);seen=defaultdict(set);reads=defaultdict(set);skips=defaultdict(set);clicks=defaultdict(set)
    for ev in evs:
        uid=ev['persona_uuid'];eid=ev.get('element_id');by_uid[uid].append(ev)
        if ev.get('step')=='1_see' and ev.get('outcome')=='seen':seen[eid].add(uid)
        if ev.get('step')=='1_read':
            (reads if ev.get('outcome')=='read' else skips)[eid].add(uid)
        if ev.get('step')=='5_decide' and ev.get('outcome')=='click':clicks[eid].add(uid)
    stopped=[s for s in sessions if not is_conversion(s) and not is_unconfirmed(s)]
    ended=Counter(s.get('end_element_id') for s in stopped)
    converted=Counter(s.get('end_element_id') for s in sessions if is_conversion(s))
    unconfirmed=Counter(s.get('end_element_id') for s in sessions if is_unconfirmed(s))
    clicked_ended=Counter(s.get('end_element_id') for s in stopped if s.get('clicked'))
    reach_stops=Counter()
    exit_groups=defaultdict(list)
    element_ids={e['element_id'] for e in facts.get('elements') or []}
    decided={e.get('element_id') for e in evs if e.get('step')=='5_decide' and e.get('outcome') in ('click','no_click')}
    for s in stopped:
        if s.get('end_element_id') in element_ids:exit_groups[s['end_element_id']].append(s)
        if s.get('end_type')!='unseen' or s.get('end_element_id') in element_ids:continue
        visited=[e for e in by_uid.get(s['persona_uuid'],[]) if e.get('step')=='1_see' and e.get('outcome')=='seen' and e.get('element_id')]
        if visited:
            last=max(visited,key=lambda e:e['seq'])['element_id']
            if last in element_ids:
                reach_stops[last]+=1;exit_groups[last].append(s)
    rows=[]
    for el in sorted(facts.get('elements') or [],key=lambda e:(e.get('phase')=='funnel',e.get('step_no') or 0,e.get('order_idx',0))):
        eid=el['element_id'];n=len(seen[eid]);stopped=ended[eid]
        exits=stopped+reach_stops[eid]
        funnel_cta=el.get('kind')=='cta' and el.get('phase')=='funnel'
        rows.append({'id':eid,'name':element_name(el),'full':P.full_text(el),'position':position(el,facts),'element':el,
                     # 참여 절차 안의 넘기는 버튼: 여기까지 온 사람(도달) = 넘어간 사람 + 여기서 그만둔 사람 (+ 여기서 완료·경로 미확인)
                     'funnel_cta':funnel_cta,'passed':max(0,n-stopped-converted[eid]-unconfirmed[eid]) if funnel_cta else None,
                     'click_unmodeled':el.get('kind')=='button' and el.get('phase','landing')=='landing' and eid not in decided,
                     'seen':n,'ended':stopped,'read':len(reads[eid]),'skip':len(skips[eid]),'clicks':len(clicks[eid]),
                     'conversions':converted[eid],'unconfirmed':unconfirmed[eid],'clicked_ended':clicked_ended[eid],
                     'unclicked_ended':stopped-clicked_ended[eid],'reach_stopped_after':reach_stops[eid],
                     'exits':exits,'exit_rate':exits/n if n else None,'exit_all_rate':exits/len(sessions) if sessions else None,
                     'reasons':R.counts(exit_groups[eid],by_uid),
                     'local_rate':stopped/n if n else None,'all_rate':stopped/len(sessions) if sessions else None})
    # 줄인 이름이 서로 같아진 요소(원래 글은 다름)는 더 길게 보여 구분되게 함
    same=Counter(r['name'] for r in rows)
    for r in rows:
        if same[r['name']]>1 and len({x['full'] for x in rows if x['name']==r['name']})>1:
            r['name']=element_name(r['element'],P.NAME_LIMIT_LONG)
    names={r['id']:r['name'] for r in rows}
    action={'read':'읽음','skip':'건너뜀','click':'참여 버튼 클릭','fail':'조작 실패','retry':'재시도','give_up':'재시도 포기'}
    routes=Counter();members=defaultdict(list)
    for s in sessions:
        path=[]
        for ev in sorted(by_uid[s['persona_uuid']],key=lambda e:e['seq']):
            outcome=ev.get('outcome');step=ev.get('step')
            if step=='1_read' or step in ('2_op','2_retry') and outcome in ('fail','retry','give_up') or step=='5_decide' and outcome=='click':
                label=(names.get(ev.get('element_id'),'페이지')[:18]+' / '+action.get(outcome,outcome))
                if not path or path[-1]!=label:path.append(label)
        # 읽기 전체 기록은 개별 타임라인에서 열람. 집단 경로는 주요 행동 앞 6개와 종료 상태로 축약.
        important=[i for i,x in enumerate(path) if any(t in x for t in (' / 참여 버튼 클릭',' / 조작 실패',' / 재시도'))]
        indices=sorted(set(list(range(min(2,len(path))))+important[-4:])) if important else list(range(min(6,len(path))))
        end_label='참여 버튼 클릭 전환' if s.get('end_type')=='convert_click' else '후속 경로 미확인' if is_unconfirmed(s) else END_KO.get(s.get('end_type'),s.get('end_type') or '종료')
        path=[path[i] for i in indices]+[end_label]
        key=tuple(path);routes[key]+=1;members[key].append(s['persona_uuid'])
    paths=[{'nodes':list(k),'count':n,'uids':members[k]} for k,n in routes.most_common(5)]
    return {'elements':rows,'paths':paths,'sessions':sessions,'other_routes':len(sessions)-sum(p['count'] for p in paths),
            'events':evs,'attrs':attrs,'segments':segment_rows(sessions,attrs,dimension),
            'dimension':'연령대' if dimension=='age' else AXIS_KO.get(dimension,dimension),
            'n':len(sessions),'facts':facts,'by_uid':dict(by_uid),'no_cta':P.no_cta(facts),'scroll':scroll_stops(facts,sessions),
            # 참여 버튼이 없는 실행은 전원이 한 가지 상태(참여 보류)로 끝나므로 이탈 사유를 나누지 않음
            'exit_reasons':[] if P.no_cta(facts) else R.counts(sessions,by_uid,facts)}


SCROLL_MAX_ROWS=12   # 스크롤 구간 표의 최대 줄 수 (긴 페이지는 여러 화면을 한 구간으로 묶음)


def scroll_stops(facts,sessions):
    """참여 버튼까지 내려가지 않고 끝난 사람(end_type unseen)이 어디까지 내려왔는지, 첫 페이지를 화면 높이 단위 구간으로 나눠 셈.

    세션에 저장된 depth_px(엔진이 사람마다 정한 스크롤 도달 깊이)만 읽는다. 새로 계산하거나 추정하지 않는다.
    반환 None: 해당하는 사람이 없거나 화면 높이를 모름. missing: depth_px가 없는(옛) 기록 수."""
    stopped=[s for s in sessions if s.get('end_type')=='unseen']
    vh=float((facts.get('viewport') or {}).get('h') or 0)
    if not stopped or vh<=0:return None
    depths=[float(s['depth_px']) for s in stopped if isinstance(s.get('depth_px'),(int,float))]
    missing=len(stopped)-len(depths)
    if not depths:return {'total':len(stopped),'missing':missing,'bands':[],'vh':vh,'targets':[]}
    landing=[e for e in facts.get('elements') or [] if e.get('phase','landing')=='landing']
    height=max([float(facts.get('page_height_px') or 0)]+[b[1]+b[3] for e in landing if (b:=e.get('bbox')) and len(b)==4]+depths)
    screens=max(1,math.ceil(height/vh));per=max(1,math.ceil(screens/SCROLL_MAX_ROWS))
    targets=sorted(float(e['bbox'][1]) for e in landing if e.get('kind') in ('cta','auth','app_install') and not is_fixed(e) and e.get('bbox'))
    bands=[]
    for k in range(0,screens,per):
        top,bottom=k*vh,min(screens,k+per)*vh
        here=sum(top<=d<bottom or (bottom>=screens*vh and d>=bottom) for d in depths)
        bands.append({'first':k+1,'last':min(screens,k+per),'top':top,'bottom':bottom,'stopped':here,
                      'reached':sum(d>=top for d in depths),'target':any(top<=t<bottom for t in targets)})
    while bands and not bands[-1]['stopped'] and not bands[-1]['target']:bands.pop()
    return {'total':len(stopped),'missing':missing,'bands':bands,'vh':vh,'targets':targets}


def render_scroll(visuals):
    """스크롤을 멈춘 구간: 참여 버튼 미도달로 끝난 사람이 첫 페이지의 어느 화면까지 내려왔는지."""
    sc=visuals.get('scroll')
    if not sc:return ''
    head='<section class="v-section v-scroll"><h3>스크롤을 멈춘 구간</h3>'
    if not sc['bands']:
        return head+f'<p class="v-note">참여 버튼까지 내려가지 않은 {sc["total"]:,}명의 스크롤 깊이가 이 기록에 없습니다.</p></section>'
    n=sc['total']-sc['missing'];rows=[]
    for b in sc['bands']:
        name=f'{b["first"]}번째 화면' if b['first']==b['last'] else f'{b["first"]}~{b["last"]}번째 화면'
        mark='<br><span class="v-scroll-target">참여 버튼 위치</span>' if b['target'] else ''
        rows.append(f'<div class="v-group"><span>{name}<br><small>{b["top"]:,.0f}~{b["bottom"]:,.0f}px</small>{mark}</span>'
                    f'<div><div class="v-gbar" style="width:{b["stopped"]/n*100:.4f}%" aria-hidden="true"></div></div>'
                    f'<span class="v-num"><b>{b["stopped"]:,}명 ({b["stopped"]/n:.1%})</b>여기까지 내려온 사람 {b["reached"]:,}명</span></div>')
    note=f' 스크롤 깊이 기록이 없는 {sc["missing"]:,}명은 뺐습니다.' if sc['missing'] else ''
    return (head+f'<p>참여 버튼까지 내려가지 않고 끝난 {n:,}명이 첫 페이지의 어디에서 멈췄는지 화면 높이({sc["vh"]:,.0f}px) 단위로 나눴습니다.</p>'
            +''.join(rows)+f'<p class="v-note">막대와 굵은 숫자는 그 구간에서 멈춘 사람입니다. 모델이 사람마다 정한 스크롤 도달 깊이를 그대로 읽은 값입니다.{note}</p></section>')


def render_map(visuals,selected_id=None,show_overview=True,context_shown=False):
    rows=visuals['elements']
    if not rows:return '<p class="v-missing">페이지 요소 기록 없음</p>'
    chosen=next((r for r in rows if r['id']==selected_id),None) or max(rows,key=lambda r:r.get('exits',r['ended']))
    ranked=sorted(rows,key=lambda r:r.get('exits',r['ended']),reverse=True)
    if not show_overview:
        ranked=[chosen]
    else:
        ranked=[chosen]+[r for r in ranked if r['id']!=chosen['id']][:4]
    pages=(visuals['facts'].get('x_capture') or {}).get('pages') or []
    viewport_h=(visuals['facts'].get('viewport') or {}).get('h') or 0
    blocks=[]
    for i,r in enumerate(ranked):
        el=r['element'];cap=el.get('x_capture') or {};crop=image_src(cap.get('image'))
        pi=cap.get('page_index',el.get('step_no') or 0)
        page=next((p for p in pages if p.get('page_index')==pi),{})
        source=image_src(page.get('image'));box=page_region(el,page);overview=''
        fixed=fixed_items(rows,pi,viewport_h)
        if not context_shown and source and is_fixed(el):
            # 고정 요소: 본문 캡처에 박스를 그리지 않고, 틀의 위·아래 가장자리에 붙인 고정 영역 칸에서 강조
            w,h=page['width'],page['height'];height=min(480,max(240,h))
            overview=f'''<details class="v-context" open><summary>원본 페이지에서 위치 확인</summary>
            <p class="v-note">선택한 요소는 화면에 고정된 영역에 있습니다. 본문 캡처에는 표시하지 않습니다.</p>
            {render_fixed(fixed,'top',r['id'])}<div class="v-window" data-focus-top="0" data-focus-left="0" style="height:{height:.0f}px"><div class="v-original" style="width:{w}px">
            <img src="{source}" alt="스크롤로 확인하는 실제 전체 페이지"></div></div>{render_fixed(fixed,'bottom',r['id'])}</details>'''
        elif not context_shown and source and box:
            w,h=page['width'],page['height'];x,y,bw,bh=box
            # The viewport shows a readable local window, never a fit-to-height thumbnail.
            top=max(0,y-110);height=min(480,max(240,h-top))
            rect=f'left:{max(0,x/w*100):.3f}%;top:{max(0,y):.1f}px;width:{min(100,bw/w*100):.3f}%;height:{max(2,bh):.1f}px'
            overview=f'''<details class="v-context" open><summary>원본 페이지에서 위치 확인</summary>
            <a href="#capture-region-{i}">선택한 요소로 이동</a>
            {render_fixed(fixed,'top')}<div class="v-window" data-focus-top="{top:.1f}" data-focus-left="{x+bw/2:.1f}" style="height:{height:.0f}px"><div class="v-original" style="width:{w}px">
            <img src="{source}" alt="스크롤로 확인하는 실제 전체 페이지"><span id="capture-region-{i}" class="v-rect" style="{rect}"></span></div></div>{render_fixed(fixed,'bottom')}</details>'''
        if not context_shown and not overview:
            overview='<div class="v-missing">원본 페이지 캡처 또는 위치 좌표가 없습니다. 이 결과만으로 원본 디자인의 정확한 위치를 표시할 수 없습니다.</div>'
        pic=overview+(f'<details class="v-zoom-crop"><summary>분석 요소만 확대해서 보기</summary><div><img src="{crop}" alt="{esc(r["name"])} 분석 요소 캡처"></div></details>' if crop else '')
        exits=r.get('exits',r['ended']);exit_rate=r.get('exit_rate',r['local_rate'])
        local='도달 없음' if exit_rate is None else f'{exit_rate:.1%}'
        selected_class=' v-evidence-selected' if not show_overview else ''
        cta=el.get('kind')=='cta'
        numbers=(f'<p>참여 버튼 (CTA)</p><div class="v-cta-results"><div><b>{r["clicks"]:,}명</b><span>버튼 클릭</span></div><div><b>{r.get("conversions",0):,}명</b><span>전환 완료</span></div></div><p>클릭하지 않고 이탈 {r.get("unclicked_ended",r["ended"]):,}명<br>클릭 후 이탈 {r.get("clicked_ended",0):,}명</p>' if cta else f'<div class="v-exit-number">{r["ended"]:,}<small>명 이탈</small></div>')
        click_stat=f'버튼 클릭 {r["clicks"]:,}명'
        if r.get('funnel_cta'):
            # 참여 절차 안의 넘기는 버튼: 클릭 판단은 첫 페이지의 참여 버튼에서만 기록되므로 "버튼 클릭"으로 세지 않고 도달·넘어감·그만둠으로 보여 줌
            done=f'<div><b>{r["conversions"]:,}명</b><span>여기서 참여 완료</span></div>' if r.get('conversions') else ''
            numbers=(f'<p>참여 절차의 버튼</p><div class="v-cta-results v-step-results"><div><b>{r["seen"]:,}명</b><span>여기까지 온 사람</span></div>'
                     f'<div><b>{r["passed"]:,}명</b><span>다음으로 넘어간 사람</span></div>{done}<div><b>{r["ended"]:,}명</b><span>여기서 그만둔 사람</span></div></div>')
            click_stat=''
        if r.get('click_unmodeled'):
            numbers=f'<p>보조 버튼</p><div class="v-exit-number">{r["seen"]:,}<small>명 도달</small></div>'
            click_stat='클릭 시뮬레이션 미지원: 클릭하지 않은 것으로 해석할 수 없습니다.'
        if r.get('reach_stopped_after'):
            numbers=f'<div class="v-exit-number">{exits:,}<small>명 이탈</small></div>'
        extra=f'<p class="v-note">후속 경로 미확인 {r.get("unconfirmed",0):,}명: 이탈에서 제외</p>' if r.get('unconfirmed') else ''
        if r.get('reach_stopped_after'):extra+=f'<p>참여 버튼 도달 전 이탈 {r["reach_stopped_after"]:,}명</p><p class="v-note">마지막 노출 요소 기준입니다. 정확한 이탈 위치는 기록되지 않았습니다. 사람마다 내려온 깊이는 스크롤을 멈춘 구간에 있습니다.</p>'
        reasons=R.render(r.get('reasons',[]),title='이 요소의 이탈 이유')
        tail='<br>'.join(x for x in (f"읽음 {r['read']:,}명, 건너뜀 {r['skip']:,}명",click_stat,f"전체 {visuals['n']:,}명 중 이탈 {r.get('exit_all_rate',r['all_rate']) or 0:.1%}") if x)
        body=f"{numbers}{extra}<p>이탈 {exits:,}명 / 이 요소 도달 {r['seen']:,}명 (<b>{local}</b>)</p>{reasons}<p class=\"v-note\">{tail}</p>"
        if visuals.get('no_cta'):
            # 참여 버튼이 없는 실행: 요소마다 도달과 읽음만. 이탈은 나누지 않음
            aux='<p>보조 버튼</p>' if r.get('click_unmodeled') else ''
            unmodeled='<br>클릭 시뮬레이션 미지원: 클릭하지 않은 것으로 해석할 수 없습니다.' if r.get('click_unmodeled') else ''
            body=(f'{aux}<div class="v-exit-number">{r["seen"]:,}<small>명 도달</small></div><p class="v-note">읽음 {r["read"]:,}명, 건너뜀 {r["skip"]:,}명{unmodeled}</p>'
                  f'<p class="v-note">{esc(P.NO_CTA_SPLIT)}</p>')
        blocks.append(f'''<div class="v-evidence{selected_class}"><div class="v-evidence-pic">{pic}</div><div class="v-evidence-data">
        <p class="v-note">{esc(r['position'])}</p><h3 title="{esc(r.get('full') or r['name'])}">{esc(r['name'])}</h3>
        {body}</div></div>''')
    empty=sum(s.get('end_element_id') not in {r['id'] for r in rows} and not is_conversion(s) and not is_unconfirmed(s) for s in visuals.get('sessions',[]))-sum(r.get('reach_stopped_after',0) for r in rows)
    note=f'<p class="v-note">특정 페이지 요소로 위치를 확인할 수 없는 이탈 {empty:,}명: 캡처 위 임의 위치에 표시하지 않음</p>' if empty else ''
    if visuals.get('no_cta'):note=''
    return '<section class="v-section"><h3>선택 요소의 결과</h3><p>도달과 종료는 시뮬레이션 기록 기준입니다.</p>'+''.join(blocks)+note+'</section>'


def render_paths(visuals):
    sessions=visuals.get('sessions',[]);n=len(sessions)
    if not n:return '<section class="v-section"><h2>사용자 이동 흐름</h2><p>행동 기록 없음</p></section>'
    if visuals.get('no_cta'):
        return '<section class="v-section">'+chapter('사용자 행동 흐름','참여 버튼이 정해진 뒤에 볼 수 있습니다.')+f'<p class="v-note">{esc(P.NO_CTA_SPLIT)} 분석 사용자 {n:,}명의 요소별 도달과 읽음은 이탈 이유 탭의 요소별 분석에 있습니다.</p></section>'
    counts=[Counter() for _ in range(4)];edges=[Counter() for _ in range(3)]
    for s in sessions:
        evs=visuals['by_uid'].get(s['persona_uuid'],[])
        clicked=any(e.get('step')=='5_decide' and e.get('outcome')=='click' for e in evs)
        seen=clicked or (bool(s['n_cta_judged']) if 'n_cta_judged' in s else any(e.get('step')=='5_decide' and e.get('outcome') not in ('cta_op_failed','unseen') for e in evs))
        end=s.get('end_type') or '종료'
        route=['진입','참여 판단 도달' if seen else '판단 전 종료','버튼 클릭' if clicked else '판단 후 미클릭' if seen else '판단 이전',end]
        for stage,key in enumerate(route):counts[stage][key]+=1
        for stage in range(3):edges[stage][route[stage],route[stage+1]]+=1
    names={'진입':'페이지 진입','convert_click':'클릭 전환','convert_submit':'참여 완료','unseen':'도달 전 이탈','pass_partial':'후속 경로 미확인',
           'exit_intent':'의향 감소로 종료','exit_patience':'진행 부담으로 종료','deferred':'참여 보류'}
    xs=[20,290,560,830];width=1000;height=600;max_nodes=max(map(len,counts))
    scale=(height-100-max_nodes*40)/n;pos={}
    for stage,c in enumerate(counts):
        y=70
        for key,total in c.items():pos[stage,key]=(y,total*scale);y+=total*scale+40
    ribbons=[];offsets=defaultdict(float)
    for stage,c in enumerate(edges):
        for (a,b),total in c.items():
            x=xs[stage]+14;x2=xs[stage+1];y=pos[stage,a][0]+offsets[stage,a,'out'];y2=pos[stage+1,b][0]+offsets[stage+1,b,'in'];h=total*scale
            offsets[stage,a,'out']+=h;offsets[stage+1,b,'in']+=h
            path=f'M{x},{y} C{x+110},{y} {x2-110},{y2} {x2},{y2} L{x2},{y2+h} C{x2-110},{y2+h} {x+110},{y+h} {x},{y+h} Z'
            good=b in ('참여 판단 도달','버튼 클릭','convert_submit','convert_click')
            ribbons.append(f'<path d="{path}" class="v-ribbon {"v-ribbon-good" if good else ""}"><title>{esc(names.get(a,a))} → {esc(names.get(b,b))}: {total:,}명 ({total/n:.1%})</title></path>')
    nodes=[]
    for (stage,key),(y,h) in pos.items():
        total=counts[stage][key];name=names.get(key,END_KO.get(key,key))
        # Labels sit above each band; spacing reserves room even for tiny populations.
        nodes.append(f'<rect x="{xs[stage]}" y="{y}" width="14" height="{h}" fill="currentColor"/><text x="{xs[stage]}" y="{y-20}">{esc(name)}<tspan x="{xs[stage]}" dy="17" class="v-flow-count">{total:,}명 ({total/n:.1%})</tspan></text>')
    headings=''.join(f'<text x="{x}" y="18" class="v-flow-stage">{label}</text>' for x,label in zip(xs,['진입','참여 판단 단계','행동 선택','최종 결과']))
    chart=f'<div class="v-flow-scroll"><svg class="v-flow" viewBox="0 0 {width} {height}" role="img" aria-label="전체 {n:,}명의 참여 판단과 클릭 및 종료 흐름. 선의 굵기는 인원수에 비례"><title>사용자 행동 흐름 (전체 {n:,}명)</title>{headings}{"".join(ribbons)}{"".join(nodes)}</svg></div>'
    routes=[]
    for p in visuals['paths']:
        routes.append(f'<div class="v-route-detail"><b>{p["count"]:,}명 ({p["count"]/n:.1%})</b><p>{" → ".join(esc(x) for x in p["nodes"])}</p></div>')
    return '<section class="v-section">'+chapter('사용자 행동 흐름','선의 굵기는 이동 인원수입니다. 라임색은 참여 판단과 클릭 경로를 표시합니다.')+chart+'<p class="v-note">참여 판단 도달은 페이지 노출과 조작 후 참여 여부를 판단한 기록입니다. 단계별 인원 합계는 전체 인원과 같습니다. 클릭과 완료는 따로 집계합니다.</p><details class="v-route-list"><summary>주요 행동 경로</summary>'+''.join(routes)+f'<p class="v-note">참여 인원순 상위 5개 경로를 요약했습니다. 기타 경로 {visuals["other_routes"]:,}명</p></details></section>'


def render_segments(visuals):
    if visuals.get('no_cta'):
        return f'<section class="v-section"><h2>{esc(visuals["dimension"])}별 전환 차이</h2><p class="v-note">참여 버튼이 없어 집단별 전환을 나누지 않았습니다.</p></section>'
    rows=[]
    for r in visuals['segments']:
        note=' / 30명 미만 참고' if r['n']<30 else ''
        rows.append(f'<div class="v-group"><span>{esc(r["name"])}</span><div><div class="v-gbar" style="width:{r["rate"]*100:.4f}%" aria-hidden="true"></div></div><span class="v-num"><b>{r["rate"]:.1%}</b>{r["completed"]:,} / {r["n"]:,}명{note}</span></div>')
    return f'<section class="v-section"><h2>{esc(visuals["dimension"])}별 전환 차이</h2><p>각 집단의 전환 인원 / 해당 집단 인원. 후속 참여 절차가 없는 페이지는 클릭 기준 전환</p>'+''.join(rows)+'</section>'


def render_timeline(visuals,uid):
    els={r['id']:r for r in visuals['elements']};out=[]
    labels={'read':'읽음','skip':'건너뜀','click':'클릭','fail':'조작 실패','retry':'재시도','give_up':'재시도 포기',
            'exit_intent':'참여 의향 감소로 종료','exit_patience':'진행 부담 누적으로 종료',
            'convert_click':'참여 버튼 클릭 전환','convert_submit':'참여 완료','deferred':'참여 보류','unseen':'참여 버튼 도달 전 이탈','pass_partial':'후속 경로 미확인'}
    for ev in sorted(visuals['by_uid'].get(uid,[]),key=lambda e:e['seq']):
        if ev.get('outcome') not in labels:continue
        if ev.get('outcome') in ('exit_intent','exit_patience') and ev.get('step')!='5_end':continue
        row=els.get(ev.get('element_id'));el=row['element'] if row else {};image=image_src((el.get('x_capture') or {}).get('image'))
        pic=f'<img src="{image}" alt="실제 요소 캡처">' if image else '<div class="v-missing">캡처 미확보</div>'
        out.append(f'<figure>{pic}<figcaption><b>{esc(labels[ev["outcome"]])}</b><br>{esc(row["name"] if row else "페이지 전체")}</figcaption></figure>')
    return '<section class="v-section"><h2>사용자별 행동 기록</h2><p>시뮬레이션에 기록된 행동 순서입니다. 실제 소요 시간은 표시하지 않습니다.</p><div class="v-timeline">'+''.join(out or ['<p>행동 기록 없음</p>'])+'</div></section>'


def compose(model,visuals,selected_id=None,uid=None):
    from pipo.app.report_view import render_report,report_parts
    if visuals.get('exit_reasons') and 'top_reason' not in model:model={**model,'top_reason':visuals['exit_reasons'][0]}
    base=render_report(model)
    if not model['n']:return base
    start=base.index('<section class="r-section">');end=base.index('<footer class="r-foot">')
    cohort=visuals.get('cohort_html')
    overview='<details class="v-section"><summary>시뮬레이션 참여자와 난수 조건</summary>'+cohort+'</details>' if cohort else ''
    if visuals.get('preview_warning'):overview+='<p class="r-notice">'+esc(visuals['preview_warning'])+'</p>'
    if '<section class="r-summary r-results"' in base:
        parts=report_parts(base)
        exits=parts['location']+R.render(visuals.get('exit_reasons',[]),title='전체 이탈 이유')+render_scroll(visuals)+chapter('요소별 분석','원본 위치와 요소별 도달, 전환, 이탈 기록')+render_map(visuals,selected_id)
        flow=render_paths(visuals)+(render_timeline(visuals,uid) if uid else '')
        groups=chapter('집단별 결과','연령대와 성향에 따른 전환 결과')+render_segments(visuals)
        tabs=''.join(f'<input class="v-tab-choice" type="radio" name="report-section" id="report-{tab}" aria-label="{name}"'+(' checked' if i==0 else '')+'>' for i,(tab,name) in enumerate([('exits','이탈 이유'),('flow','사용자 행동 흐름'),('groups','집단별 결과')]))
        tabs+='<nav class="v-export-tabs" aria-label="리포트 보기"><label for="report-exits">이탈 이유</label><label for="report-flow">사용자 행동 흐름</label><label for="report-groups">집단별 결과</label></nav>'
        panels='<div class="v-export-panels"><section class="v-tab-panel" id="panel-exits">'+exits+'</section><section class="v-tab-panel" id="panel-flow">'+flow+'</section><section class="v-tab-panel" id="panel-groups">'+groups+'</section></div>'
        return parts['header']+'<article class="pipo-report">'+overview+'</article><div class="v-export-metrics">'+parts['metrics']+'</div><article class="pipo-report">'+tabs+panels+base[end:]
    content=R.render(visuals.get('exit_reasons',[]),title='전체 이탈 이유')+render_scroll(visuals)+chapter('요소별 분석','원본 위치와 요소별 도달, 전환, 종료 기록')+render_map(visuals,selected_id)+render_paths(visuals)+chapter('집단별 결과','연령대와 성향에 따른 전환 결과')+render_segments(visuals)
    if uid:content+=render_timeline(visuals,uid)
    return base[:start]+overview+content+base[end:]


def document(model,visuals,selected_id=None,uid=None):
    from pipo.app.report_view import CSS as BASE_CSS
    report=compose(model,visuals,selected_id,uid)
    capture=visuals['facts'].get('x_capture') or {}
    if capture and not capture.get('resources_verified'):
        notice='<div class="r-notice">원본 스타일을 검증하지 않은 과거 결과입니다. HTML과 리소스 파일로 다시 분석해 주세요.</div>'
        pos=report.find('>')
        report=report[:pos+1]+notice+report[pos+1:]
    footer='<div class="v-footer-actions"><button type="button" class="v-footer-action" style="display:block;width:100%;margin:16px 0" id="save-report">이 리포트 다운로드</button></div>'
    conditions='<details style="margin-top:16px"><summary>계산 조건 및 기록</summary>'
    if conditions in report:report=report.replace(conditions,footer+conditions,1)
    elif '</footer>' in report:report=report.replace('</footer>',footer+'</footer>',1)
    else:report+='<article class="pipo-report"><footer class="r-foot">'+footer+'</footer></article>'
    return ('<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>PIPO 시각 리포트</title><style>'+BASE_CSS+CSS+
            'body{max-width:1120px;margin:0 auto;padding:24px;background:#f8f9f5;}@media(prefers-color-scheme:dark){body{background:#171717;}}'
            '@media(max-width:767px){body{padding:16px;}}@media print{body{background:#ffffff;}}</style></head><body>'+
            report+
            '<script>document.querySelectorAll("details.v-context").forEach(d=>{const focus=()=>{if(d.open){const v=d.querySelector(".v-window");v.scrollTop=Number(v.dataset.focusTop)||0;v.scrollLeft=Math.max(0,Number(v.dataset.focusLeft)-v.clientWidth/2)||0;}};d.addEventListener("toggle",focus);d.querySelector("img")?.addEventListener("load",focus);requestAnimationFrame(focus);});'
            'document.getElementById("save-report")?.addEventListener("click",()=>{const u=URL.createObjectURL(new Blob(["<!doctype html>"+document.documentElement.outerHTML],{type:"text/html;charset=utf-8"}));const a=document.createElement("a");a.href=u;a.download="pipo-report.html";a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);});</script></body></html>')
