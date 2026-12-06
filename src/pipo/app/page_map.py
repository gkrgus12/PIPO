"""실제 PNG 위의 DOM 영역 선택. 사용자 HTML은 실행하거나 삽입하지 않음."""
import streamlit.components.v2 as components
from pipo.report.visuals import image_src,page_region,fixed_items,FIXED_TITLE,FIXED_NOTE

_map=components.component('pipo_capture_map',
    html='<div id="capture-tools"></div><div id="fixed-top" class="fixed-strip"></div><div id="capture-map" role="region" aria-label="저장한 원본 HTML 페이지"></div><div id="fixed-bottom" class="fixed-strip"></div><p id="capture-status" role="status"></p>',
    css='''#capture-map{max-height:600px;overflow:auto;max-width:100%;position:relative;}
    #capture-tools{display:flex;gap:12px;align-items:center;margin-bottom:12px;font:14px sans-serif;}
    #capture-tools button{padding:7px 12px;border:1px solid #777;background:transparent;color:inherit;cursor:pointer;}
    .canvas{position:relative;margin:0 auto;}img{display:block;width:100%;height:auto;}
    #capture-tools{flex-wrap:wrap;}#capture-status{font:13px sans-serif;line-height:1.5;}
    button.region{position:absolute;display:block;border:0;background:transparent;padding:0;cursor:pointer;min-width:0;min-height:0;}
    button.region:hover,button.region:focus-visible{outline:2px solid #171717;box-shadow:0 0 0 4px #d4ff63;z-index:10;}
    button.region.selected{outline:2px solid #171717;box-shadow:0 0 0 4px #d4ff63;z-index:5;}
    .fixed-strip{display:none;border:1px solid #9a9a9a;background:rgba(127,127,127,.12);padding:10px 12px;font:13px/1.5 sans-serif;}
    .fixed-strip.on{display:block;}#fixed-top{border-bottom:0;}#fixed-bottom{border-top:0;}
    .fixed-strip p{margin:0 0 8px;}.fixed-strip p span{opacity:.8;margin-left:6px;}
    button.fixed-item{display:block;width:100%;margin:0 0 8px;padding:6px;border:1px solid transparent;background:transparent;color:inherit;cursor:pointer;font:12px/1.4 sans-serif;}
    button.fixed-item img{display:block;max-width:100%;max-height:120px;width:auto;height:auto;margin:0 auto 4px;}
    button.fixed-item:hover,button.fixed-item:focus-visible{border-color:#171717;}
    button.fixed-item.selected{outline:2px solid #171717;box-shadow:0 0 0 4px #d4ff63;font-weight:600;}
    .fixed-strip summary{cursor:pointer;padding:4px 0;}''',
    js='''export default function(component){
      const {data,parentElement,setTriggerValue}=component;
      const root=parentElement.querySelector('#capture-map');root.replaceChildren();
      if(!data||!data.image)return;
      const canvas=document.createElement('div');canvas.className='canvas';canvas.style.width=data.width+'px';
      const tools=parentElement.querySelector('#capture-tools');tools.replaceChildren();let zoom=1;
      const value=document.createElement('span');value.textContent='100%';
      const focus=()=>{const selected=canvas.querySelector('.selected');if(selected){root.scrollTop=Math.max(0,selected.offsetTop+selected.offsetHeight/2-root.clientHeight/2);root.scrollLeft=Math.max(0,selected.offsetLeft+selected.offsetWidth/2-root.clientWidth/2);}};
      const applyZoom=()=>{canvas.style.width=data.width*zoom+'px';value.textContent=Math.round(zoom*100)+'%';requestAnimationFrame(focus);};
      const fit=()=>{if(root.clientWidth<10)return;zoom=Math.min(1,Math.max(.1,(root.clientWidth-4)/data.width));applyZoom();};
      for(const [label,action] of [['전체 너비',fit],['원본 크기',()=>{zoom=1;applyZoom();}],['선택 위치로 이동',focus]]){const b=document.createElement('button');b.type='button';b.textContent=label;b.onclick=action;tools.appendChild(b);}
      for(const [label,factor] of [['−',.8],['+',1.25]]){const b=document.createElement('button');b.type='button';b.textContent=label;
        b.setAttribute('aria-label',factor>1?'페이지 확대':'페이지 축소');b.onclick=()=>{zoom=Math.min(3,Math.max(.1,zoom*factor));applyZoom();};tools.appendChild(b);}tools.appendChild(value);
      const image=document.createElement('img');image.src=data.image;image.alt='저장한 원본 HTML 페이지. 강조된 테두리가 선택 요소 위치';canvas.appendChild(image);
      for(const region of data.regions){
        const b=document.createElement('button');b.type='button';b.className='region'+(region.id===data.selected?' selected':'');
        b.setAttribute('aria-label',region.label);b.title=region.label;
        const [x,y,w,h]=region.bbox;
        b.style.left=Math.max(0,x/data.width*100)+'%';b.style.top=Math.max(0,y/data.height*100)+'%';
        b.style.width=Math.min(100,w/data.width*100)+'%';b.style.height=Math.min(100,h/data.height*100)+'%';
        b.onclick=()=>setTriggerValue('picked',region.id);canvas.appendChild(b);
      }root.appendChild(canvas);
      // 화면에 고정된 요소: 본문 캡처에 박스를 그리지 않고, 틀의 위·아래 가장자리에 붙인 칸에 따로 찍은 캡처를 보여 줌
      const fixed=data.fixed||[];
      for(const edge of ['top','bottom']){
        const strip=parentElement.querySelector('#fixed-'+edge);strip.replaceChildren();
        const mine=fixed.filter(f=>f.edge===edge);strip.className='fixed-strip'+(mine.length?' on':'');if(!mine.length)continue;
        strip.setAttribute('role','group');strip.setAttribute('aria-label',data.fixedTitle+(edge==='top'?' (위쪽)':' (아래쪽)'));
        const head=document.createElement('p');const b=document.createElement('b');b.textContent=data.fixedTitle;const s=document.createElement('span');
        s.textContent='화면 '+(edge==='top'?'위쪽':'아래쪽')+'. '+data.fixedNote;head.append(b,s);strip.appendChild(head);
        const item=f=>{const btn=document.createElement('button');btn.type='button';btn.className='fixed-item'+(f.id===data.selected?' selected':'');
          btn.setAttribute('aria-label',f.label);btn.setAttribute('aria-pressed',String(f.id===data.selected));btn.title=f.label;
          if(f.image){const img=document.createElement('img');img.src=f.image;img.alt=f.name+' 화면 고정 요소 캡처';btn.appendChild(img);}
          btn.appendChild(document.createTextNode(f.name));btn.onclick=()=>setTriggerValue('picked',f.id);return btn;};
        let shown=mine.filter(f=>f.primary||f.id===data.selected);if(!shown.length)shown=mine.slice(0,1);
        const rest=mine.filter(f=>!shown.includes(f));
        shown.forEach(f=>strip.appendChild(item(f)));
        if(rest.length){const d=document.createElement('details');const sm=document.createElement('summary');sm.textContent='그 밖의 고정 요소 '+rest.length+'개';d.appendChild(sm);rest.forEach(f=>d.appendChild(item(f)));strip.appendChild(d);}
      }
      const status=parentElement.querySelector('#capture-status');status.textContent=fixed.some(f=>f.id===data.selected)?'선택한 요소는 화면에 고정된 영역에 있습니다. 본문 캡처에는 표시하지 않습니다.':data.regions.some(r=>r.id===data.selected)?'선택한 요소의 위치를 원본 페이지 위에 표시합니다.':'선택 요소의 좌표가 캡처 범위에 없어 정확한 위치를 표시할 수 없습니다.';
      root._pipoResize?.disconnect();let observedWidth=-1;
      root._pipoResize=new ResizeObserver(()=>{const width=root.clientWidth;if(width!==observedWidth){observedWidth=width;if(width>10)fit();}});
      root._pipoResize.observe(root);
      image.onload=fit;if(image.complete)requestAnimationFrame(fit);
    }''')


def select_on_capture(page,rows,selected,key,viewport_h=0):
    source=image_src(page.get('image'))
    if not source:return None
    regions=[{'id':r['id'],'bbox':box,'label':f"{r['name']} / "+('클릭 시뮬레이션 미지원 / ' if r.get('click_unmodeled') else f"도달 {r['seen']}명 / " if r.get('funnel_cta') else f"클릭 {r['clicks']}명 / ")+f"이탈 {r.get('exits',r['ended'])}명"+(' / 마지막 노출 기준' if r.get('reach_stopped_after') else '')}
             for r in rows if (box:=page_region(r['element'],page))]
    fixed=fixed_items(rows,page.get('page_index'),viewport_h)
    result=_map(data={'image':source,'width':page['width'],'height':page['height'],
                     'regions':regions,'selected':selected,'fixed':fixed,'fixedTitle':FIXED_TITLE,'fixedNote':FIXED_NOTE},key=key,on_picked_change=lambda:None)
    return result.picked
