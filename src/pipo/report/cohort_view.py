"""저장된 참여자 속성의 집계. 필터 적용 전 모집단과 난수 조건 안내."""
from collections import Counter
from html import escape
from pipo.report.visuals import age_group
from pipo.report.tables import AXES,AXIS_KO


def render(sessions,attrs,run):
    users={s['persona_uuid'] for s in sessions}
    n=len(users)
    def bars(title,counts):
        rows=[]
        for name,count in sorted(counts.items()):
            rate=count/n if n else 0
            rows.append(f'<div class="v-group"><span>{escape(str(name))}</span><div><div class="v-gbar" style="width:{rate*100:.3f}%"></div></div><span class="v-num"><b>{count:,}명</b>{rate:.1%}</span></div>')
        return f'<section class="v-section"><h3>{title}</h3>'+''.join(rows)+'</section>'
    ages=Counter();sexes=Counter();target=Counter()
    for uid in users:
        a=attrs.get(uid) or {}
        ages[age_group(a.get('age'))]+=1
        sexes[a.get('sex') or '정보 없음']+=1
        label='타깃 연령' if a.get('in_target') is True else '주변 연령' if a.get('in_target') is False else '정보 없음'
        target[label]+=1
    seed=escape(str(run.get('seed','기록 없음')))
    pool=escape(str(run.get('pool_version') or '기록 없음'))
    traits=[]
    colors=['#555555','#777777','#999999','#bbbbbb','var(--accent)','var(--panel)']
    for axis in AXES:
        counts=Counter()
        for uid in users:
            a=attrs.get(uid) or {};level=(a.get('levels') or {}).get(axis)
            counts[level if (a.get('trait_status') or {}).get(axis)=='scored' and level in (1,2,3,4,5) else '미채점']+=1
        segments=[];names=[]
        for level,color in zip([1,2,3,4,5,'미채점'],colors):
            count=counts[level];label=f'{level}단계' if isinstance(level,int) else level
            names.append(f'{label} {count:,}명')
            if count:segments.append(f'<span style="width:{count/n*100:.4f}%;background:{color}" title="{label} {count:,}명"></span>')
        traits.append(f'<div class="cohort-trait"><b>{AXIS_KO[axis]}</b><div class="cohort-stack" role="img" aria-label="{escape(", ".join(names))}">{"".join(segments)}</div><p>{", ".join(names)}</p></div>')
    return f'''<style>.cohort-charts{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:24px}}.cohort-charts .v-group{{grid-template-columns:78px minmax(0,1fr) 65px;gap:8px}}.cohort-charts .v-num b{{font-size:17px}}.cohort-trait{{margin-top:20px}}.cohort-stack{{display:flex;height:14px;margin:8px 0}}.cohort-trait p{{font-size:12px;color:var(--sub)}}@media(max-width:767px){{.cohort-charts{{grid-template-columns:1fr}}}}</style>
    <h2>시뮬레이션 참여자 {n:,}명</h2><p>아래 분포는 필터 적용 전 전체 참여자 기준입니다.</p>
    <div class="cohort-charts">{bars('연령대',ages)}{bars('성별',sexes)}{bars('타깃 연령 포함 여부',target)}</div>
    <section class="v-section"><h3>성향 단계 분포</h3><p>페르소나의 설정 단계 (1–5)</p>{''.join(traits)}</section>
    <section class="v-section"><h3>난수 조건</h3><p>난수 재현 번호 <b>{seed}</b> / 봇 데이터 {pool}</p>
    <p>봇 추출 → 성향 내 개인차 → 읽기 → 조작 → 재시도 → 클릭</p>
    <p>난수는 위 과정의 표본 추출과 확률 판단에 사용됩니다. 단일한 적용 비율로 표시할 수 없으며, 이번 한 번의 실행만으로 결과 변동폭을 알 수는 없습니다.</p></section>'''
