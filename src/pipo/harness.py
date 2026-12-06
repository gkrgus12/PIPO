"""HTML의 DOM 사실과 같은 화면의 캡처 수집. 점수와 행동 판단 제외."""
from __future__ import annotations

import base64
import hashlib
import io
import ipaddress
import re
import socket
import mimetypes
import unicodedata
from html import unescape
from pathlib import Path
from urllib.parse import parse_qsl, urljoin, urlsplit, unquote

from pipo import harness_words as W
from pipo.contracts import CAPTURE_MAX_HEIGHT, CAPTURE_MAX_WIDTH
from pipo.harness_adapter import validate_facts

MAX_HTML = 5 * 1024 * 1024
MAX_HEIGHT = CAPTURE_MAX_HEIGHT   # 한도는 contracts.py (리포트 검사와 같은 값)
MAX_ELEMENTS = 800      # 한 장 요소 수 상한
MAX_CANDIDATES = 30     # 참여 버튼 후보(x_cta_candidates) 목록 상한: 한 장마다 (설계 가정)
# 사이트 공통 영역을 가리는 표준 신호(태그·ARIA 역할). 이 안의 요소는 참여 버튼 조건을 만족할 때만 남김.
# 사이트 전용 id·class는 쓰지 않음. 그 밖의 신호: 화면에 고정된 작은 위젯(계산된 CSS), 여러 장에 반복되는 요소
CHROME_ZONES = ('nav,header,footer,aside,[role="banner"],[role="navigation"],[role="contentinfo"],[role="complementary"]')
WIDGET_MAX_W, WIDGET_MAX_AREA = 0.4, 0.05   # 고정 위젯: 가장 가까운 position:fixed 상자가 뷰포트 폭의 40% 이하·면적의 5% 이하
# 이미지 수(image_stats)에서 아이콘처럼 작은 것을 빼는 기준: 그려진 가로·세로가 모두 이 값 이상인 것만 센다.
# 설계 가정이다 (잴 수 있는 크기로 정한 선일 뿐, 이미지에 글이 있는지는 판단하지 않음).
IMAGE_MIN_PX = 100
OP_KINDS = ('cta', 'button', 'link', 'auth', 'app_install')
HARNESS_VERSION = 'dom-capture-v12'
# ---- 재기 전에 화면이 멈추기를 기다림 (dom-capture-v8)
# 페이지를 열면 바로 시작되는 CSS 전환·애니메이션(예: transition: all .6s 가 걸린 상자에 스타일시트가 적용되는 순간)이
# 진행 중일 때 재면, 같은 파일인데 읽을 때마다 글자 크기·위치가 달랐음(실제 4종에서 확인). 스타일을 덮어쓰지 않고
# 끝이 있는 것이 끝날 때까지 기다린 뒤 잰다. 스크립트를 실행하지 않으므로 기다리는 동안 새로 시작되는 것은 없음.
# - 기다리는 것: 시간으로 도는(DocumentTimeline) 애니메이션·전환 가운데 끝이 있는 것, 불러오는 중인 글꼴
# - 기다리지 않는 것: 끝없이 도는 것, 멈춰 둔(paused) 것, 스크롤 위치로 도는 것(시간과 무관해 값이 흔들리지 않음)
# - 한도 SETTLE_MAX_MS 를 넘기면 그대로 재고 경고를 남김. 끝없이 도는 것·한도를 넘긴 것이 걸린 요소는 x_moving 으로 표시
SETTLE_MAX_MS = 10000   # 한 장에서 기다리는 한도 (설계 가정: 등장 연출은 보통 수 초 안에 끝남)
SETTLE_STEP_MS = 50
SETTLE_SCRIPT = r"""() => {let finite=0,endless=0;
 for(const a of document.getAnimations()){try{
   if(a.playState!=='running'||!(a.timeline instanceof DocumentTimeline))continue;
   const t=a.effect&&a.effect.getComputedTiming();if(!t)continue;
   if(typeof t.endTime==='number'&&isFinite(t.endTime))finite++;else endless++;}catch(e){}}
 return {finite,endless,fonts:document.fonts.status==='loading'};}"""
# 내보내는 길이 값(bbox·font_px)의 자릿수: 소수 둘째 자리. Chromium 은 배치 길이를 1/64px(약 0.016px) 단위로 다루므로
# 그보다 긴 자리는 잰 값이 아님. 등급 경계(글자 12·16·18.5·24px, 버튼 24·44px 등)는 이 자릿수보다 훨씬 성김
MEASURE_DECIMALS = 2


def _settle(page):
    """끝이 있는 애니메이션·전환과 글꼴 불러오기가 끝날 때까지 기다림. (끝없이 도는 수, 한도를 넘겨 남은 수)"""
    waited = 0
    while True:
        state = page.evaluate(SETTLE_SCRIPT)
        if (not state['finite'] and not state['fonts']) or waited >= SETTLE_MAX_MS:
            return state['endless'], state['finite']
        page.wait_for_timeout(SETTLE_STEP_MS)
        waited += SETTLE_STEP_MS

# 이미지 MIME은 확장자 표로 정함. mimetypes는 기기 설정을 따라가 같은 입력에 다른 결과가 나옴(Windows에서 .webp = None → 이미지 차단)
IMAGE_MIME = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif', '.webp': 'image/webp',
              '.svg': 'image/svg+xml', '.ico': 'image/x-icon', '.avif': 'image/avif', '.bmp': 'image/bmp'}
LAZY_ATTRS = ('data-src', 'data-original', 'data-lazy', 'data-lazy-src')   # 늦게 불러오는 이미지의 흔한 표시

_TAG = re.compile(r'<(link|meta|base)\b[^>]*>', re.I)
_IMG = re.compile(r'<img\b[^>]*>', re.I)


def _tag_attr(tag, name):
    """태그 글에서 속성 하나를 찾음. (match, 값) 또는 (None, None). 'src'가 'data-src'에 걸리지 않게 앞 공백을 요구."""
    m = re.search(r'\s' + re.escape(name) + r'''\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))''', tag, re.I)
    return (m, next(g for g in m.groups() if g is not None)) if m else (None, None)


def _local_file(root, ref):
    """ref가 업로드 폴더 안에 실제로 있는 파일을 가리키는 상대 경로인가. 외부 주소·절대 경로는 아님."""
    try:
        u = urlsplit(unescape(ref).strip())
        if u.scheme or u.netloc or not u.path or u.path[0] in '/\\':
            return False
        root = root.resolve()
        for rel in (unquote(u.path), unicodedata.normalize('NFC', unquote(u.path))):
            f = (root / rel).resolve()
            if f.is_relative_to(root) and f.is_file():
                return True
    except (ValueError, OSError):
        pass
    return False


def _eager_images(html, root):
    """화면을 열기 전에, 늦게 불러오는 이미지를 바로 불러오는 형태로 바꿈. (바꾼 HTML, data-* → src로 옮긴 수)
    - loading=lazy → eager
    - src가 없거나 자리 채움(data:·about:)이고 data-src류가 저장본 안의 파일을 가리킬 때만 src로 옮김.
      외부 주소는 옮기지 않음(새 외부 요청을 만들지 않음). 이미 src가 있는 이미지는 그대로."""
    moved = 0

    def fix(m):
        nonlocal moved
        tag = m[0]
        lazy = re.search(r'''\sloading\s*=\s*["']?lazy["']?''', tag, re.I)
        if lazy:
            tag = tag[:lazy.start()] + ' loading="eager"' + tag[lazy.end():]
        src, cur = _tag_attr(tag, 'src')
        if not (cur or '').strip() or cur.strip().lower().startswith(('data:', 'about:')):
            for name in LAZY_ATTRS:
                _, ref = _tag_attr(tag, name)
                if ref and _local_file(root, ref):
                    new = ' src="' + ref.replace('"', '&quot;') + '"'
                    tag = tag[:src.start()] + new + tag[src.end():] if src else tag[:4] + new + tag[4:]
                    moved += 1
                    break
        return tag

    return _IMG.sub(fix, html), moved
_ATTR = re.compile(r'([\w:-]+)\s*=\s*["\']([^"\']*)["\']')
_SAVED_FROM = re.compile(r'<!--\s*saved from url=\(\d+\)(\S+?)\s*-->', re.I)


def _page_urls(html):
    """저장 HTML이 스스로 밝힌 원래 주소: 브라우저 저장 주석, <base>, canonical, og:url. (기준 주소, 주소 목록)."""
    urls = []
    m = _SAVED_FROM.search(html[:4096])
    if m:
        urls.append(m[1])
    base = None
    for t in _TAG.finditer(html[:400000]):
        a = {k.lower(): v for k, v in _ATTR.findall(t[0])}
        tag = t[1].lower()
        if tag == 'base' and a.get('href'):
            base = base or a['href']
        elif tag == 'link' and 'canonical' in a.get('rel', '').lower().split() and a.get('href'):
            urls.append(a['href'])
        elif tag == 'meta' and a.get('property', '').lower() == 'og:url' and a.get('content'):
            urls.append(a['content'])
    ref = urls[0] if urls else None
    if base:
        base = urljoin(ref or '', base)
    return base or ref, {n for n in map(_norm_url, urls) if n}


def _norm_url(u):
    """비교용 주소: http(s)만, 조각(#)·utm_* 빼고, 경로 끝 / 무시, 질의는 정렬."""
    try:
        s = urlsplit(u)
    except ValueError:
        return None
    if s.scheme.lower() not in ('http', 'https') or not s.netloc:
        return None
    q = tuple(sorted((k, v) for k, v in parse_qsl(s.query, keep_blank_values=True) if not k.lower().startswith('utm_')))
    return s.netloc.lower(), s.path.rstrip('/') or '/', q

# ---- 누르는 요소의 상자 (dom-capture-v12). DOM_SCRIPT 와 CAPTURE_PREP 가 같이 씀
# display:inline 인 링크·버튼은 자기 상자가 글 한 줄 높이뿐이다. 안에 그 줄보다 큰 것(이미지, 블록)이 들어 있으면
# 눌리는 넓이는 그 내용까지인데 getBoundingClientRect 는 줄 높이만 돌려준다 (예: 500×120 이미지를 감싼 링크가 500×24).
# 그래서 inline 인 누르는 요소는 자기 상자와 그 안에 흐름대로 그려진 자식 상자를 합쳐 잰다.
# 자기 상자 밖으로 나가는 자식이 없으면 값은 전과 같다. 따로 띄운 자식(position absolute·fixed)과 숨긴 자식은 넣지 않는다.
PRESS = 'a,button,summary,[role="button"],[role="tab"]'
HIT_RECT_JS = r"""
 const hitRect = el => {const r=el.getBoundingClientRect();
   if(!el.matches(PRESS_SEL)||getComputedStyle(el).display!=='inline')return {r,grew:false};
   let x1=r.left,y1=r.top,x2=r.right,y2=r.bottom,grew=false;const skip=[];
   for(const k of el.querySelectorAll('*')){if(skip.some(s=>s.contains(k)))continue;const t=getComputedStyle(k);
     if(t.display==='none'||t.visibility==='hidden'||t.position==='absolute'||t.position==='fixed'){skip.push(k);continue;}
     const q=k.getBoundingClientRect();if(!q.width||!q.height)continue;
     if(q.left<x1-.5||q.top<y1-.5||q.right>x2+.5||q.bottom>y2+.5)grew=true;
     x1=Math.min(x1,q.left);y1=Math.min(y1,q.top);x2=Math.max(x2,q.right);y2=Math.max(y2,q.bottom);}
   return grew?{r:new DOMRect(x1,y1,x2-x1,y2-y1),grew:true,own:[r.width,r.height]}:{r,grew:false};};
""".replace('PRESS_SEL', "'" + PRESS + "'")

DOM_SCRIPT = r"""(opt) => {
 const selector = 'h1,h2,h3,p,li,button,a,input,select,textarea,form,img,summary,[role="button"],[role="tab"],[role="radiogroup"],[data-bibo-kind],[id*="benefit"],.coupon,.benefit';
 const nodes = [...new Set(document.querySelectorAll(selector))];
 const VERB = new RegExp(opt.verb);
 const path = el => {let out=[]; while(el && el!==document.body){
   let n=1,s=el;while(s=s.previousElementSibling)if(s.tagName===el.tagName)n++;
   out.unshift(el.tagName.toLowerCase()+':'+n);el=el.parentElement;}return out.join('/');};
 const hex = a => a?'#'+a.slice(0,3).map(x=>Math.round(x).toString(16).padStart(2,'0')).join(''):null;
 const lum = a => a.slice(0,3).map(x=>{x/=255;return x<=.04045?x/12.92:((x+.055)/1.055)**2.4}).reduce((s,x,i)=>s+x*[.2126,.7152,.0722][i],0);
 const clean = t => (t||'').replace(/\s+/g,' ').trim();
 /*HIT_RECT*/
 // ---- 누르는 요소의 이름 (dom-capture-v12). 요소 안에 보이는 글이 없을 때 이름을 붙이는 표준 방법을 차례로 본다:
 //   ① 요소 안의 글(전과 같음) → ② aria-label → ③ 안에 든 보이는 이미지의 alt(여럿이면 이어 붙임) → ④ title
 // ②가 ③보다 먼저인 것은 접근 가능한 이름 계산(aria-label 이 내용보다 먼저)과 같은 순서. 글이 있는 요소는 건드리지 않는다
 const nameOf = el => {const al=clean(el.getAttribute('aria-label'));if(al)return [al,'aria-label'];
   const alts=[...el.querySelectorAll('img')].filter(i=>{const q=i.getBoundingClientRect(),t=getComputedStyle(i);return q.width>0&&q.height>0&&t.visibility!=='hidden';})
     .map(i=>clean(i.getAttribute('alt'))).filter(Boolean);
   if(alts.length)return [alts.join(' ').slice(0,200),'img_alt'];
   const ti=clean(el.getAttribute('title'));return ti?[ti.slice(0,200),'title']:null;};
 // ---- 글자색·배경색 (B36). 화면에 보이는 색을 잰다: 글자를 그리는 요소의 글자색, 그 글자 뒤에 실제로 깔리는 색
 // 색 값 -> [r,g,b,a]. rgb()/rgba() 가 아닌 표기(color(), oklch() 등)는 읽지 않음(null)
 const rgba = v => {if(!/^rgba?\(/.test(v||''))return null;const a=(v.match(/[\d.]+/g)||[]).map(Number);
   return a.length>=3?[a[0],a[1],a[2],a.length>3?a[3]:1]:null;};
 // 위 층을 아래 층 위에 얹은 색. 아래가 모름(null)이면 위가 불투명할 때만 정해짐
 const over = (top,under) => {if(top[3]>=1)return top;if(under===null)return null;if(top[3]<=0)return under;
   const a=top[3]+under[3]*(1-top[3]);if(a<=0)return [0,0,0,0];
   return [0,1,2].map(i=>(top[i]*top[3]+under[i]*under[3]*(1-top[3]))/a).concat([a]);};
 // 요소 안에서 글자를 직접 그리는 요소들(자기 글자 노드가 있는 보이는 요소). own = 그 요소가 직접 가진 글자 수
 const textEls = el => {const out=[];for(const n of [el,...el.querySelectorAll('*')]){
     let own=0;for(const c of n.childNodes)if(c.nodeType===3)own+=c.nodeValue.trim().length;if(!own)continue;
     const q=n.getBoundingClientRect(),st=getComputedStyle(n);
     if(!q.width||!q.height||st.visibility==='hidden'||st.display==='none'||st.opacity==='0')continue;
     out.push({n,own});}return out;};
 // 글자 한 점과 그 뒤 한 점의 색. 맨 위 조상부터 글자 요소까지 층을 차례로 얹음.
 // 층마다: 배경색 -> (배경 이미지·그러데이션이 있으면 그 자리는 모름) -> 자식. opacity<1 인 요소는 그 묶음을 통째로 반투명하게 얹음
 const paint = te => {const chain=[];for(let n=te;n;n=n.parentElement)chain.unshift(n);
   // 움직이는 중인 값은 재는 때에 따라 달라지므로, 끝이 있는 애니메이션·전환은 끝난 상태로 놓고 재고 되돌림.
   // 끝없이 도는 애니메이션이 색·투명도를 바꾸면 한 값으로 정할 수 없음
   const moved=[];let endless=false;
   for(const n of chain)for(const a of (n.getAnimations?n.getAnimations():[])){try{
     const tm=a.effect&&a.effect.getComputedTiming();if(!tm)continue;
     if(isFinite(tm.endTime)){moved.push([a,a.currentTime]);a.currentTime=tm.endTime;}
     else if(a.effect.getKeyframes().some(k=>'opacity' in k||'color' in k||'backgroundColor' in k||'background' in k))endless=true;
   }catch(e){}}
   const st=getComputedStyle(te);let why=endless?'끝없이 도는 애니메이션이 색·투명도를 바꿈':null,bwhy=null;const ops=[];
   const fill=rgba(st.webkitTextFillColor)||rgba(st.color);
   if(!fill)why='글자색 표기를 읽지 못함';else if(fill[3]<=0)why='글자색이 투명(배경을 글자 모양으로 오려 쓴 글 등)';
   const go=(i,under)=>{const n=chain[i],s=getComputedStyle(n);let o=parseFloat(s.opacity);if(!(o>=0&&o<=1))o=1;
     if(o<=0){
       // 완전히 투명: 투명도 전환·애니메이션이 걸린 것은 스크롤 등장 요소(하네스가 보이는 요소로 다룸) -> 다 나타난 상태로 잼. 아니면 재지 못함
       const moving=s.transitionDuration.split(',').some(x=>parseFloat(x)>0);
       if((/opacity|all/.test(s.transitionProperty)&&moving)||s.animationName!=='none')o=1;
       else why=why||('요소가 완전히 투명(opacity 0, '+n.tagName.toLowerCase()+')해 보이는 색을 정할 수 없음');}
     if(o<1)ops.push(n.tagName.toLowerCase()+' '+o);
     let b=o<1?[0,0,0,0]:under;
     const c=rgba(s.backgroundColor);if(s.backgroundColor&&!c&&!/^transparent$/.test(s.backgroundColor)){b=null;bwhy=bwhy||'배경색 표기를 읽지 못함';}
     if(c&&c[3]>0)b=over(c,b);
     if(s.backgroundImage&&s.backgroundImage!=='none'){b=null;bwhy=bwhy||('배경이 '+(/gradient\(/.test(s.backgroundImage)?'그러데이션':'이미지')+'라 한 색으로 정할 수 없음 ('+n.tagName.toLowerCase()+')');}
     let bg,fg;
     if(i===chain.length-1){bg=b;fg=fill&&b!==null?over(fill,b):(fill&&fill[3]>=1?fill:null);}
     else [bg,fg]=go(i+1,b);
     if(o<1){const lay=x=>x===null?null:over([x[0],x[1],x[2],x[3]*o],under);bg=lay(bg);fg=lay(fg);}
     return [bg,fg];};
   let [bg,fg]=go(0,[255,255,255,1]);
   if(bg&&bg[3]<1)bg=over(bg,[255,255,255,1]);if(fg&&fg[3]<1)fg=over(fg,[255,255,255,1]);
   if(!why&&(!bg||!fg))why=bwhy;   // 모르는 층 위에 불투명한 색이 덮였으면 잴 수 있음
   const size=parseFloat(st.fontSize),weight=parseInt(st.fontWeight)||400;
   for(const [a,at] of moved){try{a.currentTime=at;}catch(e){}}
   return {fg,bg,why,declared:fill,ops,size,weight};};
 const visible = n => {const q=n.getBoundingClientRect();return q.width>0&&q.height>0;};
 const sig = n => n.tagName+'.'+[...n.classList].filter(c=>!/\d/.test(c)).sort().join('.');
 // 투명(opacity 0) 요소: 투명도 전환·애니메이션이 걸려 있으면 스크롤 등장 요소(reveal)로 보고 남김, 아니면 숨김
 const fade = el => {let n=el,reveal=false;while(n&&n.nodeType===1){const t=getComputedStyle(n);
   if(t.opacity==='0'){const moving=t.transitionDuration.split(',').some(x=>parseFloat(x)>0);
     if((/opacity|all/.test(t.transitionProperty)&&moving)||t.animationName!=='none')reveal=true;else return 'hidden';}
   n=n.parentElement;}return reveal?'reveal':'shown';};
 const media=[...document.querySelectorAll('img,video,picture,canvas,iframe')].map(m=>{const q=m.getBoundingClientRect();
   return {m,x:q.x+scrollX,y:q.y+scrollY,w:q.width,h:q.height};}).filter(q=>q.w>0&&q.h>0);
 // 글 상자의 절반 넘게 덮는 이미지·영상이 있고 그 매체가 이 요소 안에 든 것이 아니면 "이미지 위의 글"
 const onMedia=(el,r)=>{const x=r.x+scrollX,y=r.y+scrollY,area=r.width*r.height;if(!area)return false;
   return media.some(q=>!el.contains(q.m)&&!q.m.contains(el)&&
     Math.max(0,Math.min(x+r.width,q.x+q.w)-Math.max(x,q.x))*Math.max(0,Math.min(y+r.height,q.y+q.h)-Math.max(y,q.y))>area/2);};
 // 반복 묶음: 같은 모양 형제 4개 이상(이미지·링크를 품은 카드, 한 화면보다 작음, 입력·참여 버튼 없음) -> 요소 1개
 let cands=[];
 for(const par of document.body.querySelectorAll('*')){
   if(par.closest(opt.chrome+',form,script,style,template,svg'))continue;
   const kids=[...par.children].filter(visible);if(kids.length<4)continue;
   const cnt=new Map();for(const k of kids){const s=sig(k);cnt.set(s,(cnt.get(s)||0)+1);}
   let best=null,n=0;for(const [s,c] of cnt)if(c>n){best=s;n=c;}
   if(n<4||n<kids.length*0.6)continue;
   const items=kids.filter(k=>sig(k)===best);
   if(Math.max(...items.map(k=>k.getBoundingClientRect().height))>innerHeight*0.9)continue;
   if(!items.every(k=>k.matches('a,img,picture')||k.querySelector('img,a,picture')))continue;
   if(items.some(k=>k.querySelector('input,select,textarea')||clean(k.innerText).length>300))continue;
   if(items.some(k=>[k,...k.querySelectorAll('button,[role="button"]')].some(b=>b.matches('button,[role="button"]')&&VERB.test(clean(b.innerText)))))continue;
   cands.push({par,items});
 }
 const groups=cands.filter(g=>!cands.some(o=>o!==g&&o.par.contains(g.par)));
 const groupOf=el=>groups.find(g=>g.par!==el&&g.par.contains(el));
 const done=new Set();
 const rnd=x=>Math.round(x*opt.pow)/opt.pow;
 const box=r=>[r.x+scrollX,r.y+scrollY,r.width,r.height].map(rnd);
 // 재는 순간에도 시간으로 도는 애니메이션(끝없이 도는 것, 기다리는 한도를 넘긴 것)이 걸린 요소: 자신이나 조상이 그 대상이면 값이 흔들릴 수 있음
 const live=new Map();
 for(const a of document.getAnimations()){try{
   if(a.playState!=='running'||!(a.timeline instanceof DocumentTimeline)||!a.effect||!a.effect.target)continue;
   const t=a.effect.target;if(!live.has(t))live.set(t,new Set());live.get(t).add(a.animationName||a.transitionProperty||'animation');}catch(e){}}
 const movingOf=el=>{const names=new Set();for(let n=el;n&&n.nodeType===1;n=n.parentElement)for(const x of (live.get(n)||[]))names.add(x);return [...names].sort();};
 // 꺼진 상태의 표준 표시: disabled 속성(꺼진 fieldset 안 포함, :disabled), aria-disabled="true". class 이름은 보지 않음
 const offSign=el=>el.matches(':disabled')?(el.hasAttribute('disabled')?'disabled 속성':'꺼진 fieldset 안(:disabled)'):
   el.getAttribute('aria-disabled')==='true'?'aria-disabled="true"':null;
 // 캐러셀을 넘기는 단추: WAI-ARIA 캐러셀 패턴의 표시가 있을 때만. 묶음(aria-roledescription="carousel") 안에 있고,
 // 그 묶음이 슬라이드(aria-roledescription="slide" 또는 role="tabpanel")를 표시해 두었고, 단추가 슬라이드 밖에 있음.
 // 슬라이드 안의 단추는 내용이라 건드리지 않는다. class 이름은 보지 않는다.
 const carouselControl=el=>{const c=el.closest('[aria-roledescription="carousel" i]');if(!c)return false;
   const S='[aria-roledescription="slide" i],[role="tabpanel"]';if(!c.querySelector(S))return false;
   const s=el.closest(S);return !(s&&c.contains(s));};
 const sticky=el=>{let p=el;while(p&&p.nodeType===1){if(['fixed','sticky'].includes(getComputedStyle(p).position))return true;p=p.parentElement;}return false;};
 // 화면에 고정된 작은 위젯(채팅·맨 위로 등): 가장 가까운 position:fixed 상자가 작을 때
 const widget=el=>{let p=el;while(p&&p.nodeType===1){if(getComputedStyle(p).position==='fixed'){const q=p.getBoundingClientRect();
   return q.width<=innerWidth*opt.widget_w&&q.width*q.height<=innerWidth*innerHeight*opt.widget_area;}p=p.parentElement;}return false;};
 // 입력 칸이 화면에 있는가: 보이면 'shown', 원래 컨트롤은 숨기고 감싼 상자(부모·조부모)가 보이면 'styled', 둘 다 아니면 null
 const shownField=f=>{const t=getComputedStyle(f);if(visible(f)&&t.visibility!=='hidden')return t.opacity==='0'?'styled':'shown';
   return [f.parentElement,f.parentElement&&f.parentElement.parentElement].some(n=>n&&n!==document.body&&visible(n)&&getComputedStyle(n).visibility!=='hidden')?'styled':null;};
 // ---- 입력 칸 (dom-capture-v6): 요소 하나에 칸 하나, 하나를 고르는 묶음(같은 name 의 radio, role=radiogroup)은 칸 하나
 const labelOf=f=>{const lab=(f.id&&document.querySelector('label[for="'+CSS.escape(f.id)+'"]'))||f.closest('label');return clean(lab&&lab.innerText).slice(0,60);};
 // 표로 짠 양식: 같은 줄의 th, 정의 목록의 dt 를 항목 이름으로
 const sideOf=f=>{const row=f.closest('tr'),dd=f.closest('dd');
   return clean((row&&row.querySelector('th')&&row.querySelector('th').innerText)||(dd&&dd.previousElementSibling&&dd.previousElementSibling.tagName==='DT'&&dd.previousElementSibling.innerText)||'').slice(0,40);};
 const HEADS='h1,h2,h3,h4,h5,h6,[role="heading"],legend,dt,caption';
 const CTL='input:not([type="hidden"]),select,textarea,[role="radio"]';
 const markOf=(req,marks)=>req?'attr':/[*＊]|필수/.test(marks)?'label':/선택\s*(?:사항|입력|항목)|[(\[]\s*선택\s*[)\]]/.test(marks)?'optional':null;
 // 묶음의 제목: 묶음 표시(aria-label·aria-labelledby) → 이 묶음만 든 fieldset 의 legend → 이 묶음만 든 줄의 th·dt → 묶음 바로 위 제목 요소. 없으면 ''
 const groupTitle=(members,rg)=>{
   if(rg){const refs=(rg.getAttribute('aria-labelledby')||'').split(/\s+/).filter(Boolean).map(i=>document.getElementById(i)).filter(Boolean);
     const t=clean(rg.getAttribute('aria-label')||refs.map(n=>n.innerText).join(' '));if(t)return t.slice(0,60);}
   const only=n=>[...n.querySelectorAll(CTL)].every(c=>members.includes(c));
   const fs=members[0].closest('fieldset');
   if(fs&&members.every(m=>fs.contains(m))&&only(fs)){const lg=fs.querySelector('legend');const t=clean(lg&&lg.innerText);if(t)return t.slice(0,60);}
   for(const b of [members[0].closest('tr'),members[0].closest('dd')])
     if(b&&members.every(m=>b.contains(m))&&only(b)){const t=sideOf(members[0]);if(t)return t;}
   let c=rg||members[0];while(c.parentElement&&!members.every(m=>c.contains(m)))c=c.parentElement;   // 선택지를 모두 담는 가장 작은 상자
   const head=n=>{const q=n&&n.previousElementSibling;return q&&q.matches(HEADS)?clean(q.innerText).slice(0,60):'';};
   if(!rg&&members.length>1&&c!==members[0]){let k=members[0];while(k.parentElement&&k.parentElement!==c)k=k.parentElement;const t=head(k);if(t)return t;}
   for(let i=0,n=c;i<4&&n&&n!==document.body&&only(n);i++,n=n.parentElement){if(n.previousElementSibling)return head(n);}
   return '';};
 const choiceField=(members,rg,key)=>{
   const opts=members.map(m=>clean(m.matches('input')?(m.getAttribute('aria-label')||labelOf(m)||m.value):(m.getAttribute('aria-label')||m.innerText)).slice(0,40)).filter(Boolean);
   const title=groupTitle(members,rg);
   const req=members.some(m=>m.required||m.getAttribute('aria-required')==='true')||!!(rg&&rg.getAttribute('aria-required')==='true');
   return {name:title||opts.join(' / ').slice(0,80)||key||'입력 항목',key:key||'',type:'radio',control:'choice',options:opts.slice(0,20),
     mark:markOf(req,title+' '+opts.join(' ')),hint:' '+opts.join(' '),ac:'',choice:true,group:key||null,titled:!!title,
     styled:members.some(m=>m.matches('input')&&shownField(m)==='styled')};};
 const fieldSeen=new Set(),radioDone=new Set();
 let out=[],kept=[],chromeSkipped=0,hiddenFields=0;
 for(const el0 of nodes){
   let el=el0;const g=groupOf(el0);
   if(g){if(done.has(g))continue;done.add(g);el=g.par;}
   const hit=hitRect(el);let r=hit.r,s=getComputedStyle(el);const tag=el.tagName.toLowerCase();
   // 꾸민 입력(원래 컨트롤을 숨기고 겉모양만 보임): 폼 밖 입력도 감싼 상자의 자리로 남김
   if((!r.width||!r.height||s.display==='none')&&['input','select','textarea'].includes(tag)&&!el.closest('form')&&shownField(el)){
     const w=[el.parentElement,el.parentElement.parentElement].find(n=>n&&visible(n));r=w.getBoundingClientRect();s=getComputedStyle(w);}
   if(!r.width||!r.height||s.visibility==='hidden'||s.display==='none')continue;
   if(r.right+scrollX<=0||r.bottom+scrollY<=0)continue;
   // 투명한 입력 컨트롤(겉모양 위에 투명하게 얹은 꾸민 입력)은 감싼 상자가 보이면 숨김이 아님
   const ownClear=['input','select','textarea'].includes(tag)&&s.opacity==='0'&&el.parentElement;
   const op=fade(ownClear?el.parentElement:el);if(op==='hidden')continue;
   if(el.closest('script,style,template'))continue;
   if(g){
     const head=g.items.slice(0,3).map(k=>clean(k.innerText||k.getAttribute('alt')).slice(0,60)).filter(Boolean).join(' / ');
     // 묶음 안의 누를 수 있는 것(링크, 버튼)의 수와 앞 3개의 글: 묶음을 참여 버튼 후보로 남기는 데 씀. 참여 버튼인지는 판단하지 않음
     const clicks=[...el.querySelectorAll('a[href],button,[role="button"]')].filter(k=>visible(k)&&!k.parentElement.closest('a[href],button,[role="button"]'));
     out.push({dom_id:el.id,dom_path:path(el),kind:'info',text:head||null,text_chars:head.length,bbox:box(r),sticky:sticky(el),
       interactive:false,interaction:'none',font_px:rnd(parseFloat(s.fontSize)),font_weight:parseInt(s.fontWeight)||400,
       fg:null,bg:null,contrast:null,off:null,moving:movingOf(el),label:'반복 '+g.items.length+'개 묶음'+(head?': '+head.split(' / ')[0].slice(0,20):''),
       href:null,fields:null,explicit_destination:null,reveal:op==='reveal',plain_link:false,repeat_n:g.items.length,
       repeat_click:clicks.length,repeat_labels:clicks.map(k=>clean(k.innerText||k.getAttribute('aria-label')||k.getAttribute('title')).slice(0,40)).filter(Boolean).slice(0,3),
       ui:{},row_n:1,submit:false,form_action:null,onclick:null,data_url:null,in_dialog:false,bt:'',chrome:null,in_form:false,source:'dom'});
     kept.push(el);continue;
   }
   if(el.closest('form') && !['form','button','a'].includes(tag))continue;
   if(el.parentElement?.closest('button,a,[role="button"],[role="tab"],summary,[data-bibo-kind],[id*="benefit"],.coupon,.benefit'))continue;
   if(tag==='input' && ['hidden','submit','button'].includes(el.type))continue;
   const role=el.getAttribute('role');
   const inRg=el.parentElement&&el.parentElement.closest('[role="radiogroup"]');
   if(inRg&&((tag==='input'&&el.type==='radio')||role==='radio'||el.closest('[role="radio"]')))continue;
   if(tag==='input'&&el.type==='radio'&&el.name&&!el.form&&radioDone.has(el.name))continue;
   // 사이트 공통 영역(머리말·메뉴·꼬리말) 안: 누를 수 있는 것만 내보내고(참여 버튼인지는 파이썬이 판단), 글·이미지는 뺌
   const zoneEl=el.closest(opt.chrome),zone=zoneEl?(zoneEl.getAttribute('role')||zoneEl.tagName.toLowerCase()):widget(el)?'화면 고정 위젯':null;
   if(zone&&!el.matches('a,button,[role="button"]')){chromeSkipped++;continue;}
   let text=tag==='select'?clean(el.selectedOptions[0]?.text):clean(el.innerText||el.getAttribute('alt')||el.getAttribute('aria-label')||el.getAttribute('placeholder'));
   // 이름이 어디서 왔나: 요소 안의 글이면 null, 아니면 출처. 누르는 요소에 글이 없으면 nameOf 의 순서로 찾음
   let nameSrc=null;const press=el.matches(opt.press);
   if(press){if(!text){const n=nameOf(el);if(n){text=n[0];nameSrc=n[1];}}
     else if(!clean(el.innerText))nameSrc=clean(el.getAttribute('alt'))?'alt':'aria-label';}
   if(!text&&!['form','input','select','textarea','img'].includes(tag)&&role!=='radiogroup')continue;
   // 글자색·배경색·글자 크기는 글자를 그리는 요소에서 잰다 (B36). 버튼 자신이 아니라 그 안의 주 문구 요소
   //  - 주 문구 = 직접 가진 글자가 가장 많은 요소(같으면 문서에서 먼저 나온 것). 입력 칸·이미지·폼은 요소 자신
   //  - 배경 이미지·그러데이션, 이미지·영상 위의 글, 읽지 못한 색은 대비를 null 로 두고 까닭을 남김 (추측해 채우지 않음)
   const cnote=[];let te=el;
   if(!['input','select','textarea','img','form'].includes(tag)){
     const ts=textEls(el);
     if(ts.length){let best=ts[0];for(const x of ts)if(x.own>best.own)best=x;te=best.n;
       const cols=new Set(ts.map(x=>getComputedStyle(x.n).color));
       if(te!==el)cnote.push('글자색·글자 크기는 글자를 그리는 안쪽 요소 <'+te.tagName.toLowerCase()+'>에서 잼');
       if(cols.size>1)cnote.push('글자 요소 '+ts.length+'개의 글자색이 '+cols.size+'가지: 글자가 가장 많은 "'+clean(te.innerText).slice(0,20)+'" 기준');}
   }
   const pt=paint(te);
   // 그려진 글자가 없는 누르는 요소(이름이 이미지의 alt·title 에서 옴): 글자는 이미지 안에 있거나 없어서 글자 크기·색 대비를 DOM 으로 잴 수 없음.
   // 요소의 CSS 글자 크기·글자색은 화면에 그려진 글자의 것이 아니므로 내지 않는다 (null)
   const noGlyph=press&&(nameSrc==='img_alt'||nameSrc==='title');
   // 꺼진 채 저장된 누르는 요소: 지금 색은 누를 수 있는 상태의 색이 아님 -> 대비를 재지 않고 색도 내지 않음 (켜진 색을 추측하지 않음)
   const off=el.matches('button,a,summary,[role="button"],[role="tab"]')?offSign(el):null;
   let cwhy=noGlyph?'그려진 글자가 없음(이름을 '+(nameSrc==='img_alt'?'안에 든 이미지의 alt':'title')+'에서 읽음): 글자가 이미지 안에 있으면 색을 잴 수 없음':
     off?'꺼진 상태로 저장됨('+off+'): 누를 수 있는 상태의 색이 아님':pt.why;if(!cwhy&&onMedia(el,r))cwhy='글이 이미지·영상 위에 있어 배경을 한 색으로 정할 수 없음';
   if(!cwhy&&(!pt.fg||!pt.bg))cwhy='배경을 한 색으로 정할 수 없음';
   // 못 잰 경우 글자색은 적힌 색 그대로(겹쳐 계산한 값이 아님), 배경은 null
   const fg=off||noGlyph?null:cwhy?(pt.declared&&pt.declared[3]>0?pt.declared:null):pt.fg,bg=cwhy?null:pt.bg;
   const a=cwhy?null:lum(pt.fg),b=cwhy?null:lum(pt.bg);
   if(cwhy)cnote.push('대비 못 잼: '+cwhy);
   else{const d=pt.declared;if(d&&(d[3]<1||hex(d)!==hex(pt.fg)))cnote.push('글자·배경에 투명도가 있어 겹쳐 보이는 색으로 계산'+(pt.ops.length?' (opacity: '+pt.ops.join(', ')+')':''));}
   let kind=el.getAttribute('data-bibo-kind')||(tag==='h1'?'hero':tag==='form'?'form':
     ['input','select','textarea'].includes(tag)||role==='radiogroup'?'input':tag==='summary'?'button':
     tag==='button'||role==='button'||role==='tab'?'cta':
     tag==='a'?'cta':tag==='img'?'image':el.matches('[id*="benefit"],.coupon,.benefit')?'benefit':'text');
   let fields=[];
   const formDone=new Set();
   const units=tag==='form'?[...el.querySelectorAll('input,select,textarea,[role="radiogroup"]')]:(['input','select','textarea'].includes(tag)||role==='radiogroup')?[el]:[];
   for(const f of units){
     if(fieldSeen.has(f))continue;fieldSeen.add(f);                       // 요소 하나는 한 번만
     if(f.matches('[role="radiogroup"]')){
       const nat=[...f.querySelectorAll('input[type="radio"]')];
       const mem=nat.length?nat.filter(m=>shownField(m)):[...f.querySelectorAll('[role="radio"]')].filter(visible);
       if(nat.length)hiddenFields+=nat.length-mem.length;
       if(mem.length)fields.push(choiceField(mem,f,(nat[0]&&nat[0].name)||f.id||''));
       continue;
     }
     if(['hidden','submit','button','reset','image'].includes(f.type))continue;
     if(f.type==='radio'&&f.closest('[role="radiogroup"]'))continue;      // 묶음에서 이미 냄
     if(f.type==='radio'&&f.name){
       // 같은 name 의 radio = 하나를 고르는 묶음 (같은 폼 안, 폼 밖이면 폼 밖끼리)
       if(formDone.has(f.name))continue;formDone.add(f.name);if(!f.form)radioDone.add(f.name);
       const all=[...document.querySelectorAll('input[type="radio"]')].filter(m=>m.name===f.name&&m.form===f.form&&!m.closest('[role="radiogroup"]'));
       const mem=all.filter(m=>shownField(m));hiddenFields+=all.length-mem.length;
       if(mem.length)fields.push(choiceField(mem,null,f.name));
       continue;
     }
     const shown=shownField(f);if(!shown){hiddenFields++;continue;}
     const side=sideOf(f),labText=labelOf(f);
     const name=clean(f.getAttribute('aria-label')||labText||f.getAttribute('placeholder')||side||f.name||f.id||'')||'입력 항목';
     // 필수 표시: 속성(required·aria-required) → 이름표의 * 또는 '필수' → '(선택)'. 아무 표시도 없으면 null (파이썬이 판단)
     const mark=markOf(f.required||f.getAttribute('aria-required')==='true',labText+' '+side+' '+clean(f.getAttribute('placeholder')));
     const sel=f.tagName==='SELECT';
     // 종류: 글자 입력 text / 선택 상자 select / 체크 checkbox / 하나 고르기 choice / 그 밖(파일·슬라이더 등) other
     const control=sel?'select':f.type==='checkbox'?'checkbox':f.type==='radio'?'choice':['file','range','color'].includes(f.type)?'other':'text';
     fields.push({name,key:f.name||f.id||'',type:f.type||f.tagName.toLowerCase(),control,
       options:sel?[...f.options].map(o=>clean(o.text).slice(0,40)).filter(Boolean).slice(0,20):null,
       mark,hint:clean(f.getAttribute('placeholder')).slice(0,40)+' '+side,
       ac:(f.getAttribute('autocomplete')||'').toLowerCase(),choice:sel||['radio','checkbox','range','color'].includes(f.type),
       group:['radio','checkbox'].includes(f.type)&&f.name?f.name:null,styled:shown==='styled'});
   }
   // 버튼 성격 사실: 탭·펼치기, 같은 모양 형제 줄, 폼 제출, 정적 목적지 단서
   let item=el;while(item.parentElement&&item.parentElement!==document.body&&[...item.parentElement.children].filter(visible).length===1)item=item.parentElement;
   const row_n=item.parentElement?[...item.parentElement.children].filter(k=>visible(k)&&sig(k)===sig(item)).length:1;
   const form=el.closest('form');
   const submit=!!form&&tag==='button'&&(el.getAttribute('type')||'submit').toLowerCase()==='submit';
   let bt=text;for(const d of el.querySelectorAll('del,s,strike')){const t=clean(d.innerText);if(t)bt=bt.replace(t,' ');}
   out.push({dom_id:el.id,dom_path:path(el),kind,text:text||null,text_chars:text.length,bbox:box(r),
     sticky:sticky(el),interactive:['cta','form','input'].includes(kind),interaction:['cta','form','input'].includes(kind)?'tap':'none',
     font_px:noGlyph?null:rnd(pt.size),font_weight:noGlyph?null:pt.weight,color_note:cnote,off,moving:movingOf(el),
     name_src:nameSrc,box_grew:hit.grew?hit.own.map(rnd):null,
     fg:hex(fg),bg:hex(bg),contrast:a===null?null:Math.round((Math.max(a,b)+.05)/(Math.min(a,b)+.05)*100)/100,
     label:kind==='cta'?text:null,href:el.getAttribute('href'),fields:fields.length?fields:null,
     explicit_destination:el.getAttribute('data-bibo-destination'),reveal:op==='reveal',
     plain_link:tag==='a'&&!el.hasAttribute('data-bibo-kind')&&role!=='button'&&role!=='tab',repeat_n:null,
     ui:{tab:role==='tab'||el.hasAttribute('aria-selected')||!!el.closest('[role="tablist"]'),
         expand:tag==='summary'||el.hasAttribute('aria-expanded')||el.hasAttribute('aria-controls'),
         carousel:carouselControl(el)},
     row_n,submit,form_action:submit?(form.getAttribute('action')||''):null,onclick:el.getAttribute('onclick'),
     data_url:el.getAttribute('data-href')||el.getAttribute('data-url')||el.getAttribute('data-link'),
     in_dialog:!!el.closest('dialog,[role="dialog"],[role="alertdialog"],[aria-modal="true"]'),bt,chrome:zone,in_form:!!form,source:'dom',
     tag,target:(el.getAttribute('target')||(form&&submit&&form.getAttribute('target'))||'').toLowerCase(),
     search:!!el.closest('[role="search"]')||(tag==='form'&&!!el.querySelector('input[type="search"]'))||(tag==='input'&&el.type==='search')});
   kept.push(el);
 }
 window.__pipoEls=kept;   // 캡처 준비(CAPTURE_PREP)가 같은 요소를 다시 찾는 데 씀. 측정값에는 영향 없음
 // 처음부터 떠 있는 팝업: 대화상자 표시(dialog[open]·role=dialog·aria-modal)가 보이는 것, 또는 화면을 덮는 고정 층(본문이 아닌 것)
 const vw=innerWidth,vh=innerHeight,shownBox=n=>visible(n)&&getComputedStyle(n).visibility!=='hidden'&&fade(n)!=='hidden';
 const bodyChars=clean(document.body.innerText).length;
 const covers=[...document.body.querySelectorAll('*')].filter(n=>{const t=getComputedStyle(n);
   if(t.position!=='fixed'||t.pointerEvents==='none'||!(parseInt(t.zIndex)>0)||!shownBox(n))return false;
   const q=n.getBoundingClientRect();return q.width>=vw*0.9&&q.height>=vh*0.9&&clean(n.innerText).length<=bodyChars*0.5;});
 let dialogs=[...document.querySelectorAll('dialog[open],[role="dialog"],[role="alertdialog"],[aria-modal="true"]')].filter(shownBox);
 // 덮는 층에 글·버튼이 있으면 그 층이 팝업. 빈 층(어두운 배경)은 팝업으로 세지 않고, 대화상자 표시가 없을 때는
 // 그 배경 위(z-index가 같거나 큼)에 뜬 고정 상자를 팝업으로 봄
 const hasBody=n=>clean(n.innerText).length>0||!!n.querySelector('button,a,img,input');
 for(const c of covers)if(hasBody(c)&&!dialogs.some(d=>d.contains(c)||c.contains(d)))dialogs.push(c);
 if(!dialogs.length){const back=covers.filter(c=>!hasBody(c));
   if(back.length){const z=Math.min(...back.map(c=>parseInt(getComputedStyle(c).zIndex)));
     for(const n of document.body.querySelectorAll('*')){const t=getComputedStyle(n);
       if(t.position==='fixed'&&parseInt(t.zIndex)>=z&&!covers.includes(n)&&shownBox(n)&&hasBody(n))dialogs.push(n);}}}
 dialogs=dialogs.filter(d=>!dialogs.some(o=>o!==d&&o.contains(d)));
 const CLOSE=new RegExp(opt.close,'i');
 const modals=dialogs.map(d=>{const q=d.getBoundingClientRect();
   const full=q.width>=vw*0.9&&q.height>=vh*0.9;
   const closer=[...d.querySelectorAll('button,a,[role="button"],input[type="button"],form[method="dialog"] button')].find(b=>visible(b)&&CLOSE.test(clean(b.innerText||b.value||'')+' '+(b.getAttribute('aria-label')||'')+' '+(b.getAttribute('title')||'')));
   return {dom_id:d.id,dom_path:path(d),text:clean(d.innerText).slice(0,120),bbox:box(q),
     blocking:d.getAttribute('aria-modal')==='true'||full||covers.some(c=>c.contains(d)||c!==d),
     sign:d.matches('dialog[open]')?'dialog[open]':d.getAttribute('aria-modal')==='true'?'aria-modal':d.getAttribute('role')?'role='+d.getAttribute('role'):'화면을 덮는 고정 층',
     close_bbox:closer?box(closer.getBoundingClientRect()):null,close_label:closer?clean(closer.innerText||closer.getAttribute('aria-label')||closer.getAttribute('title')||'').slice(0,20):null};});
 // 진행 표시: role=progressbar·progress 태그, aria-current=step 인 단계 줄
 const prog=[];
 for(const n of document.querySelectorAll('[role="progressbar"],progress')){if(!shownBox(n))continue;
   prog.push({sign:'progressbar',now:n.getAttribute('aria-valuenow')??n.getAttribute('value'),max:n.getAttribute('aria-valuemax')??n.getAttribute('max'),
     text:clean(n.getAttribute('aria-valuetext')||n.innerText).slice(0,60),y:box(n.getBoundingClientRect())[1]});}
 for(const n of document.querySelectorAll('[aria-current="step"]')){if(!shownBox(n))continue;
   const sib=[...n.parentElement.children].filter(visible);
   prog.push({sign:'aria-current=step',now:String(sib.indexOf(n)+1),max:String(sib.length),text:clean(n.innerText).slice(0,60),y:box(n.getBoundingClientRect())[1]});}
 const de=document.documentElement;
 // 내용 영역의 이미지 수 (사실만: 이미지 내용은 보지 않음). 작은 것(가로·세로 중 하나라도 opt.img_min 미만), 공통 영역·고정 위젯 안의 것, 숨긴 것은 뺌
 const imgStat={count:0,with_alt:0,area_px:0,background_count:0};
 const counted=n=>{const q=n.getBoundingClientRect(),t=getComputedStyle(n);
   if(q.width<opt.img_min||q.height<opt.img_min||t.visibility==='hidden'||t.display==='none')return null;
   if(q.right+scrollX<=0||q.bottom+scrollY<=0||n.closest(opt.chrome)||widget(n)||n.closest('script,style,template'))return null;
   return q;};
 for(const im of document.querySelectorAll('img')){const q=counted(im);if(!q)continue;
   imgStat.count++;if(clean(im.getAttribute('alt')))imgStat.with_alt++;imgStat.area_px+=q.width*q.height;}
 // CSS 배경으로 넣은 이미지(url)는 요소로 내지 않으므로 수만 따로 센다
 for(const n of document.querySelectorAll('body *')){if(/url\(/.test(getComputedStyle(n).backgroundImage||'')&&counted(n))imgStat.background_count++;}
 return {images:imgStat,height:Math.max(document.documentElement.scrollHeight,innerHeight),width:Math.max(document.documentElement.scrollWidth,innerWidth),
   elements:out,chrome_skipped:chromeSkipped,title:document.title,broken_images:[...document.images].filter(x=>!x.complete||!x.naturalWidth).length,
   modals,progress:prog,hidden_fields:hiddenFields,scripts:document.querySelectorAll('script:not([type]),script[type*="javascript"],script[type="module"]').length,
   hscroll:{scroll_w:de.scrollWidth,client_w:de.clientWidth,overflow:[getComputedStyle(de).overflowX,getComputedStyle(document.body).overflowX]}};
}""".replace('/*HIT_RECT*/', HIT_RECT_JS)


# 캡처를 찍기 직전에만 화면을 손봄. 측정(DOM_SCRIPT)이 끝난 뒤에 부르므로 사실 값은 바뀌지 않음.
# - 스크롤 등장 요소(측정에서 reveal로 분류한 것)와 같은 이유로 투명한 조상: 투명도 1, 연출용 변형 제거, 전환·애니메이션 끔
# - 화면 고정(position:fixed) 요소: 전체 페이지 캡처에서는 숨김(첫 화면 자리에 한 번 찍혀 본문을 덮지 않게).
#   CAPTURE_RESTORE로 되살린 뒤 첫 화면 캡처에서 요소별로 오려 x_capture에 남김
# - 끈끈이(position:sticky) 요소: 붙지 않은 제자리(흐름 속 원래 자리)에 찍히게 함. 본문의 일부라 숨기지 않음
# 반환 boxes = 캡처 상태에서의 요소 상자(요소별 캡처를 오려 낼 자리). 요소 사실의 bbox와 다를 수 있음(변형 제거·끈끈이 제자리)
CAPTURE_PREP = r"""(opt) => {
 const els=window.__pipoEls||[];
 /*HIT_RECT*/
 const hidden=n=>{const t=getComputedStyle(n);if(t.opacity!=='0')return false;
   const moving=t.transitionDuration.split(',').some(x=>parseFloat(x)>0);
   return (/opacity|all/.test(t.transitionProperty)&&moving)||t.animationName!=='none';};
 const show=new Set();
 for(const i of opt.reveal){let n=els[i];while(n&&n.nodeType===1){if(hidden(n))show.add(n);n=n.parentElement;}}
 for(const n of show)for(const [k,v] of [['transition','none'],['animation','none'],['opacity','1'],['transform','none']])n.style.setProperty(k,v,'important');
 // 전환을 끔: 숨겼다 되살린 고정 요소가 전환 도중(반투명)에 찍히지 않게. 멈춘 상태의 모양은 바뀌지 않음
 const still=document.createElement('style');still.textContent='*,*::before,*::after{transition:none!important}';
 (document.head||document.documentElement).appendChild(still);
 const fixed=[];
 for(const n of document.querySelectorAll('body *')){const pos=getComputedStyle(n).position;
   if(pos==='fixed')fixed.push(n);
   else if(pos==='sticky'){for(const k of ['top','bottom','left','right'])n.style.setProperty(k,'auto','important');n.style.setProperty('position','relative','important');}}
 const inFixed=els.map(el=>fixed.some(f=>f===el||f.contains(el)));
 for(const f of fixed){f.__pipoStyle=f.getAttribute('style');f.style.setProperty('visibility','hidden','important');f.style.setProperty('opacity','0','important');}
 window.__pipoFixed=fixed;
 const box=r=>[r.x+scrollX,r.y+scrollY,r.width,r.height].map(x=>Math.round(x*opt.pow)/opt.pow);
 return {boxes:els.map(el=>box(hitRect(el).r)),fixed:inFixed,fixed_n:fixed.length,revealed:show.size};
}""".replace('/*HIT_RECT*/', HIT_RECT_JS)

CAPTURE_RESTORE = r"""() => {for(const f of window.__pipoFixed||[]){
  if(f.__pipoStyle===null)f.removeAttribute('style');else f.setAttribute('style',f.__pipoStyle);}}"""


# ---- 화면 모양 정보가 저장본에 들어 있는가 (dom-capture-v10)
# 화면 모양을 스크립트가 실행 중에 만들어 넣는 페이지는 브라우저의 "다른 이름으로 저장"에 그 규칙이 담기지 않는다
# (<style>이 빈 채로 저장됨). 그런 저장본을 열면 꾸밈이 빠진 화면이 나오고, 거기서 잰 크기·위치·색은 페이지의 사실이 아니다.
# 잴 수 있는 사실만 센다 (class 이름의 뜻은 보지 않음):
#   empty_style   규칙이 하나도 없는 <style> 요소 수
#   empty_sheet   불러왔지만 규칙이 하나도 없는 스타일시트(link) 수
#   rules         불러온 스타일 규칙 수 (@media 등 안쪽 포함)
#   classed       class가 붙은 보이는 요소 수 (body 안, svg 안쪽 제외)
#   unmatched     그 가운데 자기 class가 불러온 어떤 규칙의 선택자에도 나오지 않는 요소 수
#   bare          그 가운데 계산된 모양이 class 없는 같은 태그의 기본 모양 그대로인 요소 수
#                 (상자 속성은 브라우저 기본값과 같고, 글자 속성은 기본값이거나 부모에게서 물려받은 값)
#   lost          unmatched 이면서 bare 인 요소 수 = class를 붙여 두었는데 걸리는 규칙이 없고 모양도 기본값 그대로
# 판정 (설계 가정이다. 잰 값으로 맞춘 선이 아니라 "이 정도면 화면 모양을 믿을 수 없다"는 원칙으로 정한 선):
#   lost / classed 가 STYLE_STOP_LOST 이상  -> 읽기를 멈춤 (StyleLostError). class를 붙여 둔 보이는 요소의 절반 이상이
#       걸리는 규칙도 없고 모양도 기본값이면, 그 화면에서 잰 버튼 크기·위치·색은 원래 페이지의 것이 아니다
#   STYLE_WARN_LOST 이상                     -> 멈추지 않고 경고 (일부 스타일만 빠진 저장본: 그 부분의 값이 원본과 다를 수 있음)
#   classed 가 STYLE_MIN_CLASSED 미만        -> 판정하지 않음 (요소 몇 개로 비율을 내지 않음)
# 한 가지만 보지 않는 까닭: unmatched 만 보면 class를 스크립트용 표시로만 쓰고 요소 이름·id·style 속성으로 꾸민 정상 페이지가 걸리고,
# bare 만 보면 꾸밈이 거의 없는 단순한 정상 페이지가 걸린다. 빈 <style>·빈 스타일시트 수는 판정에 쓰지 않고 안내에만 적는다
# (정상 페이지에도 빈 것이 있고, 빠진 페이지에 빈 것이 없을 수도 있음).
STYLE_STOP_LOST = 0.5
STYLE_WARN_LOST = 0.2
STYLE_MIN_CLASSED = 10
STYLE_SCRIPT = r"""(opt) => {
 // opt.used·opt.attr = 파일로 불러온 스타일시트(link, @import)의 선택자에 나온 class 이름과 [class...] 선택자.
 // 그 시트는 문서와 출처가 달라 cssRules 로 읽을 수 없어서 파이썬이 내려 준 글에서 뽑아 넘긴다 (_css_selectors)
 const used=new Set(opt.used),attrSel=[...opt.attr];let rules=0,emptyStyle=0,emptySheet=0;
 const walk=list=>{for(const r of list){
   if(r.selectorText){rules++;const t=r.selectorText;
     for(const m of t.matchAll(/\.((?:\\.|[\w-]|[^\x00-\x7f])+)/g))used.add(m[1].replace(/\\(.)/g,'$1'));
     if(/\[class/i.test(t))attrSel.push(t);}
   try{if(r.styleSheet)walk(r.styleSheet.cssRules);else if(r.cssRules)walk(r.cssRules);}catch(e){}}};
 for(const s of document.styleSheets){let n;try{n=s.cssRules.length;walk(s.cssRules);}catch(e){continue;}
   if(n===0){if(s.ownerNode&&s.ownerNode.tagName==='STYLE')emptyStyle++;else emptySheet++;}}
 // 규칙이 없어 styleSheets 에 빈 채로 잡힌 것 말고, 글이 아예 없는 <style> 도 같은 것 (위에서 이미 셈)
 const frame=document.createElement('iframe');
 frame.setAttribute('style','position:fixed;left:0;top:0;width:10px;height:10px;visibility:hidden;border:0');
 document.documentElement.appendChild(frame);
 const fd=frame.contentDocument,base=new Map();
 const BOX=['display','position','float','marginTop','marginRight','marginBottom','marginLeft','paddingTop','paddingRight','paddingBottom','paddingLeft',
   'borderTopWidth','borderRightWidth','borderBottomWidth','borderLeftWidth','borderTopLeftRadius','backgroundColor','backgroundImage','boxShadow',
   'overflowX','overflowY','opacity','transform','zIndex','maxWidth','minHeight','flexGrow','gap'];
 const TEXT=['color','fontSize','fontWeight','fontFamily','lineHeight','textAlign','letterSpacing','textDecorationLine','whiteSpace'];
 // 기본 모양은 같은 태그의 빈 요소로 잰다. 브라우저 기본 모양을 바꾸는 속성(링크의 href, 입력의 type)은 같게 맞춤
 const defaults=el=>{const tag=el.tagName.toLowerCase(),href=el.hasAttribute('href'),type=tag==='input'||tag==='button'?(el.getAttribute('type')||''):'';
   const key=tag+(href?'[href]':'')+'|'+type;
   if(!base.has(key)){let v=null;try{const n=fd.createElement(tag);if(href)n.setAttribute('href','#');if(type)n.setAttribute('type',type);
     fd.body.appendChild(n);const c=fd.defaultView.getComputedStyle(n);
     v={};for(const k of BOX.concat(TEXT))v[k]=c[k];n.remove();}catch(e){}base.set(key,v);}return base.get(key);};
 let classed=0,unmatched=0,bare=0,lost=0,visible=0;
 for(const el of document.body.querySelectorAll('*')){
   if(el===frame||el.closest('svg,script,style,template,head'))continue;
   const q=el.getBoundingClientRect();if(!q.width||!q.height)continue;
   const c=getComputedStyle(el);if(c.display==='none'||c.visibility==='hidden')continue;
   visible++;
   const names=[...el.classList];if(!names.length)continue;
   classed++;
   const un=!names.some(n=>used.has(n))&&!attrSel.some(t=>{try{return el.matches(t);}catch(e){return false;}});
   if(un)unmatched++;
   const d=defaults(el);if(!d)continue;
   const pc=el.parentElement?getComputedStyle(el.parentElement):null;
   if(BOX.every(k=>c[k]===d[k])&&TEXT.every(k=>c[k]===d[k]||(pc&&c[k]===pc[k]))){bare++;if(un)lost++;}}
 frame.remove();
 return {empty_style:emptyStyle,inline_rules:rules,visible,classed,unmatched,bare,lost};
}"""


_CSS_COMMENT = re.compile(r'/\*.*?\*/', re.S)
_CSS_HEAD = re.compile(r'([^{}]+)\{')                       # 여는 중괄호 앞의 글 = 선택자 또는 @규칙의 머리
_CSS_CLASS = re.compile(r'\.((?:\\.|[A-Za-z_\-]|[^\x00-\x7f])(?:\\.|[\w\-]|[^\x00-\x7f])*)')
_CSS_KEYFRAME = re.compile(r'(?:from|to|[\d.]+%)(?:\s*,\s*(?:from|to|[\d.]+%))*')


def _css_selectors(text):
    """스타일시트 글 -> (규칙 수, 선택자에 나온 class 이름 집합, [class...] 선택자 목록). 선언 값은 보지 않는다.
    정확한 CSS 해석이 아니라 "이 class 이름이 어느 선택자에든 나오는가"를 보는 데 쓰는 셈이다 (@규칙의 머리는 건너뜀)."""
    rules, used, attr = 0, set(), []
    for m in _CSS_HEAD.finditer(_CSS_COMMENT.sub(' ', text)):
        head = m[1].split(';')[-1].strip()                # 한 줄에 이어진 선언 뒤의 선택자만
        if not head or head.startswith('@') or _CSS_KEYFRAME.fullmatch(head):
            continue
        rules += 1
        used.update(re.sub(r'\\(.)', r'\1', c) for c in _CSS_CLASS.findall(head))
        if '[class' in head.lower() and len(attr) < 200:
            attr.append(head)
    return rules, used, attr


def _data(png):
    return 'data:image/png;base64,' + base64.b64encode(png).decode('ascii')


_BEN = W.BENEFIT_WORDS + '|' + W.LOTTERY_WORDS


def _benefit_money(text):
    """혜택 금액: 금액 바로 뒤(10자 안)에 혜택 낱말이 오거나, 바로 앞이 혜택 낱말·'최대'일 때만.
    구매 조건(…원 이상 구매)과 가격 표시(정가·판매가 뒤 금액)는 혜택 아님."""
    for m in re.finditer(r'(\d[\d,]*(?:\.\d+)?)\s*(만\s*원|천\s*원|원)', text):
        after, before = text[m.end():m.end() + 10], text[max(0, m.start() - 10):m.start()]
        if re.match(r'\s*(?:이상|이하)?\s*(?:구매|결제|주문)', after) or re.search(W.PRICE_WORDS, before) \
                or re.match(r'\s*(?:쿠폰|할인|혜택|특|최저)\s*가', after):   # 쿠폰가·할인가 = 가격 표시
            continue
        if re.search(_BEN, after) or re.search(r'(?:' + _BEN + r'|페이|캐시|최대)\s*$', before):
            return m
    return None


def _benefit(text):
    if not re.search(_BEN, text):
        return None
    money = _benefit_money(text)
    rate = re.search(r'(\d+(?:\.\d+)?)\s*%', text)
    if not (money or rate):
        return None
    unit = {'만원': 10000, '천원': 1000, '원': 1}
    amount = float(money[1].replace(',', '')) * unit[re.sub(r'\s', '', money[2])] if money else None
    return {'type': 'lottery' if re.search(W.LOTTERY_WORDS, text) else 'max' if '최대' in text else 'rate' if rate else 'fixed',
            'amount_krw': amount, 'rate_pct': float(rate[1]) if rate else None, 'text': text}


_DATE = re.compile(r'(?:\d{4}\s*[./-]\s*)?\d{1,2}\s*[./월]\s*\d{1,2}\s*일?')


def _urgency(text):
    """마감 = 날짜와 기간 표현(까지·~·마감·기간)이 같이 있을 때, 또는 D-n·오늘 마감·마감 임박.
    '대량까지', '접수 마감 14:00'처럼 날짜 없는 말은 행사 마감으로 보지 않음."""
    if (_DATE.search(text) and re.search(r'까지|~|∼|마감|기간', text)) or \
            re.search(r'D\s*-\s*\d|오늘\s*(?:까지|마감)|마감\s*임박', text):
        return 'deadline'
    return 'limited_qty' if re.search(r'한정|선착순|남은\s*수량', text) else 'none'


def _urgency_detail(text):
    """마감 날짜(연도가 보일 때만 ISO), 남은 수량(숫자가 보일 때만). 범위 '2026.12.01~12.31'은 끝 날짜."""
    year = at = None
    for m in re.finditer(r'(?:(\d{4})\s*[./-]\s*)?(\d{1,2})\s*[./월]\s*(\d{1,2})', text):
        year = int(m[1]) if m[1] else year
        mo, d = int(m[2]), int(m[3])
        if year and 1 <= mo <= 12 and 1 <= d <= 31:
            at = f'{year:04d}-{mo:02d}-{d:02d}'
    left = re.search(r'(?:남은\s*수량|잔여)\s*:?\s*(\d[\d,]*)|(\d[\d,]*)\s*개\s*남', text)
    remaining = int((left[1] or left[2]).replace(',', '')) if left else None
    # 처음 공급량(S11): 남은 수와 전체 수가 한 글에 같이 보일 때만. '남은 수량 50 / 1,000개', '1,000개 중 50개 남음'
    total = None
    pair = re.search(r'(?:남은\s*수량|잔여)\s*:?\s*(\d[\d,]*)\s*(?:개|명|장)?\s*/\s*(?:총\s*)?(\d[\d,]*)', text)
    of = re.search(r'(?:총\s*)?(\d[\d,]*)\s*(?:개|명|장)\s*중\s*(\d[\d,]*)\s*(?:개|명|장)\s*남', text)
    if pair:
        remaining, total = (int(x.replace(',', '')) for x in pair.groups())
    elif of:
        total, remaining = (int(x.replace(',', '')) for x in of.groups())
    if total is not None and remaining > total:
        total = None
    return {'deadline_text': text[:80], 'deadline_at': at, 'remaining': remaining, 'supply_total': total}


def _static_target(el):
    """버튼의 정적 목적지 단서: href → onclick·javascript 안 주소 → data-href/url/link → 폼 action. (주소, 근거)"""
    href = el.get('href')
    if href and not href.strip().lower().startswith('javascript:'):
        return href, None
    for code in (href, el.get('onclick')):
        m = re.search(r'''(?:location(?:\.href)?\s*=|location\.(?:assign|replace)\(|window\.open\()\s*['"]([^'"]+)['"]''', code or '')
        if m:
            return m[1], '목적지: onclick·javascript 안 주소'
    if el.get('data_url'):
        return el['data_url'], '목적지: data-href·data-url 속성'
    return href, None


# 앱 설치·앱 이동 문구와 그 문구에 바로 붙은 말("앱 다운로드", "앱 설치하기", "앱에서 받기")까지가 "앱으로 가라"는 말.
# 첫 장의 버튼에서 이 부분을 뺀 나머지에 참여 낱말이 남아 있으면("앱 설치하고 쿠폰 받기") 앱은 수단이고 버튼은 참여 버튼이다 (dom-capture-v12)
_APP_PHRASE = r'(?:' + W.APP_LABELS + r')(?:로드)?(?:\s*(?:받기|하기))?'
CHROME_WORD_ONLY = '사이트 공통 영역 안: 참여 낱말만으로는 참여 버튼으로 올리지 않음'   # 이 근거로 낮춘 것은 후보로 남김


def _app_only(lab):
    """라벨이 앱 설치·앱 이동만 말하는가. 앱 문구를 뺀 나머지에 참여 낱말이 있으면 False."""
    return not re.search(W.CTA_VERBS, re.sub(_APP_PHRASE, ' ', lab, flags=re.I))


FUNNEL_DEMOTED = '뒤 단계에서 페이지를 넘기는 버튼이 아님'   # 이 근거로 낮춘 버튼은 그 장에 참여 버튼이 하나도 없으면 되돌림


def _button_kind(el, dest, index, invite=False, invite_bundle=False):
    """조작 요소가 참여 CTA인지. (kind, 근거). 라벨·속성 사실만 봄, 사이트 전용 선택자 없음.
    invite: 친구 초대 이벤트 페이지(제목·첫 화면 글)면 공유·초대 버튼이 참여.
    invite_bundle: 첫 장이 친구 초대 이벤트인 묶음. 뒤 단계의 공유 버튼을 공유 도구로 낮추지 않음."""
    lab = (el.get('text') or '').strip()
    if re.fullmatch(W.AUTH_LABELS, lab, re.I):
        return 'auth', '라벨 규칙: 로그인·본인 인증 요구'
    app_too = ''
    if re.search(W.APP_LABELS, lab, re.I):
        # 첫 장에서는 app_install 이 참여 버튼으로 계산되지 않는다. 앱 문구 말고도 참여 낱말이 있으면 참여 버튼으로 읽고 근거에 남김.
        # 뒤 단계는 전과 같음 (app_install 도 누르는 대상)
        if index or _app_only(lab):
            return 'app_install', '라벨 규칙: 앱 설치·앱 이동'
        app_too = ' (앱 설치·앱 이동 문구도 있음: 앱 문구를 뺀 나머지에 참여 낱말이 있어 참여 버튼으로 봄. 앱이 필요한지는 사실 확인에서)'
    if invite and index == 0 and re.fullmatch(W.SHARE_LABEL, lab):
        return 'cta', '친구 초대 이벤트 페이지: 공유·초대 버튼을 참여 CTA로'
    short_ui = len(lab) <= 20 and (re.fullmatch(W.UI_LABELS, lab, re.I) or
                                   (not invite_bundle and re.fullmatch(W.SHARE_TOOL_LABELS, lab, re.I)))
    if short_ui and not dest.startswith('funnel_step_'):
        return 'button', '라벨 규칙: 공유·닫기·검색·더보기 같은 화면 조작 버튼'
    if dest.startswith('funnel_step_') or dest == 'in_place':
        return 'cta', None
    ui = el.get('ui') or {}
    if ui.get('tab') or ui.get('expand'):
        return 'button', '탭·펼치기 버튼(role=tab·aria-expanded·summary): 참여 CTA 아님'
    if ui.get('carousel') and not el.get('submit'):
        return 'button', '캐러셀을 넘기는 단추(aria-roledescription="carousel" 묶음 안, 슬라이드 밖): 참여 CTA 아님'
    if index and invite_bundle and re.search(r'공유|초대|복사', lab):
        return 'cta', '친구 초대 이벤트 묶음: 뒤 단계의 공유·초대 버튼은 참여 행동'
    if index:
        # 뒤 단계: 페이지를 앞으로 넘기는 버튼만 참여 버튼 (폼 제출, 진행 낱말). 이전·취소·장바구니 등은 뺌
        skip = re.search(W.FUNNEL_SKIP, lab)
        if skip:
            return 'button', f"{FUNNEL_DEMOTED}: 넘기지 않는 말 '{skip[0]}'"
        if el.get('submit'):
            return 'cta', '뒤 단계: 폼 제출 버튼'
        go = re.search(W.FUNNEL_NEXT, lab) or re.search(W.CTA_VERBS, lab)
        if go:
            return 'cta', f"뒤 단계: 진행 낱말 '{go[0]}'"
        return 'button', f'{FUNNEL_DEMOTED}: 폼 제출·진행 낱말·다음 장 목적지 없음'
    if re.search(W.CTA_VERBS, lab):
        return 'cta', '라벨 규칙: 참여 동사' + app_too
    if (el.get('row_n') or 1) >= 3:
        return 'button', f"같은 모양 버튼 {el['row_n']}개가 늘어선 줄(탭·필터): 참여 CTA 아님"
    if index == 0:
        return 'button', '목적지 모름 + 참여 동사 없음: 참여 CTA로 보지 않음'
    return 'cta', None


def _cta_basis(el, dest):
    """참여 버튼이라는 적극적 근거: 다음 장으로 감, 그 자리 제출, 라벨에 참여 낱말."""
    return dest.startswith('funnel_step_') or dest == 'in_place' or bool(re.search(W.CTA_VERBS, el.get('text') or ''))


def _rep_key(el):
    """여러 장에 반복되는지 비교할 열쇠: (누르는 것인가·종류, 글). 글이 없거나 폼·입력이면 비교하지 않음(None)."""
    text = re.sub(r'\s+', ' ', el.get('text') or '').strip()
    if not text or el['kind'] in ('form', 'input'):
        return None
    return ('op' if el['kind'] in OP_KINDS else el['kind']), text


def _drop_template(elements):
    """뒤 단계(funnel) 2장 이상에 같은 글로 반복되는 요소 = 사이트 공통 틀(머리말 메뉴·꼬리말 등)로 보고 뺌. (요소 목록, 뺀 수)
    첫 장은 건드리지 않음(첫 장 글이 다음 장에 다시 나오는 것은 흔한 본문). 폼 안 요소와 근거 있는 참여 버튼은 남김.
    뒤 단계가 1장뿐이면 반복을 알 수 없어 아무것도 빼지 않음. 한 장이 통째로 비게 되면 그 장은 그대로 둠."""
    pages = {}
    for e in elements:
        if e['phase'] == 'funnel' and e['_rep']:
            pages.setdefault(e['_rep'], set()).add(e['step_no'])
    drop = {id(e) for e in elements if e['phase'] == 'funnel' and not e['_keep'] and len(pages.get(e['_rep'], ())) >= 2}
    for step in {e['step_no'] for e in elements if e['phase'] == 'funnel'}:
        mine = [e for e in elements if e['phase'] == 'funnel' and e['step_no'] == step]
        if all(id(e) in drop for e in mine):
            drop -= {id(e) for e in mine}
    out = [e for e in elements if id(e) not in drop]
    for i, e in enumerate(out):
        e['order_idx'] = i
        del e['_rep'], e['_keep'], e['_tag'], e['_search']
    return out, len(drop)


def _is_candidate(el, dest):
    """참여 버튼 후보인가 (참여 CTA가 0개일 때 앱이 사용자에게 물을 목록). 승격하지 않음.
    누를 수 있고(button·link), 화면 조작용 라벨·탭·필터 줄이 아니며, 다른 장·외부로 가거나 화면에 고정된 것."""
    lab = (el.get('text') or '').strip()
    ui = el.get('ui') or {}
    if el['kind'] not in ('button', 'link') or not lab or re.fullmatch(W.UI_LABELS + '|' + W.SHARE_TOOL_LABELS, lab, re.I):
        return False
    if ui.get('tab') or ui.get('expand') or (el.get('row_n') or 1) >= 3:
        return False
    return dest.startswith('funnel_step_') or dest == 'external' or bool(el.get('sticky'))


def _text_kind(text):
    head = text[:20]
    if re.match(r'\s*(?:' + W.NOTICE_HEAD + ')', head):
        return 'notice'
    if re.match(r'\s*(?:' + W.TERMS_HEAD + ')', head):
        return 'terms'
    return 'text'


def _destination(el, index, path, paths, origins):
    """링크·버튼의 목적지. (destination, 근거 목록)"""
    dest = el.pop('explicit_destination')
    if dest and not re.fullmatch(r'funnel_step_[1-9]\d*|in_place|external|same_page|unknown', dest):
        dest = None
    notes = []
    href, why = _static_target(el)
    if why:
        notes.append(why)
    if not dest and el.get('submit') and not href:
        return 'in_place', notes + ['목적지: action 없는 폼 제출 = 그 자리 제출']
    if not dest and href:
        # 저장 HTML의 원래 주소로 다른 장과 맞춤 (절대 주소 링크 → funnel 장)
        target_url = _norm_url(urljoin(origins[index][0] or '', href))
        hit = [j for j in range(index + 1, len(paths)) if target_url and target_url in origins[j][1]]
        if target_url and target_url in origins[index][1]:
            dest = 'same_page'; notes.append('목적지: 링크 주소가 이 장의 원래 주소(같은 페이지)')
        elif len(hit) == 1:
            dest = f'funnel_step_{hit[0]}'; notes.append(f'목적지: 링크 주소가 {hit[0]+1}번째 장의 저장 원본 주소와 같음')
    if not dest:
        link_path = urlsplit(href or '').path
        filename = Path(link_path).name
        target = (path.parent / link_path).resolve() if link_path else None
        matches = [j for j, p in enumerate(paths) if j > index and target is not None and p.resolve() == target]
        if not matches:
            matches = [j for j, p in enumerate(paths) if j > index and p.name == filename]
        scheme = urlsplit(href or '').scheme
        dest = ('external' if scheme in ('http', 'https', 'mailto', 'tel') else 'unknown' if scheme else
                f'funnel_step_{matches[0]}' if len(matches) == 1 else 'same_page' if href and href.startswith('#')
                else 'external' if href else 'unknown')
    return dest, notes


def _data_category(f, key):
    """입력 칸의 개인정보 종류 (S16). (종류, 근거). 근거가 없으면 (None, None): 지어내지 않음.
    순서: autocomplete 표준 값 → 이름표·placeholder·name 낱말(높은 것부터) → input type → 개인정보가 아닌 낱말 → 고르는 입력."""
    for cat, pat in W.DATA_AUTOCOMPLETE.items():
        if any(re.fullmatch(pat, tok) for tok in (f.get('ac') or '').split()):
            return cat, f"autocomplete={f['ac']}"
    words = f"{f['name']} {f.get('hint') or ''} {key}"
    for cat, pat in (('high', W.DATA_HIGH), ('contact', W.DATA_CONTACT), ('low', W.DATA_LOW), ('basic', W.DATA_BASIC)):
        m = re.search(pat, words, re.I)
        if m:
            return cat, f"낱말 '{m[0]}'"
    if f['type'] in ('tel', 'email', 'search'):
        return {'tel': 'contact', 'email': 'basic', 'search': 'none'}[f['type']], f"type={f['type']}"
    m = re.search(W.DATA_NONE, words)
    if m:
        return 'none', f"낱말 '{m[0]}'"
    if f.get('choice'):
        return 'none', '고르는 입력(select·radio·checkbox)이고 개인정보 낱말 없음'
    return None, None


def _fields(fields, marked=False):
    """입력 칸 사실. (칸 목록, 근거 문장). marked: 이 장에 필수·선택 표시가 하나라도 있는가.
    required: 표시가 있으면 그대로(true·false). 표시가 없는 칸은 같은 장에 표시된 칸이 있으면 false(표시를 쓰는 양식),
    장 전체에 표시가 없으면 null(필수인지 읽을 수 없음)."""
    if not fields:
        return None, []
    out, notes = [], []
    for f in fields:
        key = f.pop('key', '')
        mark = f.pop('mark', None)
        cat, why = _data_category(f, key)
        styled = f.pop('styled', False)
        titled = f.pop('titled', None)
        for k in ('hint', 'ac', 'choice'):
            f.pop(k, None)
        f['required'] = True if mark in ('attr', 'label') else False if mark == 'optional' or marked else None
        f['sensitive'] = f['type'] in ('tel', 'email', 'password') or bool(
            re.search(W.SENSITIVE_FIELD, f"{f['name']} {key}", re.I))
        f['data_category'] = cat
        if why:
            notes.append(f"입력 '{f['name'][:20]}' 개인정보 종류 {cat}: {why}")
        if f.get('control') == 'choice' and f.get('options'):
            notes.append(f"입력 '{f['name'][:20]}': 하나를 고르는 묶음(선택지 {len(f['options'])}개)을 칸 하나로 셈"
                         + ('' if titled else ', 묶음 제목이 없어 선택지 이름을 이어 붙임'))
        if styled:
            notes.append(f"입력 '{f['name'][:20]}': 원래 컨트롤은 숨기고 겉모양만 보이는 꾸민 입력")
        out.append(f)
    return out, notes


def _site(host):
    """주소의 사이트 부분(등록 도메인 근사): 끝 2마디, 끝이 2글자 국가 도메인이고 그 앞이 co·or·go·ne·ac·com 등이면 끝 3마디."""
    bits = (host or '').lower().strip('.').split('.')
    if len(bits) >= 3 and len(bits[-1]) == 2 and bits[-2] in ('co', 'or', 'go', 'ne', 'ac', 're', 'pe', 'com', 'net', 'org'):
        return '.'.join(bits[-3:])
    return '.'.join(bits[-2:])


def _context_switch(el, dest, page_host):
    """참여 버튼을 누르면 일어나는 환경 전환 (S17). (값, 근거). 주소·target 사실로만, 알 수 없으면 (None, None).
    앱 스킴·스토어 주소 → app_open·app_install, 다른 사이트 → other_site, target=_blank·window.open → new_tab, 그 밖의 같은 사이트 → same_tab."""
    href, _ = _static_target(el)
    code = f"{el.get('href') or ''} {el.get('onclick') or ''}"
    u = urlsplit((href or '').strip())
    scheme = u.scheme.lower()
    blank = el.get('target') == '_blank' or 'window.open(' in code
    if scheme and scheme not in W.WEB_SCHEMES:
        if scheme in W.APP_STORE_SCHEMES:
            return 'app_install', f'앱 스토어 스킴 {scheme}:'
        return 'app_open', f'앱 스킴 {scheme}:'
    if scheme in ('http', 'https') and u.hostname:
        if re.fullmatch(W.APP_STORE_HOSTS, u.hostname.lower()):
            return 'app_install', f'앱 스토어 주소 {u.hostname}'
        if not page_host:
            return None, None       # 이 장의 원래 주소를 몰라 같은 사이트인지 알 수 없음
        if _site(u.hostname) != _site(page_host):
            return 'other_site', f'다른 사이트 주소 {u.hostname} (이 장 {page_host})'
        return ('new_tab', '같은 사이트, 새 탭(target=_blank·window.open)') if blank else ('same_tab', '같은 사이트 주소')
    if scheme:
        return None, None           # mailto·tel·javascript 등: 전환 종류를 정하지 않음
    if dest.startswith('funnel_step_') or dest in ('in_place', 'same_page') or href:
        return ('new_tab', '새 탭(target=_blank·window.open)') if blank else ('same_tab', '같은 사이트 안 이동·그 자리 참여')
    return None, None               # 스크립트로 움직이는 버튼: 어디로 가는지 모름


def _won(num, unit):
    return float(num.replace(',', '')) * {'만': 10000, '천': 1000, None: 1, '': 1}[unit]


def _min_spend(text):
    """문장에 적힌 최소 지출(S09) 금액 목록 [(원, 근거 조각)]. "N원 이상 구매·결제·주문·이용", "실적 N원 이상"만.
    혜택 금액·할인 상한('최대 3만원 할인')은 '이상 + 지출 낱말'이 없어 걸리지 않음."""
    out = []
    for m in re.finditer(W.MIN_SPEND, text or ''):
        num, unit = (m[1], m[2]) if m[1] else (m[3], m[4])
        out.append((_won(num, unit), text[max(0, m.start() - 20):m.end() + 20].strip()))
    return out


def _invite(text):
    """문장에 적힌 타인 참여(S23): (초대 인원 또는 None, 공유 필수 문장인가, 타인에게 요구되는 행동 또는 None)."""
    text = text or ''
    m = re.search(W.INVITE_COUNT, text)
    count = int(m[1] or m[2]) if m else None
    action = next((k for k, pat in W.INVITEE_ACTION if re.search(pat, text)), None)
    return count, bool(re.search(W.SHARE_REQUIRED, text)), action


def _paid_after(text):
    """문장에 적힌 지급 시점(S24): (시간 또는 None, 근거). 즉시 = 0, 'N일 이내·후' = N×24(영업일도 달력일로 셈: 최솟값).
    날짜로만 적힌 지급('1월 6일 일괄 지급', '익월 지급')은 참여 시각 기준이 없어 시간으로 바꾸지 않음. 현재 시각은 쓰지 않음."""
    text = text or ''
    m = re.search(W.PAID_AFTER, text)
    if m and re.search(r'발표|종료|마감|선정|심사|배송\s*완료|구매\s*확정', text[max(0, m.start() - 16):m.start()]):
        return None, f"지급 시점 '{m[0][:40]}'의 기준이 참여 완료가 아님(발표·종료·구매 확정 등): 시간으로 바꾸지 않음"
    if m:
        return float(int(m[1]) * W.PAID_UNIT_HOURS[m[2]]), f"지급 시점 '{m[0][:40]}'" + (' (영업일을 달력일로 셈: 최솟값)' if m[2] == '영업일' else '')
    if re.search(W.PAID_DATED, text):
        return None, '지급 날짜가 적혀 있으나 참여 시각 기준이 없어 시간으로 바꾸지 않음'
    m = re.search(W.PAID_NOW, text)
    if m:
        return 0.0, f"지급 시점 '{m[0][:20]}' = 즉시"
    return None, None


_AUTH_ORDER = ('session', 'login', 'simple_cert', 'signup', 'identity')


def _auth_signals(page_els):
    """한 장의 로그인·인증 신호 {종류: 근거 글}. 제목(h1~h3·hero)·누르는 요소의 글·비밀번호 칸이 있는 폼만 봄."""
    found = {}
    fields = [f for e in page_els for f in (e.get('fields') or [])]
    has_pw = any(f.get('type') == 'password' for f in fields)
    for e in page_els:
        head = e.get('_tag') in ('h1', 'h2', 'h3') or e['kind'] == 'hero'
        if not (head or e['kind'] in ('cta', 'auth')):
            continue
        text = (e.get('text') or '').strip()
        if not text or len(text) > 40:
            continue
        for kind, pat in (('identity', W.AUTH_IDENTITY), ('simple_cert', W.AUTH_SIMPLE), ('signup', W.AUTH_SIGNUP), ('login', W.AUTH_LOGIN)):
            if re.search(pat, text, re.I):
                if kind == 'login' and not (has_pw or e['kind'] == 'auth'):
                    continue            # '로그인'이라는 말만으로는 세지 않음: 비밀번호 칸이나 로그인 버튼이 있어야
                found.setdefault(kind, text[:40])
                break
    # 휴대폰 번호 칸 + 인증번호 칸 = 휴대폰 인증번호 확인 절차. 같은 장에 로그인 신호가 있으면 그 로그인의 수단으로 봄
    otp = next((f['name'] for f in fields if re.search(r'인증\s*번호', f['name'])), None)
    phone = next((f['name'] for f in fields if f.get('data_category') == 'contact' and re.search(r'휴대|핸드폰|전화|연락처', f['name'])
                  or f.get('type') == 'tel'), None)
    if otp and phone and not found:
        found['identity'] = f"입력 칸 '{phone[:16]}' + '{otp[:16]}' (휴대폰 인증번호 확인)"
    return found


def _progress(text):
    """짧은 글의 진행 안내 종류 (S22). 없으면 None."""
    t = (text or '').strip()
    if not t or len(t) > 25:
        return None
    m = re.search(W.PROGRESS_STEP, t)
    if m:
        a, b = [int(x) for x in m.groups() if x][:2]
        if m[1] and a <= b or not m[1]:
            return 'step'
    if re.search(W.PROGRESS_PERCENT, t):
        return 'percent'
    if re.search(W.PROGRESS_PARTIAL, t, re.I):
        return 'step_partial'
    if re.search(W.PROGRESS_TEXT, t):
        return 'text'
    return None


def _pick_hero(landing, viewport_h):
    """h1이 없으면 첫 화면에서 가장 큰 짧은 글(24px 이상, 60자 이하)을 hero로."""
    if any(e['kind'] == 'hero' for e in landing):
        return
    cand = [e for e in landing if e['kind'] == 'text' and e['bbox'][1] < viewport_h and (e.get('font_px') or 0) >= 24
            and 2 <= len(e.get('text') or '') <= 60]
    if cand:
        e = max(cand, key=lambda e: (e['font_px'], -e['bbox'][1]))
        e['kind'] = 'hero'
        e['evidence'].append('h1 없음: 첫 화면에서 가장 큰 짧은 글을 첫 화면 제목(hero)으로')


class StylesheetMissingError(ValueError):
    """HTML이 직접 부르는 스타일시트를 못 불러와 분석을 멈춤. missing = 빠진 주소,
    remote_blocked = 그중 외부 주소가 있고 외부 요청이 꺼져 있었음(allow_remote_styles를 켜면 달라질 수 있음)."""

    def __init__(self, message, missing, remote_blocked):
        super().__init__(message)
        self.missing = list(missing)
        self.remote_blocked = bool(remote_blocked)


class StyleLostError(ValueError):
    """스타일시트 파일은 있지만 화면 모양 정보가 저장본에 담기지 않아 분석을 멈춤 (스크립트가 실행 중에 만든 스타일 등).
    StylesheetMissingError(부르는 파일이 없음)와 다른 종류. stats = 걸린 장의 잰 값(STYLE_SCRIPT 주석의 키 + page_index)."""

    def __init__(self, message, stats):
        super().__init__(message)
        self.stats = dict(stats)


def style_verdict(stats):
    """한 장의 잰 값 -> 'stop' | 'warn' | 'ok'. 기준은 STYLE_* (설계 가정)."""
    classed = int(stats.get('classed') or 0)
    if classed < STYLE_MIN_CLASSED:
        return 'ok'
    share = int(stats.get('lost') or 0) / classed
    return 'stop' if share >= STYLE_STOP_LOST else 'warn' if share >= STYLE_WARN_LOST else 'ok'


def _style_empty(stats):
    """빈 것의 수를 적는 글. 없으면 ''."""
    bits = [f"빈 스타일 {stats['empty_style']}개"] if stats['empty_style'] else []
    if stats['empty_sheet']:
        bits.append(f"규칙이 없는 스타일시트 파일 {stats['empty_sheet']}개")
    return ', '.join(bits)


def extract_page(sources, viewport=(1440, 900), allow_remote_styles=False):
    """HTML 1~12장 -> 요소 사실 v1. 기본은 외부로 요청을 보내지 않음(업로드 묶음 안의 파일만 읽음).
    allow_remote_styles=True면 https 공개 주소의 스타일시트와 글꼴만 불러옴(이미지·그 밖의 요청은 계속 막음)."""
    from PIL import Image
    from playwright.sync_api import sync_playwright, Error as BrowserError

    if not sources or len(sources) > 12:
        raise ValueError('HTML은 1-12장까지 입력할 수 있습니다.')
    paths = []
    for src in sources:
        if src.kind not in ('html', 'folder'):
            raise ValueError('현재 자동 추출은 HTML 파일을 지원합니다.')
        p = Path(src.ref)
        if src.kind == 'folder':
            p = p / 'index.html'
        if not p.is_file() or p.stat().st_size > MAX_HTML:
            raise ValueError('HTML 파일이 없거나 허용 크기(5MB)를 넘었습니다.')
        paths.append(p)
    contents = [p.read_bytes() for p in paths]
    from pipo.html_text import decode_html
    htmls = [decode_html(content) for content in contents]
    origins = [_page_urls(h) for h in htmls]   # 장마다 (기준 주소, 원래 주소 집합)
    counts = {'off': 0, 'moving': 0, 'reveal': 0, 'button': 0, 'repeat': 0, 'repeat_items': 0, 'chrome': 0, 'template': 0, 'fixed': 0, 'lazy': 0,
              'hidden_fields': 0, 'search': 0, 'funnel_button': 0, 'funnel_restore': 0, 'named': 0, 'chrome_word': 0}
    burden = {'auth': [], 'modal': [], 'hscroll': [], 'min_spend': [], 'invite': [], 'payout': []}   # 부담 슬롯 사실의 근거 (x_burden으로 남김)
    image_stats = []  # 장별 내용 영역의 이미지 수·alt 있는 수·넓이 비율 (이미지 안의 글은 읽지 않음)
    cond_cands = []   # 조건 문장 후보 (S19·S18은 자동으로 채우지 않음: x_condition_candidates)
    warnings = ['정적 DOM 분석: 업로드 HTML의 스크립트 미실행. 동적 상태·이미지 안의 문구는 자동 해석하지 않음.']
    captures = []; elements = []; all_sources = []; seen_ids = set(); broken = 0; heights = []
    style_stats = []  # 장별 화면 모양 정보의 사실 (STYLE_SCRIPT)
    candidates = []   # 참여 버튼 후보 (모든 장, x_cta_candidates). 참여 버튼을 찾은 페이지에서도 남김
    cand_total = 0
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            context = browser.new_context(viewport={'width': int(viewport[0]), 'height': int(viewport[1])},
                                          java_script_enabled=False, accept_downloads=False, service_workers='block',
                                          device_scale_factor=1)   # 화면 배율 고정: 길이 값·캡처 픽셀이 기기 설정을 따라가지 않게
            allowed={}; blocked=set();failed_styles=set()
            page_css=[]   # 이 장에서 파일로 내려 준 스타일시트 글 (화면 모양 정보 확인용, 장마다 비움)
            remote={'fetched':0,'blocked':0,'hosts':set(),'blocked_hosts':set(),'blocked_types':{}}
            def route_request(route):
                request=route.request; u=urlsplit(request.url)
                if u.hostname=='bibo-upload.invalid':
                    try:
                        bits=unquote(u.path).lstrip('/').split('/',1)
                        index=int(bits[0]);root=paths[index].parent.resolve()
                        local=(root/bits[1]).resolve()
                        if not local.is_file():
                            local=(root/unicodedata.normalize('NFC',bits[1])).resolve()
                        mime=IMAGE_MIME.get(local.suffix.lower()) or mimetypes.guess_type(local.name)[0] or ''
                        allowed_type=(request.resource_type=='stylesheet' and local.suffix.lower()=='.css' or
                                      request.resource_type=='image' and mime.startswith('image/') or
                                      request.resource_type=='font' and local.suffix.lower() in ('.woff','.woff2','.ttf','.otf'))
                        if not local.is_relative_to(root) or not allowed_type or not local.is_file() or local.stat().st_size>10*1024*1024:
                            raise ValueError()
                        body=local.read_bytes()
                        if request.resource_type=='stylesheet':page_css.append(body)
                        route.fulfill(status=200,body=body,content_type=mime or 'application/octet-stream');return
                    except (ValueError,IndexError,OSError):
                        if request.resource_type=='stylesheet':failed_styles.add(request.url)
                        route.abort();return
                ok=False
                # 외부 요청: 기본은 전부 막음. 옵션을 켜면 https 공개 주소의 스타일시트·글꼴만 (이미지·추적 픽셀 등은 계속 막음)
                if allow_remote_styles and u.scheme=='https' and request.resource_type in ('stylesheet','font') and u.hostname:
                    if u.hostname not in allowed:
                        try:
                            allowed[u.hostname]=all(ipaddress.ip_address(x[4][0]).is_global for x in socket.getaddrinfo(u.hostname,443))
                        except OSError:allowed[u.hostname]=False
                    ok=allowed[u.hostname]
                if ok:
                    remote['fetched']+=1;remote['hosts'].add(u.hostname)
                    route.continue_()
                else:
                    blocked.add(u.scheme or 'relative')
                    if u.scheme in ('http','https') and u.hostname:
                        remote['blocked']+=1;remote['blocked_hosts'].add(u.hostname)
                        remote['blocked_types'][request.resource_type]=remote['blocked_types'].get(request.resource_type,0)+1
                    if request.resource_type=='stylesheet':failed_styles.add(request.url)
                    route.abort()
            context.route('**/*', route_request)
            try:
                for index, path in enumerate(paths):
                    content = contents[index]; html = htmls[index]
                    page = context.new_page(); page.set_default_timeout(12000)
                    failed_styles.clear(); page_css.clear()
                    page.on('requestfailed',lambda r:failed_styles.add(r.url) if r.resource_type=='stylesheet' else None)
                    page.on('response',lambda r:failed_styles.add(r.url) if r.status>=400 and r.request.resource_type=='stylesheet' else None)
                    def remote_css(r):
                        # 외부 스타일시트를 허용했을 때 받은 글도 같은 확인에 넣음
                        if r.request.resource_type=='stylesheet' and urlsplit(r.url).hostname!='bibo-upload.invalid' and r.status<400:
                            try:page_css.append(r.body())
                            except Exception:pass   # noqa: BLE001 - 글을 못 받으면 그 시트는 빼고 셈
                    page.on('response',remote_css)
                    try:
                        # 기준 주소를 명시해 동반 CSS/이미지를 동일 업로드 폴더에서 읽음.
                        # 사용자 base 태그는 파일 시스템·외부 주소로 로컬 요청을 우회할 수 없음.
                        local_html=re.sub(r'<base\b[^>]*>','',html,flags=re.I)
                        local_html,moved=_eager_images(local_html,path.parent); counts['lazy']+=moved
                        base=f'<base href="https://bibo-upload.invalid/{index}/">'
                        if re.search(r'<head\b[^>]*>',local_html,re.I):
                            local_html=re.sub(r'(<head\b[^>]*>)',lambda m:m[0]+base,local_html,count=1,flags=re.I)
                        else:local_html=base+local_html
                        page.set_content(local_html,wait_until='load',timeout=15000)
                        # HTML이 직접 부르는 스타일시트(link, HTML 안 <style>의 @import)가 빠지면 중단.
                        # CSS 파일 안의 @import로 불리는 파일(글꼴 CSS 등)이 빠진 것은 경고만 남기고 계속
                        links=page.eval_on_selector_all('link[rel~="stylesheet"]','els=>els.filter(e=>!e.disabled).map(e=>({href:e.getAttribute("href"),url:e.href,ok:!!e.sheet}))')
                        inline=page.evaluate('''()=>[...document.styleSheets].filter(s=>s.ownerNode&&s.ownerNode.tagName==='STYLE').flatMap(s=>{
                          try{return [...s.cssRules].filter(r=>r.type===3).map(r=>new URL(r.href,document.baseURI).href);}catch(e){return [];}})''')
                        direct={l['url'] for l in links}|set(inline)
                        missing=[l['href'] for l in links if not l['ok']]
                        missing+=sorted(u for u in failed_styles if u in direct and u not in {l['url'] for l in links if not l['ok']})
                        imported=sorted({Path(unquote(urlsplit(u).path)).name or u for u in failed_styles if u not in direct})
                        if imported and not missing:
                            warnings.append(f'{index+1}번째 장: CSS 안에서 @import로 부르는 스타일시트 {len(imported)}개가 저장본에 없음 '
                                            f'(분석은 계속, 글꼴·보조 스타일이 원본과 다를 수 있음): '+', '.join(x[:80] for x in imported[:5]))
                        if missing:
                            # 빠진 것 가운데 외부 주소가 있고 외부 요청이 꺼져 있으면 옵션을 알려 줌
                            bad={l['url'] for l in links if not l['ok']}|{u for u in failed_styles if u in direct}
                            outside=sorted(u for u in bad if urlsplit(u).scheme in ('http','https') and urlsplit(u).hostname!='bibo-upload.invalid')
                            hint=''
                            if outside and not allow_remote_styles:
                                hint=(f' 외부 주소의 스타일시트 {len(outside)}개는 기본 설정에서 불러오지 않습니다. 저장본에 CSS 파일을 같이 넣거나, '
                                      '외부 스타일시트·글꼴만 불러오게 하려면 allow_remote_styles 옵션(CLI: --allow-remote-styles)을 켜세요.')
                            raise StylesheetMissingError('CSS 스타일시트를 불러오지 못했습니다. HTML과 함께 저장된 리소스 폴더를 포함하거나 CSS를 HTML에 포함해 주세요. 누락: '
                                                         +', '.join(str(x)[:100] for x in missing[:3])+hint, missing, bool(outside) and not allow_remote_styles)
                        sheet_rules, used, attr, empty_sheet = 0, set(), [], 0
                        for body in page_css:
                            n, u, a = _css_selectors(body.decode('utf-8', 'replace'))
                            sheet_rules += n; used |= u; attr += a; empty_sheet += not n
                        style = page.evaluate(STYLE_SCRIPT, {'used': sorted(used), 'attr': attr[:200]})
                        style = {'page_index': index, 'empty_style': style['empty_style'], 'empty_sheet': empty_sheet,
                                 'rules': style['inline_rules'] + sheet_rules, 'visible': style['visible'], 'classed': style['classed'],
                                 'unmatched': style['unmatched'], 'bare': style['bare'], 'lost': style['lost']}
                        style['verdict'] = style_verdict(style)
                        style_stats.append(style)
                        if style['verdict'] != 'ok':
                            pct = round(100 * style['lost'] / style['classed'])
                            found = ', '.join(x for x in (_style_empty(style), f"class가 붙은 보이는 요소 {style['classed']:,}개 가운데 "
                                                          f"스타일 규칙에 걸리지 않고 기본 모양 그대로인 요소 {pct}%") if x)
                            if style['verdict'] == 'stop':
                                raise StyleLostError('이 저장본에는 화면 모양 정보가 빠져 있어 버튼의 크기와 위치를 잴 수 없습니다. '
                                                     f'{index+1}번째 장에서 확인한 것: {found}. '
                                                     '화면 모양을 스크립트가 만드는 페이지는 "웹페이지, 전부"로 저장하면 그 정보가 담기지 않습니다. '
                                                     'Chrome에서 같은 페이지를 "웹페이지, 단일 파일(.mhtml)"로 다시 저장해서 올려 주세요. '
                                                     '(.mhtml로 올렸는데도 이 안내가 나오면 그 저장본은 지금 분석할 수 없습니다.)', style)
                            warnings.append(f'{index+1}번째 장: 화면 모양 정보가 일부 빠진 저장본으로 보임 ({found}). '
                                            '그 요소들의 크기·위치·색은 원래 페이지와 다를 수 있음. 분석은 계속.')
                        endless, unfinished = _settle(page)
                        if unfinished:
                            warnings.append(f'{index+1}번째 장: 애니메이션·전환 {unfinished}개가 기다리는 한도({SETTLE_MAX_MS / 1000:g}초) 안에 끝나지 않아 '
                                            '진행 중인 상태로 잼. 그 요소의 값은 읽을 때마다 다를 수 있음.')
                        raw = page.evaluate(DOM_SCRIPT, {'pow': 10 ** MEASURE_DECIMALS, 'verb': W.CTA_VERBS, 'chrome': CHROME_ZONES, 'close': W.MODAL_CLOSE,
                                                         'widget_w': WIDGET_MAX_W, 'widget_area': WIDGET_MAX_AREA, 'img_min': IMAGE_MIN_PX, 'press': PRESS})
                        heights.append(raw['height'])
                        im = raw['images']
                        image_stats.append({'page_index': index, 'count': im['count'], 'with_alt': im['with_alt'],
                                            'area_ratio': round(min(1.0, im['area_px'] / max(1, raw['width'] * raw['height'])), 3),
                                            'background_count': im['background_count']})
                        # 측정은 여기까지. 아래는 캡처용 화면 손질(스크롤 등장 요소를 보이게)이고 사실 값은 raw 그대로 씀
                        prep = page.evaluate(CAPTURE_PREP, {'pow': 10 ** MEASURE_DECIMALS, 'reveal': [i for i, e in enumerate(raw['elements']) if e['reveal']]})
                        # 캡처는 애니메이션을 멈춘 상태로 찍음(끝이 있는 것은 끝난 모습, 끝없이 도는 것은 처음 모습, 깜박이는 커서 숨김):
                        # 같은 파일의 캡처가 찍는 순간에 따라 달라지지 않게. 측정이 끝난 뒤라 사실 값과 무관
                        still = {'animations': 'disabled', 'caret': 'hide'}
                        # 긴 페이지: 측정은 끝까지, 캡처만 한도까지 자름
                        cw, ch = min(raw['width'], CAPTURE_MAX_WIDTH), min(raw['height'], MAX_HEIGHT)
                        if (cw, ch) != (raw['width'], raw['height']):
                            png = page.screenshot(full_page=True, clip={'x': 0, 'y': 0, 'width': cw, 'height': ch}, timeout=30000, **still)
                            warnings.append(f'{index+1}번째 장 높이 {raw["height"]:,}px·폭 {raw["width"]:,}px: '
                                            f'캡처는 {cw:,}×{ch:,}px까지. 요소 측정은 페이지 끝까지.')
                        else:
                            png = page.screenshot(full_page=True, timeout=30000, **still)
                        image = Image.open(io.BytesIO(png)).convert('RGB')
                        captures.append({'page_index': index, 'image': _data(png), 'width': image.width, 'height': image.height,
                                         'title': raw['title'] or path.name})
                        view = None
                        if prep['fixed_n']:
                            # 전체 캡처에서 숨긴 화면 고정 요소: 되살려 첫 화면(뷰포트)만 찍고 요소별 캡처는 여기서 오림
                            captures[-1]['fixed_hidden'] = prep['fixed_n']; counts['fixed'] += prep['fixed_n']
                            if any(prep['fixed']):
                                page.evaluate(CAPTURE_RESTORE)
                                view = Image.open(io.BytesIO(page.screenshot(timeout=30000, **still))).convert('RGB')
                        broken += raw['broken_images']
                        all_sources.append({'index': index, 'kind': 'html', 'ref': path.name,
                                            'sha256': hashlib.sha256(content).hexdigest()})
                        counts['chrome'] += raw['chrome_skipped']
                        page_els = []
                        first_screen = ' '.join([raw['title'] or ''] + [e.get('text') or '' for e in raw['elements']
                                                                         if e['bbox'][1] < viewport[1]])
                        invite = bool(re.search(W.INVITE_PAGE, first_screen))
                        if index == 0:
                            invite_bundle = invite
                        page_host = urlsplit(origins[index][0] or '').hostname
                        # 이 장에 필수·선택 표시가 하나라도 있으면 표시 없는 칸은 '필수 아님', 하나도 없으면 '모름'
                        marked = any(f.get('mark') for e in raw['elements'] for f in (e.get('fields') or []))
                        counts['hidden_fields'] += raw['hidden_fields']
                        for ri, el in enumerate(raw['elements']):
                            explicit = el.pop('dom_id'); dom_path = el.pop('dom_path')
                            # 같은 요소는 다시 추출해도 같은 id: DOM id, 없으면 DOM 경로만(글 내용 제외)
                            fingerprint = hashlib.sha256(dom_path.encode()).hexdigest()[:14]
                            eid = explicit if explicit else 'dom_' + fingerprint
                            if index:
                                eid = f'p{index}_' + eid
                            base, k = eid, 2
                            while eid in seen_ids:
                                eid = f'{base}_{k}'; k += 1
                            seen_ids.add(eid)
                            dest, notes = _destination(el, index, path, paths, origins)
                            el.update(element_id=eid, order_idx=len(elements) + len(page_els),
                                      phase='landing' if index == 0 else 'funnel', step_no=index or None, destination=dest,
                                      y_top_pct=min(1.0, max(0.0, el['bbox'][1] / raw['height'])) if not index else None,
                                      evidence=[f'DOM {dom_path}'] + notes)
                            el['evidence'] += el.pop('color_note', None) or []     # 글자색·배경색을 어디서 어떻게 쟀는지 (B36)
                            # 이름을 요소 안의 글이 아닌 데서 읽었으면 출처를 남김 (v12). 요소 안의 글이면 필드 없음
                            name_src = el.pop('name_src', None); grew = el.pop('box_grew', None)
                            if name_src in ('img_alt', 'title'):
                                el['x_name_source'] = name_src
                                el['evidence'].append('글자: 요소 안에 글이 없어 ' + ('안에 든 이미지의 alt' if name_src == 'img_alt' else 'title 속성')
                                                      + '에서 읽음. 글자 크기·색 대비는 잴 수 없음(글자가 이미지 안에 있거나 그려지지 않음)')
                            if grew:
                                el['evidence'].append(f'누르는 넓이: inline 요소라 자기 상자({grew[0]:g}×{grew[1]:g})가 안의 내용보다 작아 '
                                                      '안에 그려진 자식 상자를 합쳐 잼')
                            off = el.pop('off', None); moving = el.pop('moving', None)
                            if moving:
                                el['x_moving'] = moving; counts['moving'] += 1
                                el['evidence'].append(f"재는 순간에도 움직이는 애니메이션({', '.join(moving)[:60]})이 걸려 있어 위치·크기·색 값이 읽을 때마다 다를 수 있음")
                            repeat_n = el.pop('repeat_n')
                            repeat_click = el.pop('repeat_click', 0); repeat_labels = el.pop('repeat_labels', None) or []
                            if repeat_n:
                                counts['repeat'] += 1; counts['repeat_items'] += repeat_n
                                el['evidence'].append(f'같은 모양 형제 반복 {repeat_n}개 묶음: 앞 3개 글만 기록')
                                # 묶음이라는 사실 (v11): 반복 수, 안에 든 누를 수 있는 것의 수, 그 앞 3개의 글
                                el['x_repeat'] = {'items': repeat_n, 'clickable': repeat_click, 'labels': repeat_labels}
                                if repeat_click:
                                    el['evidence'].append(f'묶음 안에 누를 수 있는 것(링크·버튼) {repeat_click}개: 참여 버튼 후보로 남김(참여 버튼으로 올리지 않음)')
                            # 다음 장·그 자리 참여로 이어지지 않는 일반 링크(메뉴·하단·공지 등)는 CTA가 아닌 link.
                            if el.pop('plain_link') and el['kind'] == 'cta' and not (
                                    dest.startswith('funnel_step_') or dest == 'in_place' or (dest == 'unknown' and index == 0)):
                                el['kind'] = 'link'
                                el['evidence'].append(f'일반 링크(목적지 {dest}): 참여 CTA로 보지 않음')
                            if el['kind'] in ('cta', 'button'):
                                kind, why = _button_kind(el, dest, index, invite, invite_bundle)
                                if el['kind'] == 'button' and kind == 'cta' and (why is None or index):
                                    kind = 'button'
                                if kind != el['kind'] or why:
                                    el['kind'] = kind
                                    if why:
                                        el['evidence'].append(why)
                            if el['kind'] in ('text',):
                                el['kind'] = _text_kind(el.get('text') or '')
                            if el['kind'] in ('button', 'link', 'info', 'image', 'text', 'notice', 'terms', 'hero', 'benefit'):
                                el['interactive'] = False; el['interaction'] = 'none'
                            elif el['kind'] in ('cta', 'auth', 'app_install'):
                                el['interactive'] = True; el['interaction'] = 'tap'
                            if el['kind'] in ('cta', 'button', 'link', 'auth', 'app_install') and not el.get('label'):
                                el['label'] = el.get('text')
                            if off and el['kind'] in OP_KINDS:
                                # 꺼져 있다는 사실만 남김. 크기·글자 크기는 꺼진 상태에서도 같다고 보고 그대로 잼
                                el['disabled'] = True
                                el['evidence'].append(f'꺼진 상태로 저장된 버튼({off}): 크기·글자 크기만 재고 색 대비는 재지 않음')
                            zone = el.pop('chrome')
                            zone_word = False
                            if zone:
                                # 머리말·메뉴·꼬리말 안: 참여 버튼 조건(참여 낱말·다음 장 목적지·그 자리 제출)을 만족할 때만 남김
                                if not (el['kind'] == 'cta' and _cta_basis(el, dest)):
                                    seen_ids.discard(eid); counts['chrome'] += 1
                                    continue
                                if dest.startswith('funnel_step_') or dest == 'in_place':
                                    el['evidence'].append(f'사이트 공통 영역({zone}) 안이지만 참여 버튼 조건을 만족해 남김')
                                else:
                                    # 낱말만 걸린 경우 (v12): 메뉴 이름에도 주문·가입 같은 낱말이 흔하므로 참여 버튼으로 올리지 않는다.
                                    # 요소는 남기고 후보로 둔다 (사람이 사실 확인 화면에서 켤 수 있음)
                                    zone_word = True; counts['chrome_word'] += 1
                                    el.update(kind='link' if el.get('tag') == 'a' else 'button', interactive=False, interaction='none')
                                    el['evidence'].append(f'{CHROME_WORD_ONLY} ({zone}). 다음 장으로 가거나 그 자리에서 제출하는 근거가 없어 후보로 남김')
                            if el['kind'] == 'button' and not zone_word:
                                counts['button'] += 1
                            if el.get('disabled') and el['kind'] in ('cta', 'auth', 'app_install'):
                                counts['off'] += 1
                            if el.pop('in_dialog'):
                                el['evidence'].append('팝업(dialog) 안 요소')
                            # 검색 폼(role=search, type=search, 검색 낱말의 칸 하나뿐)은 참여 입력이 아님: 요소에서 뺌
                            raw_fields = el.get('fields') or []
                            if el['kind'] in ('form', 'input') and raw_fields and (el.get('search') or (
                                    len(raw_fields) == 1 and re.search(W.SEARCH_FIELD, f"{raw_fields[0]['name']} {raw_fields[0].get('hint') or ''} {raw_fields[0].get('key') or ''}", re.I))):
                                seen_ids.discard(eid); counts['search'] += 1
                                continue
                            el['fields'], notes = _fields(el.get('fields'), marked)
                            el['evidence'] += notes
                            if el['fields'] and not marked:
                                el['evidence'].append('이 장에 필수·선택 표시가 없어 입력 칸의 필수 여부는 모름(required = null)')
                            el['_tag'] = el.pop('tag', ''); el['_search'] = bool(el.pop('search', False))
                            target = el.pop('target', '')
                            if el['kind'] in ('cta', 'auth', 'app_install'):
                                ctx, why = _context_switch({**el, 'target': target}, dest, page_host)
                                el['context_switch'] = ctx
                                if why:
                                    el['evidence'].append(f'환경 전환 {ctx}: {why}')
                            if index and el['kind'] not in OP_KINDS + ('form', 'input'):
                                prog = _progress(el.get('text'))
                                if prog:
                                    el['progress'] = prog
                                    el['evidence'].append(f'진행 안내({prog}): 글에 단계·진행 표시')
                            # 여러 장 반복 판정용 임시 값 (_drop_template이 쓰고 지움). 폼 안 요소·근거 있는 참여 버튼은 지키는 대상
                            el['_rep'] = _rep_key(el)
                            el['_keep'] = bool(el.pop('in_form')) or (el['kind'] == 'cta' and _cta_basis(el, dest))
                            # 참여 버튼 후보 (v11: 모든 장, 참여 버튼을 찾은 페이지에서도 남김). 승격하지 않고 사람이 고름
                            #  - 누를 수 있는데 참여 버튼으로 읽지 않은 것(_is_candidate)
                            #  - 뒤 단계에서 넘기는 버튼이 아니라서 낮춘 버튼 (그 장에 참여 버튼이 없어 되돌린 것은 아래에서 빠짐)
                            #  - 누를 수 있는 것이 든 반복 묶음
                            el['_cand'] = (_is_candidate(el, dest) or bool(repeat_n and repeat_click) or zone_word
                                           or (el['kind'] == 'button' and any(x.startswith(FUNNEL_DEMOTED) for x in el['evidence'])))
                            el['_dest'] = dest
                            for key in ('ui', 'row_n', 'submit', 'form_action', 'onclick', 'data_url', 'href'):
                                el.pop(key, None)
                            if el.pop('reveal'):
                                counts['reveal'] += 1
                                el['evidence'].append('초기 투명(opacity 0)이지만 투명도 전환이 있어 스크롤 등장 요소로 보고 포함')
                            # 정확히 인쇄된 금액·비율만 사실로 기록 (취소선 가격은 뺀 글로)
                            btext = el.pop('bt') or ''
                            el['benefit'] = _benefit(btext) if el['kind'] in ('benefit', 'text', 'hero', 'notice') else None
                            text = el.get('text') or ''
                            # 문장에 명시된 부담 사실 (글 요소만). 근거 문장은 x_burden에 남김
                            if el['kind'] in ('text', 'notice', 'terms', 'guide', 'hero', 'benefit'):
                                for won, piece in _min_spend(text):
                                    burden['min_spend'].append({'element_id': eid, 'krw': won, 'text': piece[:120]})
                                n_inv, share, action = _invite(text)
                                if n_inv is not None or share:
                                    burden['invite'].append({'element_id': eid, 'invite_count': n_inv, 'share_required': share,
                                                             'invitee_action': action, 'text': text[:120]})
                                hours, why = _paid_after(text)
                                if why:
                                    burden['payout'].append({'element_id': eid, 'paid_after_hours': hours, 'text': text[:120], 'note': why})
                                    if el['benefit'] is not None and hours is not None:
                                        el['benefit']['paid_after_hours'] = hours   # 혜택 글 자체에 지급 시점이 적힌 경우만
                                        el['evidence'].append(why)
                                if len(text) <= 200 and re.search(W.CONDITION_HINT, text) and len(cond_cands) < MAX_CANDIDATES * 2:
                                    cond_cands.append({'element_id': eid, 'page_index': index, 'text': text[:200]})
                            el['urgency'] = _urgency(text) if el['kind'] != 'info' else 'none'
                            if el['urgency'] != 'none':
                                el['urgency_detail'] = _urgency_detail(text)
                            # 요소별 캡처는 캡처 상태의 상자로 오림 (x_capture.bbox = 전체 캡처 위의 자리, bbox = 측정한 사실)
                            # 화면 고정 요소는 전체 캡처에 없으므로 첫 화면 캡처에서 오리고 fixed 표시를 남김
                            is_fixed = view is not None and prep['fixed'][ri]
                            shot, cap_box = (view, el['bbox']) if is_fixed else (image, prep['boxes'][ri])
                            x, y, w, h = cap_box
                            box = (max(0, int(x)), max(0, int(y)), min(shot.width, int(x + w + .99)), min(shot.height, int(y + h + .99)))
                            if box[2] > box[0] and box[3] > box[1]:
                                crop = shot.crop(box); crop.thumbnail((900, 700)); buf = io.BytesIO(); crop.save(buf, format='PNG')
                                el['x_capture'] = {'image': _data(buf.getvalue()), 'page_index': index, 'bbox': cap_box}
                                if is_fixed:
                                    el['x_capture']['fixed'] = True
                            page_els.append(el)
                        # 뒤 단계: 넘기는 버튼이 아니라서 낮춘 버튼. 그 장에 참여 버튼이 하나도 안 남으면 예전처럼 참여 버튼으로 되돌림
                        demoted = [e for e in page_els if e['kind'] == 'button' and any(x.startswith(FUNNEL_DEMOTED) for x in e['evidence'])]
                        if index and demoted and not any(e['kind'] in ('cta', 'auth', 'app_install') for e in page_els):
                            for e in demoted:
                                e.update(kind='cta', interactive=True, interaction='tap')
                                e['evidence'].append('이 장에 페이지를 넘기는 버튼을 찾지 못해 참여 버튼으로 되돌림')
                                e['_keep'] = _cta_basis(e, e['destination'])
                            counts['button'] -= len(demoted); counts['funnel_restore'] += len(demoted)
                            warnings.append(f'{index+1}번째 장: 페이지를 넘기는 버튼(폼 제출·진행 낱말·다음 장 목적지)을 찾지 못해 '
                                            f'버튼 {len(demoted)}개를 모두 참여 버튼으로 둠.')
                        else:
                            counts['funnel_button'] += len(demoted)
                        page_cands = []
                        for e in page_els:
                            cand, dest = e.pop('_cand', False), e.pop('_dest', None)
                            if cand and e['kind'] in ('button', 'link', 'info'):
                                c = {'element_id': e['element_id'], 'label': (e.get('label') or '')[:80], 'kind': e['kind'],
                                     'page_index': index, 'bbox': e['bbox'], 'sticky': bool(e.get('sticky')), 'destination': dest}
                                if e.get('x_repeat'):
                                    c['group'] = dict(e['x_repeat'])
                                page_cands.append(c)
                        # 한 장 안의 순서: 고정 요소 먼저, 그다음 위에서부터
                        page_cands.sort(key=lambda c: (not c['sticky'], c['bbox'][1], c['bbox'][0], c['element_id']))
                        cand_total += len(page_cands)
                        candidates += page_cands[:MAX_CANDIDATES]
                        # 진행 표시(role=progressbar·aria-current=step): 뒤 단계에서 가장 가까운 글 요소에 적음
                        for pr in (raw['progress'] if index else []):
                            near = [e for e in page_els if e['kind'] not in OP_KINDS + ('form', 'input')]
                            if not near:
                                continue
                            e = min(near, key=lambda e: (abs(e['bbox'][1] - pr['y']), e['order_idx']))
                            both = (pr['now'] or '').replace('.', '', 1).isdigit() and (pr['max'] or '').replace('.', '', 1).isdigit()
                            kind = ('percent' if pr['sign'] == 'progressbar' else 'step') if both else 'step_partial'
                            rank = ('none', 'text', 'step_partial', 'step', 'percent')
                            if rank.index(kind) > rank.index(e.get('progress') or 'none'):
                                e['progress'] = kind
                            e['evidence'].append(f"진행 표시 {pr['sign']} (지금 {pr['now']}, 전체 {pr['max']}) → {kind}")
                        # 로그인·인증 신호: 첫 장은 누르는 요소만, 뒤 단계는 제목도
                        for kind, text in _auth_signals([e for e in page_els if index or e['kind'] in ('cta', 'auth')]).items():
                            burden['auth'].append({'type': kind, 'page_index': index, 'text': text})
                        # 처음부터 떠 있는 팝업 → kind=modal 요소 (장의 맨 앞). 스크립트가 있는데 팝업이 없으면 '확인 못 함'
                        for mi, m in enumerate(raw['modals']):
                            eid = (f'p{index}_' if index else '') + (m['dom_id'] or 'modal_' + hashlib.sha256(m['dom_path'].encode()).hexdigest()[:14])
                            base, k = eid, 2
                            while eid in seen_ids:
                                eid = f'{base}_{k}'; k += 1
                            seen_ids.add(eid)
                            page_els.insert(mi, {
                                'element_id': eid, 'order_idx': 0, 'phase': 'landing' if index == 0 else 'funnel', 'step_no': index or None,
                                'kind': 'modal', 'text': m['text'] or None, 'text_chars': len(m['text']), 'bbox': m['bbox'], 'sticky': True,
                                'interactive': False, 'interaction': 'modal_close' if m['close_bbox'] else 'none',
                                'close_bbox': m['close_bbox'], 'source': 'dom', 'urgency': 'none', 'benefit': None, 'fields': None,
                                'modal': {'blocking': bool(m['blocking']), 'dismissible': True if m['close_bbox'] else None, 'reappears': None},
                                'evidence': [f"DOM {m['dom_path']}", f"처음부터 떠 있는 팝업: {m['sign']}",
                                             f"닫는 버튼 '{m['close_label']}'" if m['close_bbox'] else '닫는 버튼을 찾지 못함(닫을 수 있는지 모름)'],
                                '_rep': None, '_keep': True, '_tag': '', '_search': False})
                        burden['modal'].append({'page_index': index, 'modals': len(raw['modals']), 'scripts': raw['scripts'],
                                                'checked': bool(raw['modals']) or raw['scripts'] == 0})
                        # 가로 넘침: 문서가 뷰포트보다 넓고(가로 스크롤 가능) 참여 버튼·핵심 글이 오른쪽 밖에 있을 때 그 거리. 캐러셀(자기 안에서 넘침)은 문서 폭을 늘리지 않음
                        hs = raw['hscroll']; over = hs['scroll_w'] - hs['client_w']
                        need = 0.0
                        if over > 1 and not any(o in ('hidden', 'clip') for o in hs['overflow']):
                            key = [e for e in page_els if e['kind'] in ('cta', 'auth', 'app_install', 'hero', 'benefit', 'form')]
                            need = max([0.0] + [min(over, e['bbox'][0] + e['bbox'][2] - hs['client_w']) for e in key])
                        burden['hscroll'].append({'page_index': index, 'overflow_px': max(0, over), 'required_px': round(need, 2)})
                        if len(page_els) > MAX_ELEMENTS:
                            raise ValueError(f'한 장에서 분석 가능한 요소 수({MAX_ELEMENTS}개)를 넘었습니다.')
                        if index == 0:
                            _pick_hero(page_els, viewport[1])
                        elements.extend(page_els)
                    finally:
                        page.close()
            finally:
                context.close(); browser.close()
            if blocked:
                warnings.append('보호된 로컬 리소스·스크립트 요청 차단: 미포함 리소스가 있으면 캡처에 반영되지 않음.')
            if remote['blocked']:
                kinds=', '.join(f'{k} {v}' for k,v in sorted(remote['blocked_types'].items()))
                warnings.append(f"외부 요청 {remote['blocked']}개를 보내지 않음 ({kinds}; 호스트 {len(remote['blocked_hosts'])}곳). "
                                +('외부 스타일시트·글꼴만 허용한 상태.' if allow_remote_styles else '외부 스타일시트·글꼴이 필요하면 allow_remote_styles 옵션.'))
            if allow_remote_styles:
                warnings.append(f"외부 스타일시트·글꼴 허용(allow_remote_styles): {remote['fetched']}개 요청, 호스트 "
                                +(', '.join(sorted(remote['hosts'])) or '없음')+'. 결과가 그 서버의 응답에 따라 달라질 수 있음.')
    except BrowserError as exc:
        raise RuntimeError('HTML 렌더링에 실패했습니다. Playwright Chromium 설치와 HTML 리소스를 확인해 주세요.') from exc
    if not elements:
        raise ValueError('분석할 수 있는 보이는 요소를 찾지 못했습니다.')
    elements, counts['template'] = _drop_template(elements)
    if counts['off']:
        warnings.append(f"꺼진 상태로 저장된 참여 버튼 {counts['off']}개: 색 대비를 재지 못함(누를 수 있는 상태의 색이 아님). 크기·글자 크기는 잼.")
    if counts['moving']:
        warnings.append(f"끝없이 도는(또는 한도 안에 끝나지 않은) 애니메이션이 걸린 요소 {counts['moving']}개: 값이 읽을 때마다 다를 수 있음(x_moving).")
    if counts['reveal']:
        warnings.append(f"스크롤 등장 요소 {counts['reveal']}개: 초기 투명 상태를 스크롤 뒤 보이는 것으로 보고 포함. 실제 노출 시점은 미측정.")
    if counts['repeat']:
        warnings.append(f"반복 묶음 {counts['repeat']}개(카드·목록 {counts['repeat_items']}개)를 묶음 하나씩으로 기록.")
    if counts['chrome'] or counts['template']:
        warnings.append(f"사이트 공통 요소 {counts['chrome'] + counts['template']}개는 참여 절차 요소로 보지 않고 뺌 "
                        f"(머리말·메뉴·꼬리말·보조 영역·화면 고정 위젯 {counts['chrome']}개, 뒤 단계 여러 장에 같은 글로 반복 {counts['template']}개). "
                        '그 안의 참여 버튼은 남김.')
    if counts['fixed']:
        warnings.append(f"화면 고정 요소 {counts['fixed']}개는 전체 페이지 캡처에서 숨김(본문을 덮지 않게). "
                        '요소별 캡처(x_capture.fixed)는 첫 화면에서 찍은 것.')
    if counts['chrome_word']:
        warnings.append(f"사이트 공통 영역(머리말·메뉴·꼬리말) 안의 버튼 {counts['chrome_word']}개는 참여 낱말이 있지만 참여 버튼으로 올리지 않고 후보로 남김 "
                        '(다음 장으로 가거나 그 자리에서 제출하는 근거가 없음).')
    counts['named'] = sum(1 for e in elements if e.get('x_name_source'))   # 공통 요소로 빠진 것은 세지 않음
    if counts['named']:
        warnings.append(f"글이 없는 버튼·링크 {counts['named']}개는 안에 든 이미지의 alt(없으면 title)를 글자로 읽음. 글자 크기·색 대비는 재지 못함.")
    if counts['funnel_button']:
        warnings.append(f"뒤 단계의 버튼 {counts['funnel_button']}개는 페이지를 넘기는 버튼이 아니라서(이전·취소·장바구니·보조 기능 등) 참여 버튼에서 뺌.")
    if counts['search']:
        warnings.append(f"검색 폼·검색 입력 {counts['search']}개는 참여 입력으로 세지 않고 뺌.")
    if counts['button']:
        warnings.append(f"탭·필터·공유 같은 화면 조작 버튼 {counts['button']}개는 참여 CTA로 보지 않음.")
    extra = {}
    # 후보는 승격하지 않고 목록만 남김 (장 순서, 장 안에서는 고정 요소 먼저·위에서부터). 여러 장 반복으로 빠진 요소는 후보에서도 뺌
    kept_ids = {e['element_id'] for e in elements}
    extra['x_cta_candidates'] = [c for c in candidates if c['element_id'] in kept_ids]
    if cand_total > len(candidates):
        warnings.append(f'참여 버튼 후보가 한 장에 {MAX_CANDIDATES}개를 넘어 {cand_total - len(candidates)}개는 후보 목록에 넣지 않음.')
    if not any(e['kind'] in ('cta', 'auth', 'app_install') and e['phase'] == 'landing' for e in elements):
        first = [c for c in extra['x_cta_candidates'] if c['page_index'] == 0]
        warnings.append(f'참여 버튼을 찾지 못함: 첫 장에 참여 CTA로 볼 근거(참여 낱말·다음 장 목적지)가 있는 버튼이 없음. '
                        f'첫 장의 후보 {len(first)}개를 x_cta_candidates에 남김(참여 CTA로 올리지 않음).')
    if counts['lazy']:
        warnings.append(f"늦게 불러오는 이미지 {counts['lazy']}개: 저장본 안의 파일(data-src 등)을 바로 불러오게 바꿔 분석.")
    if broken:
        warnings.append(f'이미지 {broken}개를 불러오지 못했습니다. 캡처와 원본 표시 차이 확인 필요.')
    # ---- 부담 슬롯의 페이지 사실 (슬롯_필드_대조.md). 못 잰 것은 null: 엔진이 1단계로 읽지 않음 (D18)
    # S15: 신호가 있을 때만. 신호가 없다고 '인증 불필요'로 확정하지 않음 (버튼을 누른 뒤의 요구는 정적 분석으로 알 수 없음)
    types = sorted({a['type'] for a in burden['auth']}, key=_AUTH_ORDER.index)
    # 절차 수: 종류가 하나면 1. 로그인과 본인확인·간편인증처럼 종류가 다르면 그 수. 회원가입이 섞이면 본인확인이
    # 가입 절차의 일부인지 따로인지 화면만으로 알 수 없어 null (등급은 가장 무거운 종류로만 매겨짐)
    n_auth = len(types) if len(types) == 1 or 'signup' not in types else None
    extra['auth'] = {'type': types[-1], 'count': n_auth} if types else None
    # S20: 모든 장에서 팝업을 확인했을 때만 true. 스크립트가 있는 장에 팝업이 안 보이면 스크립트로 뜨는 팝업을 알 수 없어 null
    extra['modal_checked'] = True if all(m['checked'] for m in burden['modal']) else None
    if extra['modal_checked'] is None:
        warnings.append('팝업 확인 못 함: 스크립트가 있는 페이지라 스크립트로 뜨는 팝업은 알 수 없음 (S20 미확인).')
    extra['required_hscroll_px'] = max(h['required_px'] for h in burden['hscroll'])
    # S09: "N원 이상 구매" 문장이 있으면 그중 가장 작은 금액(목표에 꼭 필요한 최소). 문장이 없으면 null
    # (지출 조건이 없다는 뜻이 아님: 이미지 안의 글·다른 화면에 있을 수 있어 0으로 확정하지 않음)
    live = {e['element_id'] for e in elements}
    for k in ('min_spend', 'invite', 'payout'):
        burden[k] = [x for x in burden[k] if x['element_id'] in live]
    extra['min_spend_krw'] = min(x['krw'] for x in burden['min_spend']) if burden['min_spend'] else None
    # S23: 초대 인원 문장이 있으면 가장 작은 인원(목표에 꼭 필요한 최소), 공유 조건 문장만 있으면 share_required. 없으면 null
    counts_inv = [x['invite_count'] for x in burden['invite'] if x['invite_count'] is not None]
    if burden['invite'] and invite_bundle:      # 첫 장이 친구 초대 이벤트일 때만 (다른 페이지의 초대·공유 언급은 근거로만 남김)
        acts = [x['invitee_action'] for x in burden['invite'] if x['invitee_action']]
        extra['invite'] = {'share_required': True, 'invite_count': min(counts_inv) if counts_inv else None,
                           'invitee_action': acts[0] if acts else None}
    else:
        extra['invite'] = None
    if cond_cands:
        cond_cands = [c for c in cond_cands if c['element_id'] in live]
        extra['x_condition_candidates'] = cond_cands
    if counts['hidden_fields']:
        warnings.append(f"화면에 보이지 않는 입력 칸 {counts['hidden_fields']}개는 입력 항목으로 세지 않음.")
    extra['x_burden'] = burden
    extra['x_style'] = {'stop_lost': STYLE_STOP_LOST, 'warn_lost': STYLE_WARN_LOST, 'min_classed': STYLE_MIN_CLASSED, 'pages': style_stats}
    extra['image_stats'] = {'min_px': IMAGE_MIN_PX, 'pages': image_stats}
    extra['x_remote'] = {'allow_remote_styles': bool(allow_remote_styles), 'fetched': remote['fetched'], 'hosts': sorted(remote['hosts']),
                         'blocked': remote['blocked'], 'blocked_hosts': sorted(remote['blocked_hosts']),
                         'blocked_types': dict(sorted(remote['blocked_types'].items()))}
    identity = hashlib.sha256(b''.join(p.read_bytes() for p in paths)).hexdigest()[:16]
    facts = {'schema_version': 'v1', 'page_id': 'html_' + identity, 'harness_version': HARNESS_VERSION,
             'viewport': {'w': viewport[0], 'h': viewport[1], 'device': 'mobile' if viewport[0] < 768 else 'desktop'},
             'page_height_px': heights[0], 'sources': all_sources, 'elements': elements, 'warnings': warnings,
             'x_capture': {'version': 1, 'pages': captures, 'mode': 'static-dom', 'resources_verified': True}, 'x_title': captures[0]['title'], **extra}
    return validate_facts(facts, 'HTML DOM extraction')
