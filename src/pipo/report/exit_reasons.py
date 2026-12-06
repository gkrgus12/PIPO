"""종료 상태와 실제 판단 이벤트로 분류하는 이탈 이유. 심리적 원인 추정 없음."""
from collections import Counter,defaultdict
from html import escape
from pipo.engine.walk import PAGE_ELEMENT
from pipo.report.presentation import is_conversion,is_unconfirmed,element_name,position


REASONS={
    'reach':('참여 버튼 도달 전 이탈','설정된 스크롤 범위나 노출 조건 때문에 참여 버튼을 보지 못했습니다.'),
    'operation':('버튼 조작 실패','버튼 조작 실패 후 클릭 판단으로 진행하지 못했습니다. 재시도 결과도 포함합니다.'),
    'decision':('클릭 판단 후 미클릭','참여 의향과 개인 성향으로 계산한 클릭 확률에 난수를 적용한 결과입니다.'),
    'intent':('참여 의향 감소','모델의 참여 의향 값이 종료 기준에 도달했습니다.'),
    'patience':('진행 부담 누적','모델의 인내 값이 종료 기준에 도달했습니다.'),
    'deferred':('참여 보류 · 상세 이유 미기록','참여 보류 상태는 남아 있지만 세부 클릭 판단 기록을 확인할 수 없습니다.'),
    'unknown':('이탈 이유 기록 부족','이탈 기록은 있지만 구체적인 이유를 확인할 로그가 없습니다.'),
}

DRIVERS={'purchase_burden':'결제 부담','privacy_burden':'개인정보 입력 부담',
         'context_switch':'앱 설치·화면 전환 부담','social_dependency':'타인 참여 조건',
         'funnel_steps':'참여 단계 수','required_fields':'필수 입력 항목',
         'auth_burden':'로그인·인증 절차','task_complexity':'과제 복잡도',
         'condition_burden':'참여 조건·유의사항','modal_friction':'팝업 부담',
         'fail_cost':'버튼 조작 실패 부담'}


# 의향 이탈의 세 종류 (엔진 v1.2, 엔진_패치노트.md D19·D20). 값 = (짧은 이름, 설명)
INTENT_KINDS={
    'E5-EXIT-M':('의향 값이 종료 기준에 도달','모델의 참여 의향 값이 종료 기준에 도달했습니다.'),
    'E5-REJUDGE-M':('다음으로 넘어가지 않음','참여 절차를 진행하다 참여 의향이 낮아져, 다음으로 넘어가지 않았습니다.'),
    'E5-REJUDGE-END':('제출하지 않음','참여 절차의 끝에서 참여 의향이 낮아져, 제출하지 않았습니다.'),
}
JUDGED=('click','continue')   # 계속하기로 한 판단 (첫 클릭, 다시 판단에서 계속)


def _ordered(events):return sorted(events,key=lambda e:e.get('seq',0))


def intent_kind(events):
    """의향 이탈을 결정한 규칙. 기록이 없으면(옛 실행) 의향 값이 종료 기준에 도달한 것으로 봄."""
    for e in reversed(_ordered(events)):
        if e.get('step')=='5_decide' and e.get('outcome')=='exit_intent':
            return e.get('rule_id') if e.get('rule_id') in INTENT_KINDS else 'E5-EXIT-M'
    return 'E5-EXIT-M'


def after_last_judgment(events):
    """마지막으로 계속하기로 판단한 뒤의 기록. 그런 판단이 없으면(클릭 전 이탈) 전체."""
    rows=_ordered(events);start=0
    for i,e in enumerate(rows):
        if e.get('step')=='5_decide' and e.get('outcome') in JUDGED:start=i+1
    return rows[start:]


def intent_description(kinds):
    """인원이 가장 많은 종류의 설명 + 나머지 종류의 인원."""
    order=sorted(kinds.items(),key=lambda x:(-x[1],list(INTENT_KINDS).index(x[0])))
    text=INTENT_KINDS[order[0][0]][1]
    if len(order)>1:
        text=text[:-1]+f' ({order[0][1]:,}명). 그 밖에 '+', '.join(f'{INTENT_KINDS[k][0]} {n:,}명' for k,n in order[1:])+'.'
    return text


def classify(session,events):
    if is_conversion(session) or is_unconfirmed(session):return None
    end=session.get('end_type')
    if end=='unseen':return 'reach'
    if end=='exit_intent':return 'intent'
    if end=='exit_patience':return 'patience'
    if end=='deferred':
        target=session.get('end_element_id')
        decisions=[e for e in events if target is not None and e.get('element_id')==target and e.get('step')=='5_decide' and e.get('outcome') in ('cta_op_failed','no_click','click')]
        if decisions:
            outcome=max(decisions,key=lambda e:e.get('seq',0))['outcome']
            if outcome=='cta_op_failed':return 'operation'
            if outcome=='no_click':return 'decision'
        if target and target in (session.get('cta_op_failed') or []):return 'operation'
        return 'deferred'
    return 'unknown'


def top_location(sessions,facts):
    """이 사유의 종료가 가장 많이 기록된 위치. 위치 기록이 없으면 None. 원인이 아니라 기록된 자리."""
    at=Counter(s.get('end_element_id') for s in sessions if s.get('end_type')!='unseen' and s.get('end_element_id') is not None)
    if not at:return None
    eid,n=sorted(at.items(),key=lambda x:(-x[1],str(x[0])))[0]
    if eid==PAGE_ELEMENT:return {'id':eid,'name':'페이지 전체','position':'특정 요소가 아닌 페이지 단위 기록','count':n}
    element=next((e for e in (facts or {}).get('elements') or [] if e.get('element_id')==eid),None)
    if element is None:return None
    return {'id':eid,'name':element_name(element),'position':position(element,facts),'count':n}


def counts(sessions,by_uid,facts=None):
    groups=defaultdict(list)
    for s in sessions:
        key=classify(s,by_uid.get(s.get('persona_uuid'),[]))
        if key:groups[key].append(s)
    result=[]
    for key,ss in sorted(groups.items(),key=lambda item:(-len(item[1]),list(REASONS).index(item[0]))):
        drivers=Counter();description=REASONS[key][1];label='이탈 전 감소가 기록된 요인'
        metric={'intent':'dM','patience':'dP'}.get(key)
        if metric:
            for s in ss:
                events=by_uid.get(s.get('persona_uuid'),[])
                # 의향 이탈: 마지막 판단 뒤에 깎인 것만 (그 전에 깎인 것은 이미 판단에 반영됨)
                if key=='intent':events=after_last_judgment(events)
                found={DRIVERS[e['outcome']] for e in events
                       if e.get('outcome') in DRIVERS and (e.get(metric) or 0)<0}
                drivers.update(found)
        if key=='intent':
            description=intent_description(Counter(intent_kind(by_uid.get(s.get('persona_uuid'),[])) for s in ss))
            label='마지막 판단 뒤 감소가 기록된 요인'
        result.append({'key':key,'name':REASONS[key][0],'description':description,'count':len(ss),'drivers_label':label,
                       'location':top_location(ss,facts) if facts is not None else None,
                       'drivers':[{'name':name,'count':n} for name,n in sorted(drivers.items(),key=lambda x:(-x[1],x[0]))[:3]]})
    return result


CSS='''
.pipo-report .v-exit-reasons{margin-top:28px;text-align:left;}
.pipo-report .v-exit-reasons h3{font-size:18px;font-weight:550;margin:0 0 8px;}
.pipo-report .v-reason-row{padding:16px 0;border-bottom:1px solid var(--line);}
.pipo-report .v-reason-heading{display:flex;justify-content:space-between;align-items:baseline;gap:16px;}
.pipo-report .v-reason-heading b{font-size:22px;font-weight:500;white-space:nowrap;}
.pipo-report .v-reason-heading small{font-size:13px;color:var(--sub);font-weight:400;}
.pipo-report .v-reason-track{height:6px;background:var(--panel);margin:10px 0;}
.pipo-report .v-reason-track span{height:100%;display:block;background:var(--accent);}
.pipo-report .v-reason-row p{color:var(--sub);font-size:13px;line-height:1.6;max-width:70ch;}
'''


def render(rows,title='이탈 이유',compact=False):
    total=sum(r['count'] for r in rows)
    if not total:return ''
    esc=lambda s:escape(str(s),quote=True)
    content=[]
    for row in rows:
        rate=row['count']/total
        note='' if compact else f'<p>{esc(row["description"])}</p>'
        if row.get('drivers'):
            note+=f'<p>{esc(row.get("drivers_label") or "이탈 전 감소가 기록된 요인")}: '+', '.join(f'{esc(d["name"])} {d["count"]:,}명' for d in row['drivers'])+' (중복 가능)</p>'
        content.append(f'<div class="v-reason-row"><div class="v-reason-heading"><span>{esc(row["name"])}</span><b>{row["count"]:,}명 <small>{rate:.1%}</small></b></div><div class="v-reason-track" aria-hidden="true"><span style="width:{rate*100:.4f}%"></span></div>{note}</div>')
    return f'<section class="v-exit-reasons" aria-label="{esc(title)}"><h3>{esc(title)}</h3><p class="v-note">이탈 {total:,}명 기준. 한 사람을 하나의 종료 이유로 집계합니다.</p>'+''.join(content)+'<p class="v-note">시뮬레이션에 기록된 종료 이유입니다. 실제 사람의 심리나 해당 요소의 문제를 확정한 결과는 아닙니다.</p></section>'
