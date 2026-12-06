"""수치 열을 고정해 비교하는 요소 목록. 사용자 HTML을 삽입하지 않음."""
import streamlit.components.v2 as components


CSS='''
.element-table{--ink:#20251c;--sub:#535e49;--line:#d6ddce;--panel:#ecefe7;--accent:#c6f24a;--accent-ink:#496000;color:var(--ink);font:14px/1.5 'Pretendard','Malgun Gothic',sans-serif;font-variant-numeric:tabular-nums;}
.element-head,.element-row{display:grid;grid-template-columns:minmax(0,1fr) repeat(4,88px);gap:16px;align-items:center;box-sizing:border-box;}
.element-head{padding:12px 16px;border-bottom:1px solid var(--line);color:var(--sub);font-size:12px;}
.element-head span:not(:first-child){text-align:right;}
.element-row{width:100%;min-height:96px;padding:16px;border:0;border-left:1px solid transparent;border-bottom:1px solid var(--line);border-radius:0;background:transparent;color:inherit;font:inherit;text-align:left;cursor:pointer;}
.element-row:hover{background:var(--panel);}
.element-row[aria-pressed="true"]{background:var(--panel);border-left-color:var(--accent);}
.element-row:focus-visible{outline:2px solid var(--accent);outline-offset:-2px;}
.element-name{min-width:0;}
.element-title{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;line-height:21px;height:42px;font-weight:500;overflow-wrap:anywhere;}
.element-meta{display:block;color:var(--sub);font-size:12px;margin-top:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
.element-metric{text-align:right;min-width:0;}
.element-value{display:block;white-space:nowrap;font-size:16px;}
.element-metric-label{display:none;}
.element-row[aria-pressed="true"] .is-exit .element-value{color:var(--accent-ink);}
@media(prefers-color-scheme:dark){.element-table{--ink:#f4f4f4;--sub:#bcbcbc;--line:#444;--panel:#262626;--accent:#d4ff63;--accent-ink:#d4ff63;}}
@media(max-width:650px){
 .element-head{display:none;}
 .element-row{grid-template-columns:repeat(4,minmax(0,1fr));gap:12px 8px;padding:16px 12px;min-height:140px;}
 .element-name{grid-column:1/-1;}
 .element-title{height:42px;}
 .element-metric{text-align:left;}
 .element-metric-label{display:block;font-size:11px;color:var(--sub);margin-bottom:4px;}
 .element-value{font-size:15px;}
}
'''

_table=components.component('pipo_element_table',html='<div class="element-table" aria-label="분석 요소 수치 목록"></div>',css=CSS,
    js='''export default function(component){
      const {data,parentElement,setTriggerValue}=component;
      const root=parentElement.querySelector('.element-table');root.replaceChildren();
      if(!data)return;
      const make=(tag,cls,text)=>{const e=document.createElement(tag);e.className=cls;if(text!==undefined)e.textContent=text;return e;};
      const labels=['요소 / 위치','도달','이탈','이탈률','전환'];
      const head=make('div','element-head');labels.forEach(label=>head.appendChild(make('span','',label)));root.appendChild(head);
      for(const row of data.rows){
        const button=make('button','element-row');button.type='button';button.setAttribute('aria-pressed',String(row.id===data.selected));
        button.setAttribute('aria-label',row.label);button.title=row.title;
        const name=make('span','element-name');name.append(make('span','element-title',row.name),make('span','element-meta',row.meta));button.appendChild(name);
        row.values.forEach((value,i)=>{const cell=make('span','element-metric'+(i===1?' is-exit':''));cell.append(make('span','element-metric-label',labels[i+1]),make('span','element-value',value));button.appendChild(cell);});
        button.onclick=()=>setTriggerValue('picked',row.id);root.appendChild(button);
      }
    }''')


def show(rows,selected,key):
    items=[]
    for row in rows:
        cta=(row.get('element') or {}).get('kind')=='cta'
        rate=row.get('exit_rate',row['local_rate'])
        meta=('참여 버튼 / ' if cta else '')+row['position']
        if row.get('reach_stopped_after'):meta+=' / 마지막 노출 기준'
        if row.get('click_unmodeled'):meta+=' / 클릭 시뮬레이션 미지원'
        label=('[CTA] ' if cta else '')+row['name']+' / '+row['position']
        values=[f"{row['seen']:,}명",f"{row.get('exits',row['ended']):,}명",f'{rate:.1%}' if rate is not None else '—',f"{row.get('conversions',0):,}명" if cta or row.get('conversions') else '—']
        items.append({'id':row['id'],'name':row['name'],'label':label,'meta':meta,'values':values,'title':(row.get('full') or row['name'])+' / '+meta})
    result=_table(data={'rows':items,'selected':selected},key=key,on_picked_change=lambda:None)
    return result.picked
