"""HTML·주제·타깃으로 시작하는 단일 분석.

흐름: 입력 -> 페이지 읽기(하네스, 한 번) -> 사실 확인(confirm_facts) -> 모의 행동 계산 -> 리포트.
페이지 읽기의 결과(요소 사실, 캡처 포함)는 업로드 폴더의 _bibo/facts.json에 두고, 계산 단계는 그 파일을
PageSource.facts_override로 그대로 읽는다 (하네스를 다시 돌리지 않음).
"""
import hashlib
import json
import logging
import os
import re
import io
import zipfile
import unicodedata
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor
import time
from pathlib import Path

import streamlit as st
from pipo.contracts import PageSource, RunRequest
from pipo.env import getenv
from pipo.pipeline import run_simulation
from pipo import harness_adapter
from pipo.harness_adapter import FactsValidationError
from pipo.params import ParamsTBDError
from pipo.paths import filesystem_path
from pipo.app import run_options as RO

TOPICS={'game':'게임','beauty':'뷰티','shopping':'쇼핑','food':'음식','travel':'여행','health':'건강',
        'tech':'기술','video':'영상','music':'음악','sports':'스포츠','reading':'독서','home':'생활','culture':'문화','outdoor':'야외 활동'}
NO_TOPIC='none'   # 해당 주제 없음: 봇 집단에 이 주제의 관심도가 없어 파이프라인이 기본값으로 계산하고 경고를 남김
TOPICS[NO_TOPIC]='해당 주제 없음'


@dataclass(frozen=True)
class StoredUpload:
    name: str
    data: bytes

    def getvalue(self):return self.data


@st.cache_resource
def _executor():
    return ThreadPoolExecutor(max_workers=2,thread_name_prefix='pipo-analysis')


VIEWPORT=RunRequest.__dataclass_fields__['viewport'].default
STATE_DIR='_bibo'   # 업로드 폴더 안: 읽은 요소 사실, 사람이 답한 사실, 진행 중인 확인 상태
DIGEST=re.compile(r'[0-9a-f]{64}')


def upload_digest(sources,db):
    """업로드 폴더 이름(내용 sha256). save_html이 uploads/<digest>/ 아래에 저장한 경로에서 얻음."""
    root=filesystem_path(Path(db).parent/'uploads').resolve()
    return filesystem_path(sources[0].ref).resolve().relative_to(root).parts[0]


def state_folder(db,digest):
    if not DIGEST.fullmatch(str(digest)):raise ValueError('확인 상태의 식별자가 올바르지 않습니다.')
    return filesystem_path(Path(db).parent/'uploads'/digest/STATE_DIR)


def save_pending(state):
    """사실 확인 화면의 상태(입력값·답)를 디스크에 둠: 새로 고쳐도 올린 파일과 답이 남게."""
    path=state_folder(state['db'],state['digest'])/'pending.json'
    path.write_text(json.dumps(state,ensure_ascii=False),encoding='utf-8')


def load_pending(db,digest):
    try:
        state=json.loads((state_folder(db,digest)/'pending.json').read_text(encoding='utf-8'))
    except (OSError,ValueError):return None
    if not isinstance(state,dict) or state.get('digest')!=digest or not Path(state.get('facts_path','')).is_file():return None
    state['age']=tuple(state['age']);return state


ANSWERS_FORMAT='pipo-confirm-answers-v1'


def save_answers(db,digest,answers,facts):
    """사실 확인에서 고른 답을 업로드 폴더(페이지 내용의 sha256)에 남김. 질문 id와 답만 넣고 페이지 본문은 넣지 않음."""
    doc={'format':ANSWERS_FORMAT,'saved_at':time.strftime('%Y-%m-%d %H:%M'),'page_id':facts.get('page_id'),
         'harness_version':facts.get('harness_version'),'answers':answers}
    (state_folder(db,digest)/'answers.json').write_text(json.dumps(doc,ensure_ascii=False,indent=1),encoding='utf-8')


def load_answers(db,digest):
    """(답, 저장한 때). 없거나 읽을 수 없으면 ({}, None)."""
    try:
        doc=json.loads((state_folder(db,digest)/'answers.json').read_text(encoding='utf-8'))
    except (OSError,ValueError):return {},None
    if not isinstance(doc,dict) or doc.get('format')!=ANSWERS_FORMAT or not isinstance(doc.get('answers'),dict):return {},None
    return doc['answers'],doc.get('saved_at')


@st.cache_data(show_spinner=False,max_entries=32)
def _capacity(db,pool_version,age):
    """지금 추출 방식에서 이 타깃 연령으로 뽑을 수 있는 후보 수: (타깃 연령 안, 주변 연령, 주변 연령 비중 상한). 못 세면 None."""
    from pipo.params import load_sampling
    from pipo.paths import config_path
    from pipo.pipeline import DEFAULT_CONFIG
    from pipo.store import open_store
    try:
        sv=load_sampling(config_path(DEFAULT_CONFIG['sampling']).as_posix()).values
        repo=open_store(db)
        try:n_in,n_out=repo.candidate_counts(tuple(age),sigma=float(sv['age_sigma']),k=float(sv['candidate_range_sigma']),pool_version=pool_version)
        finally:repo.close()
        return n_in,n_out,float(sv['spill_cap'])
    except Exception:  # noqa: BLE001 - 미리 세지 못해도 분석은 막지 않음 (모자라면 파이프라인이 경고를 남김)
        logging.exception('bot capacity check failed');return None


NO_CTA_CONFIRM_OFF=('참여 버튼을 찾지 못했습니다. 이대로는 참여 완료를 계산할 수 없어 분석을 시작하지 않았습니다. '
                    '"분석 전에 자동으로 못 읽은 항목을 직접 확인하기"를 켜고 다시 시작하면, 다음 화면에서 참여 버튼을 직접 고를 수 있습니다.')


def Q_has_cta(facts):
    from pipo.app.fact_questions import has_landing_cta
    return has_landing_cta(facts)


def read_upload(job):
    """1단계 워커: 올린 파일 저장 -> 하네스로 페이지 읽기(한 번) -> 요소 사실을 파일로 둠. UI·세션 상태를 건드리지 않음."""
    started=time.monotonic()
    sources=save_html(job['files'],job['db'])
    facts=harness_adapter.extract(sources,VIEWPORT)
    digest=upload_digest(sources,job['db'])
    folder=state_folder(job['db'],digest);(folder/'raw').mkdir(parents=True,exist_ok=True)
    facts_path=folder/'facts.json'
    facts_path.write_text(json.dumps(facts,ensure_ascii=False),encoding='utf-8')
    raw=[]
    for i,f in enumerate(job['files']):
        path=folder/'raw'/f'{i}{Path(f.name).suffix.lower()}';path.write_bytes(f.getvalue())
        raw.append({'name':f.name,'path':str(path)})
    seconds=round(time.monotonic()-started,1)
    logging.info('page read once in %.1fs (%s)',seconds,digest[:12])
    # 답: 확인하다 만 것이 있으면 그것, 없으면 지난번 분석 때 저장한 답 (같은 페이지를 다시 올린 경우)
    answers=(load_pending(job['db'],digest) or {}).get('answers') or {};restored_at=None
    if answers:restored_at=time.strftime('%Y-%m-%d %H:%M',time.localtime((folder/'pending.json').stat().st_mtime))
    else:answers,restored_at=load_answers(job['db'],digest)
    state={'digest':digest,'db':str(job['db']),'topic':job['topic'],'age':list(job['age']),'seed':job['seed'],'seed_text':job.get('seed_text',''),'n':job['n'],
           'placeholders':job['placeholders'],'refs':[s.ref for s in sources],'facts_path':str(facts_path),'raw':raw,
           'answers':answers,'read_seconds':seconds,'no_cta':not Q_has_cta(facts)}
    if answers and restored_at:state['restored_at']=restored_at
    save_pending(state)
    state['age']=tuple(state['age'])
    return state


def _execute(job):
    """2단계 워커: 읽어 둔 요소 사실(+ 사람이 답한 사실)로 모의 행동 계산. UI와 세션 상태를 건드리지 않음."""
    from pipo.store import open_store
    if job.get('facts_path'):
        sources=tuple(PageSource('html',ref,facts_override=job['facts_path']) for ref in job['refs'])
    else:sources=save_html(job['files'],job['db'])
    repo=open_store(job['db'])
    try:
        req=RunRequest(pages=sources,age_range=tuple(job['age']),topic=job['topic'],n=job['n'],seed=job['seed'],
                       placeholders=job['placeholders'],facts_patch=job.get('patch_path'))
        return run_simulation(req,repo)
    finally:repo.close()


def stored_files(state):
    """확인 상태에 남겨 둔 원래 업로드 파일 (입력 화면으로 돌아갈 때)."""
    return tuple(StoredUpload(r['name'],Path(r['path']).read_bytes()) for r in state.get('raw') or [] if Path(r['path']).is_file())


def run_pending(clear_runs):
    job=st.session_state['analysis_job']
    reading=job.get('stage')=='read'
    if 'analysis_future' not in st.session_state:
        st.session_state['analysis_started']=time.monotonic()
        st.session_state['analysis_future']=_executor().submit(read_upload if reading else _execute,job)
    with st.container(key='analysis_loading'):
        if reading:
            after='페이지를 다 읽으면 사실 확인 화면이 열립니다.' if job.get('confirm',True) else '페이지를 다 읽으면 바로 계산하고 리포트가 열립니다.'
            st.html('<h1>페이지를 분석 중입니다</h1><p>'+after+'</p><div class="pipo-loading-track" role="progressbar" aria-label="페이지 읽는 중"><span></span></div>')
            st.caption('페이지 구조를 읽고 있습니다.')
        else:
            st.html('<h1>페이지를 분석 중입니다</h1><p>분석이 끝나면 리포트가 열립니다.</p><div class="pipo-loading-track" role="progressbar" aria-label="페이지 분석 중"><span></span></div>')
            st.caption(f"가상 사용자 {int(job['n']):,}명의 행동을 계산하고 있습니다."+(' 봇 수가 많아 평소보다 오래 걸립니다. 이 창을 닫지 마세요.' if int(job['n'])>=3000 else ''))

        @st.fragment(run_every=.5)
        def poll():
            future=st.session_state.get('analysis_future')
            if future is None:return
            if not future.done():
                return
            following=None
            try:
                result=future.result()
                if reading and not job.get('confirm',True) and result.get('no_cta'):
                    # 사실 확인을 껐는데 참여 버튼이 0개: 계산으로 넘어가지 않고 입력 화면에서 알림 (사실 확인을 켜면 직접 고를 수 있음)
                    st.session_state['error']=NO_CTA_CONFIRM_OFF
                    st.session_state['analysis_draft']={'files':job['files'],'topic':job['topic'],'age':tuple(job['age']),'confirm':False,'n':job['n'],'seed_text':job.get('seed_text','')}
                    st.session_state['restore_analysis_draft']=True
                elif reading and not job.get('confirm',True):
                    # 사실 확인을 끈 경우: 확인 화면 없이 읽은 사실 그대로 계산으로 넘어감 (사람이 답한 사실 없음)
                    st.session_state.pop('analysis_draft',None)
                    following={'stage':'run','db':result['db'],'topic':result['topic'],'age':tuple(result['age']),'seed':result['seed'],'n':result['n'],
                               'placeholders':result['placeholders'],'refs':result['refs'],'facts_path':result['facts_path'],'patch_path':None,
                               'digest':result['digest'],'draft':{'files':job['files'],'topic':job['topic'],'age':tuple(job['age']),'confirm':False,'n':job['n'],'seed_text':job.get('seed_text','')}}
                elif reading:
                    st.session_state['confirm']=result
                    st.session_state.pop('analysis_draft',None)
                    st.query_params.clear();st.query_params['confirm']=result['digest']
                else:
                    clear_runs()
                    st.session_state['view']={'db':str(job['db']),'run_id':result.run_id}
                    st.session_state.pop('analysis_draft',None)
                    state=st.session_state.pop('confirm',None)
                    digest=(state or {}).get('digest') or job.get('digest')
                    if digest:(state_folder(job['db'],digest)/'pending.json').unlink(missing_ok=True)
                    st.query_params.clear();st.query_params['run']=result.run_id
            except Exception as exc:
                logging.exception('HTML analysis failed')
                if isinstance(exc,ParamsTBDError):message='분석 설정이 아직 준비되지 않았습니다. 운영자에게 확인한 뒤 다시 시도해 주세요.'
                elif isinstance(exc,(ValueError,FactsValidationError)):message=str(exc)
                else:message='분석을 마치지 못했습니다. 잠시 후 다시 시도하거나 운영자에게 문의해 주세요.'
                st.session_state['error']=message
                if reading or not st.session_state.get('confirm'):
                    # 페이지 읽기에서 멈춤: 입력 화면으로 돌아가 올린 파일·주제·타깃을 유지
                    # 사실 확인을 끄고 계산에서 멈춘 경우도 입력 화면으로 (고른 값은 draft에 남겨 둠)
                    st.session_state['analysis_draft']=job.get('draft') or job
                    st.session_state['restore_analysis_draft']=True
                # 계산에서 멈춤: 사실 확인 화면으로 돌아감 (읽은 결과와 답은 그대로)
            finally:
                for name in ('analysis_job','analysis_future','analysis_started'):st.session_state.pop(name,None)
                if following:st.session_state['analysis_job']=following
            st.rerun()
        poll()


MAX_HTML_BYTES=5*1024*1024        # HTML 한 장
MAX_ZIP_BYTES=35*1024*1024        # HTML과 딸린 폴더를 묶은 ZIP
MAX_ZIP_UNPACKED=80*1024*1024
# .mhtml은 이미지가 파일 안에 글자(base64)로 들어 있어 같은 페이지라도 훨씬 큼. 아래 한도는 설계 가정 (한 개 한도는 pipo.mhtml.MAX_FILE)
MAX_MHTML_TOTAL=100*1024*1024     # 한 번에 올리는 .mhtml의 합, 그리고 .mhtml이 든 ZIP
MAX_MHTML_ZIP_UNPACKED=200*1024*1024
UPLOAD_MB=MAX_MHTML_TOTAL//(1024*1024)   # 업로드 칸이 받는 파일 하나의 크기. 종류별 한도는 save_html이 따로 봄


def save_html(files,db):
    """올린 파일을 uploads/<내용 sha256>/ 아래에 두고 장마다 PageSource를 돌려줌. 순서: 올린 순서(1장 = landing).

    HTML과 .mhtml을 섞어 올려도 됨: .mhtml은 그 자리에서 `<이름>.html`과 `<이름>_files/`로 풀어 HTML 저장본처럼 읽음 (pipo.mhtml)."""
    from pipo import mhtml
    if files and len(files)==1 and Path(files[0].name).suffix.lower()=='.zip':
        return _save_package(files[0],db)
    if not files or len(files)>12:raise ValueError('HTML 파일을 1-12장 올려 주세요.')
    parts=[];names=[]
    for f in files:
        data=f.getvalue()
        name=re.sub(r'[^\w.\-]','_',Path(f.name).name)[:100]
        if mhtml.is_mhtml(name):
            if not data.strip() or len(data)>mhtml.MAX_FILE:raise ValueError(f'.mhtml은 빈 파일이 아닌 {mhtml.MAX_FILE//(1024*1024)}MB 이하 파일을 올려 주세요.')
        elif Path(name).suffix.lower() not in ('.html','.htm'):raise ValueError('HTML(.html, .htm)과 단일 파일(.mhtml) 저장본만 지원합니다.')
        elif not data.strip() or len(data)>MAX_HTML_BYTES:raise ValueError('HTML은 빈 파일이 아닌 5MB 이하 파일을 올려 주세요.')
        names.append(name);parts.append(data)
    if len(set(names))!=len(names):raise ValueError('여러 장을 올릴 때는 HTML 파일 이름을 서로 다르게 지정해 주세요.')
    if sum(len(p) for n,p in zip(names,parts) if mhtml.is_mhtml(n))>MAX_MHTML_TOTAL:
        raise ValueError(f'한 번에 올리는 .mhtml은 모두 합쳐 {UPLOAD_MB}MB 이하만 지원합니다.')
    digest=hashlib.sha256(b''.join(n.encode()+b'\0'+p for n,p in zip(names,parts))).hexdigest()
    folder=filesystem_path(Path(db).parent/'uploads'/digest);folder.mkdir(parents=True,exist_ok=True)
    sources=[]
    for name,data in zip(names,parts):
        if mhtml.is_mhtml(name):path=mhtml.unpack(data,folder,name)      # a.mhtml -> a.mhtml.html: 같은 이름의 a.html과 겹치지 않음
        else:path=folder/name;path.write_bytes(data)
        sources.append(PageSource('html',str(path)))
    return tuple(sources)


def _save_package(file,db):
    """HTML 입력 한 칸에서 저장 HTML과 _files 폴더를 함께 받음. 묶음 안의 .mhtml도 한 장으로 셈 (경로 이름순, HTML과 섞여도 됨)."""
    from pipo import mhtml
    raw=file.getvalue()
    try:
        z=zipfile.ZipFile(io.BytesIO(raw));entries=z.infolist()
        single=any(mhtml.is_mhtml(e.filename) and not e.is_dir() for e in entries)     # .mhtml이 든 묶음: 한도가 따로
        if len(raw)>(MAX_MHTML_TOTAL if single else MAX_ZIP_BYTES):
            raise ValueError(f'.mhtml이 든 ZIP은 {UPLOAD_MB}MB 이하만 지원합니다.' if single else 'HTML 묶음 ZIP은 35MB 이하만 지원합니다.')
        if len(entries)>1500 or sum(e.file_size for e in entries)>(MAX_MHTML_ZIP_UNPACKED if single else MAX_ZIP_UNPACKED):
            raise ValueError('HTML 묶음의 파일 수 또는 압축 해제 크기가 너무 큽니다.')
        allowed={'.html','.htm','.css','.png','.jpg','.jpeg','.gif','.webp','.svg','.ico','.woff','.woff2','.ttf','.otf',*mhtml.SUFFIXES}
        records=[]
        for e in entries:
            name=e.filename
            if not e.flag_bits & 0x800:
                # 일부 macOS ZIP은 UTF-8 이름에 UTF-8 플래그를 설정하지 않음.
                try:name=name.encode('cp437').decode('utf-8')
                except UnicodeError:pass
            path=Path(unicodedata.normalize('NFC',name.replace('\\','/')))
            if path.is_absolute() or '..' in path.parts or ':' in name or e.flag_bits&1:
                raise ValueError('HTML 묶음에 허용되지 않는 파일 경로가 있습니다.')
            if any(part=='__MACOSX' or part=='.DS_Store' or part.startswith('._') for part in path.parts):continue
            if e.is_dir() or path.suffix.lower() not in allowed:continue
            if mhtml.is_mhtml(path):
                if e.file_size>mhtml.MAX_FILE:raise ValueError(f'묶음 안의 .mhtml은 한 개에 {mhtml.MAX_FILE//(1024*1024)}MB 이하만 지원합니다.')
            elif e.file_size>10*1024*1024:raise ValueError('묶음 안의 개별 파일은 10MB 이하만 지원합니다.')
            records.append((path,z.read(e)))
        inside=lambda p:any(x.endswith('_files') for x in p.parts[:-1])
        # .mhtml은 풀린 HTML의 이름(<이름>.mhtml.html)으로 순서에 들어감: 0_landing/, 1_step/ 폴더 순서 규칙이 HTML과 같음
        unpacked={p:p.with_name(re.sub(r'[^\w.\-]','_',p.name)[:100]+'.html') for p,_ in records if mhtml.is_mhtml(p) and not inside(p)}
        pages=sorted([p for p,_ in records if p.suffix.lower() in ('.html','.htm') and not inside(p)]+list(unpacked.values()))
        if not 1<=len(pages)<=12:raise ValueError('묶음에 분석할 HTML이 1-12장 있어야 합니다.')
        if len({str(p).casefold() for p in [r for r,_ in records]+list(unpacked.values())})!=len(records)+len(unpacked):raise ValueError('묶음에 중복 파일 경로가 있습니다.')
        folder=filesystem_path(Path(db).parent/'uploads'/hashlib.sha256(raw).hexdigest());folder.mkdir(parents=True,exist_ok=True)
        for path,data in records:
            if mhtml.is_mhtml(path):
                if path in unpacked:
                    (folder/path).parent.mkdir(parents=True,exist_ok=True)
                    mhtml.unpack(data,(folder/path).parent,unpacked[path].name[:-5])
                continue
            target=folder/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
        return tuple(PageSource('html',str(folder/p)) for p in pages)
    except zipfile.BadZipFile as exc:raise ValueError('올바른 HTML 묶음 ZIP 파일이 아닙니다.') from exc


@st.cache_data(show_spinner=False)
def _chromium():
    from pipo.setup_check import chromium_status
    return chromium_status()


def show(db,status,clear_runs,seed_factory,workspace=None):
    from pipo.app.upload_guide import age_label
    db=Path(db);st.session_state['db']=str(db)
    draft=st.session_state.get('analysis_draft')
    if draft and st.session_state.pop('restore_analysis_draft',False):
        st.session_state['analysis_topic']=draft['topic']
        st.session_state['analysis_age']=draft['age']
        st.session_state['analysis_confirm']=bool(draft.get('confirm',True))
        if draft.get('n') in RO.BOT_CHOICES:st.session_state['analysis_bots']=draft['n']
        st.session_state['analysis_seed']=str(draft.get('seed_text') or '')
    for key in ('compare_mode','analysis_mode','previous_report','pair_report_a','pair_report_b'):
        st.session_state.pop(key,None)
    stt=status(str(db))
    ready=not stt.get('error') and bool(stt.get('pools'))
    if not ready:
        # 준비 안 됨: 이유와 고치는 명령을 화면 맨 위에. 준비를 마치고 새로 고치면 다시 확인함
        from pipo.setup_check import SETUP_CMD,SETUP_SOURCE_CMD
        if hasattr(status,'clear'):status.clear()
        with st.container(key='setup_notice'):
            if stt.get('error'):
                st.warning('분석 데이터(DB)를 열지 못해 분석을 시작할 수 없습니다.')
                st.caption(str(stt['error']))
            else:
                st.warning('가상 사용자 집단(봇 집단)이 아직 없어 분석을 시작할 수 없습니다. 터미널에서 아래 명령을 한 번 실행한 뒤 이 화면을 새로 고치세요.')
            st.code(SETUP_CMD,language=None)
            st.caption('봇 집단 파일은 저장소에 없습니다. 이미 만든(받은) 봇 파일이 있으면 위 명령에 그 경로를 넣으세요. '
                       '없으면 원본 데이터(Nemotron-Personas-Korea Extended)를 직접 받아 아래 명령으로 만듭니다. 순서는 `docs/INSTALL.md`, 무엇이 빠졌는지는 `python -m pipo doctor`로 볼 수 있습니다.')
            st.code(SETUP_SOURCE_CMD,language=None)
    with st.container(key='analysis_workspace'):
        left,right=st.columns([1.12,1],gap='large')
        with left:
            with st.container(key='upload_panel'):
                files=st.file_uploader('HTML 입력',type=['html','htm','mhtml','mht','zip'],accept_multiple_files=True,max_upload_size=UPLOAD_MB,key='analysis_html')
                if files:
                    st.session_state.pop('analysis_draft',None)
                elif draft:
                    files=draft['files']
                    st.caption('이전에 선택한 파일: '+', '.join(f.name for f in files))
                    if st.button('선택한 파일 지우기',key='discard_analysis_draft'):
                        st.session_state.pop('analysis_draft',None);st.rerun()
                st.caption('파일을 끌어놓거나 Upload 버튼을 누르세요.')
        with right:
            st.markdown('### 분석 대상')
            topics=sorted({t for p in stt.get('pools') or [] for t in p.get('topics') or []}) or [t for t in TOPICS if t!=NO_TOPIC]
            topics=[t for t in topics if t!=NO_TOPIC]+[NO_TOPIC]
            topic=st.selectbox('주제 입력',topics,index=None,placeholder='페이지 주제 선택',format_func=lambda t:TOPICS.get(t,t),key='analysis_topic')
            st.caption('페이지 내용에 맞는 주제를 선택하세요. 맞는 주제가 없으면 해당 주제 없음을 고르세요. 이때는 주제에 대한 관심을 중간으로 두고 계산합니다.')
            with st.container(key='target_age'):
                age=st.slider('타깃 입력',19,90,(25,34),format='%d세',key='analysis_age')
                if age[0] == age[1]:
                    st.html('<style>.st-key-target_age div:has(>div>input[aria-label$="start"])>[data-testid="stSliderThumbValue"]{visibility:hidden;}</style>')
            st.caption('주요 고객의 연령대입니다. 분석에는 주변 연령대도 일부 포함됩니다.')
            with st.container(key='bot_count'):
                fixed_n=getenv('PIPO_APP_BOTS')
                if fixed_n:
                    bots=int(fixed_n);st.caption(f'봇 수 {bots:,}명 (환경 변수 PIPO_APP_BOTS로 고정)')
                else:
                    # 타깃 연령과 같은 드래그 막대. 멈추는 지점은 BOT_CHOICES 네 곳뿐이라 그 사이 값은 고를 수 없음
                    if st.session_state.get('analysis_bots') not in RO.BOT_CHOICES:st.session_state['analysis_bots']=RO.BOT_DEFAULT
                    bots=st.select_slider('봇 수',options=RO.BOT_CHOICES,format_func=lambda n:f'{n:,}명',key='analysis_bots')
                    st.caption('계산에 쓰는 가상 사용자 수입니다. 많을수록 숫자가 덜 흔들리고 시간이 더 걸립니다.')
                short=None
                if ready:
                    pools=[p.get('pool_version') for p in stt.get('pools') or []]
                    cap=_capacity(str(db),pools[-1] if pools else None,tuple(age))
                    if cap and RO.selectable(*cap,bots)<bots:
                        short=RO.max_bots(*cap,bots)
                        usable=[c for c in RO.BOT_CHOICES if c<=short]
                        st.warning(f'타깃 {age_label(age)}에는 봇이 모자라 {bots:,}명을 뽑을 수 없습니다. 지금 방식으로는 {short:,}명까지 됩니다 '
                                   f'(타깃 연령 {cap[0]:,}명, 주변 연령은 뽑는 수의 {cap[2]:.0%}까지). '
                                   +(f'봇 수를 {usable[-1]:,}명 이하로 고르거나 타깃 연령을 넓혀 주세요.' if usable else '타깃 연령을 넓혀 주세요.'))
        st.divider()
        with st.container(key='confirm_choice'):
            if 'analysis_confirm' not in st.session_state:st.session_state['analysis_confirm']=True
            confirm=st.checkbox('분석 전에 자동으로 못 읽은 항목을 직접 확인하기',key='analysis_confirm')
            st.caption('켜 두면 페이지를 읽은 뒤, 자동으로 읽지 못한 항목(최소 지출 금액, 참여 조건 등)을 묻는 화면이 열립니다. '
                       '끄면 묻지 않고 바로 계산합니다. 이때 읽지 못한 부담 요소는 계산에서 빠져, 결과가 실제보다 좋게 나올 수 있습니다.')
        with st.expander('고급 설정'):
            seed_text=st.text_input('난수 재현 번호 (비워 두면 새 번호)',key='analysis_seed',placeholder='예: 123456789')
            st.caption(RO.SEED_HELP+' 번호는 리포트의 "난수 재현 번호"에 적혀 있습니다.')
            seed_value,seed_error=RO.parse_seed(seed_text)
            if seed_error:st.error(seed_error)
        note,action=st.columns([2.3,1],gap='large',vertical_alignment='center')
        with note:
            missing=([] if ready else ['봇 집단'])+([] if files else ['HTML 파일'])+([] if topic is not None else ['주제'])
            if missing:st.caption('분석을 시작하려면 필요한 것: '+', '.join(missing)+('. 봇 집단은 화면 맨 위의 안내를 따르세요.' if not ready else ''))
            else:st.caption(f'파일 {len(files)}개, 주제 {TOPICS.get(topic,topic)}, 타깃 {age_label(age)}, 봇 {bots:,}명'+(f', 재현 번호 {seed_value}' if seed_value else ''))
        with action:
            go=st.button('분석 시작',type='primary',width='stretch',disabled=not ready or not files or topic is None or bool(seed_error) or short is not None)
    if not go:return
    if not files or topic is None:
        st.error('HTML 파일과 주제를 선택해 주세요.');return
    browser_ok,browser_detail=_chromium()
    if not browser_ok:
        # 페이지를 읽는 브라우저가 없음: 분석을 시작하지 않고 고치는 명령을 보여 줌 (올린 파일·주제는 그대로)
        from pipo.setup_check import CHROMIUM_CMD,INSTALL_CMD
        _chromium.clear()
        with st.container(key='browser_notice'):
            st.warning(f'페이지를 읽는 브라우저(Chromium)가 준비되지 않아 분석을 시작할 수 없습니다. ({browser_detail}) 터미널에서 아래 명령을 실행한 뒤 다시 눌러 주세요.')
            st.code(INSTALL_CMD if '패키지' in browser_detail else CHROMIUM_CMD,language=None)
        return
    st.session_state.pop('error',None)
    st.session_state.pop('confirm',None)
    st.session_state['analysis_job']={'stage':'read','db':str(db),'files':tuple(StoredUpload(f.name,f.getvalue()) for f in files),'topic':topic,'age':tuple(age),'confirm':bool(confirm),'seed':seed_value if seed_value is not None else seed_factory(),'seed_text':str(seed_value or ''),'n':bots if fixed_n else RO.check_bots(bots),'placeholders':getenv('PIPO_APP_PLACEHOLDERS','1')=='1'}
    st.rerun()
