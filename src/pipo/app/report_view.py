"""사용자용 리포트 렌더링. 저장된 집계값만 사용하는 자체 HTML/CSS 표현."""
from html import escape

CSS = """
.pipo-report { --paper:#f8f9f5; --panel:#ecefe7; --ink:#20251c; --sub:#535e49; --line:#d6ddce; --accent:#c6f24a;
  color:var(--ink); background:var(--paper); font-family:'Pretendard','Malgun Gothic',sans-serif;
  font-size:16px; line-height:1.65; word-break:keep-all; overflow-wrap:anywhere; font-variant-numeric:tabular-nums; padding:12px 0 28px; }
.pipo-report * { box-sizing:border-box; }
.pipo-report .r-chapter{margin:48px 0 24px;padding-top:24px;border-top:1px solid var(--line);text-align:left;}
.pipo-report .r-chapter h2{font-size:28px;font-weight:550;letter-spacing:-.03em;line-height:1.4;}
.pipo-report .r-chapter p{margin:8px 0 0;color:var(--sub);font-size:14px;max-width:70ch;}
.pipo-report .r-exit-location h3{font-size:17px;margin-bottom:8px;}
.pipo-report .r-exit-location .r-location-name{font-size:20px;font-weight:500;margin-bottom:8px;}
.pipo-report .r-summary.r-results{grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);gap:32px;align-items:center;}
.pipo-report .r-results h2{font-size:17px;}
.pipo-report .r-results .r-number{font-size:42px;font-weight:400;}
.pipo-report .r-results .r-conversion-rate{font-size:clamp(64px,9vw,104px);line-height:1.1;font-weight:500;letter-spacing:-.05em;color:var(--accent);margin:14px 0;}
.pipo-report .r-results .r-exit-rate{font-size:36px;font-weight:400;margin:12px 0;}
.pipo-report .r-result-basis{grid-column:1/-1;color:var(--sub);font-size:14px;}
.pipo-report .r-exit-location{padding:24px 0;}
.pipo-report .r-exit-location h2{margin-bottom:12px;}
.pipo-report .r-exit-location .r-sub{margin-top:8px;}
@media(max-width:767px){.pipo-report .r-summary.r-results{grid-template-columns:1fr;}.pipo-report .r-results>div{padding:12px 0;border-bottom:1px solid var(--line);}}
.pipo-report h1,.pipo-report h2,.pipo-report h3,.pipo-report p { margin:0; }
.pipo-report h1 { font-size:clamp(27px,3vw,38px); font-weight:400; letter-spacing:-.04em; line-height:1.4; }
.pipo-report h2 { font-size:23px; font-weight:500; letter-spacing:-.03em; line-height:1.45; }
.pipo-report h3 { font-size:18px; font-weight:600; line-height:1.5; }
.pipo-report .r-brand { display:flex; justify-content:space-between; align-items:center; gap:20px;
  border-bottom:1px solid var(--line); padding-bottom:18px; margin-bottom:30px; }
.pipo-report .r-brand b {font-size:22px; letter-spacing:-.06em;}
.pipo-report .r-brand span,.pipo-report .r-sub { color:var(--sub); font-size:14px; }
.pipo-report .r-context { display:flex; flex-wrap:wrap; gap:10px 26px; margin:14px 0 22px; color:var(--sub); }
.pipo-report .r-context b {color:var(--ink); font-weight:500; margin-left:8px;}
.pipo-report .r-notice {border-left:3px solid var(--ink); padding:10px 16px; background:var(--panel); font-size:14px;}
.pipo-report .r-notice span {display:block; color:var(--sub); margin-top:3px;}
.pipo-report .r-nocta {border:1px solid var(--ink); border-left-width:3px; padding:14px 16px; background:var(--panel); font-size:15px; margin-bottom:10px;}
.pipo-report .r-nocta b {display:block; font-size:17px; font-weight:600;}
.pipo-report .r-nocta span {display:block; color:var(--sub); margin-top:5px; font-size:14px;}
.pipo-report .r-results .r-uncounted {font-size:clamp(34px,4.6vw,52px); letter-spacing:-.03em; color:var(--ink);}
.pipo-report .r-facts-note {border-left:3px solid var(--accent); padding:10px 16px; margin-top:10px; font-size:14px;}
.pipo-report .r-facts-note p+p {margin-top:3px;}
.pipo-report .r-confirmed {margin-top:3px;}
.pipo-report .r-confirmed summary {cursor:pointer; font-weight:600;}
.pipo-report .r-confirmed summary .r-sub {margin-left:10px; font-weight:400;}
.pipo-report .r-answers {width:100%; border-collapse:collapse; margin:10px 0 8px; font-size:14px;}
.pipo-report .r-answers th,.pipo-report .r-answers td {text-align:left; vertical-align:top; padding:7px 10px 7px 0; border-bottom:1px solid var(--line);}
.pipo-report .r-answers thead th {color:var(--sub); font-weight:600;}
.pipo-report .r-answers tbody th {font-weight:600; width:34%;}
.pipo-report .r-summary {display:grid; grid-template-columns:minmax(0,1.65fr) minmax(240px,1fr);
  gap:32px; padding:38px 0; border-bottom:1px solid var(--line);}
.pipo-report .r-summary h2 {font-size:clamp(23px,2.3vw,30px); max-width:30ch; margin:8px 0 14px;}
.pipo-report .r-summary .r-number {font-size:64px; font-weight:300; letter-spacing:-.06em; line-height:1.1; margin:10px 0;}
.pipo-report .r-completion {background:var(--accent); color:#20251c; padding:24px; align-self:stretch;}
.pipo-report .r-completion .r-sub {color:#374321;}
.pipo-report .r-summary strong {font-weight:600;}
.pipo-report .r-section {padding-top:36px;}
.pipo-report .r-section > .r-sub {margin:7px 0 22px;}
.pipo-report .r-cols {display:grid; grid-template-columns:minmax(0,1.4fr) minmax(0,1fr); gap:48px;}
.pipo-report .r-flow-row {margin:19px 0;}
.pipo-report .r-label {display:flex; justify-content:space-between; align-items:baseline; gap:18px; margin-bottom:8px;}
.pipo-report .r-label span {overflow-wrap:anywhere;}
.pipo-report .r-label b {font-size:18px; font-weight:500; white-space:nowrap;}
.pipo-report .r-bar {height:12px; background:var(--ink); min-width:1px;}
.pipo-report .r-flow-row:first-child .r-bar {background:#999999;}
.pipo-report .r-flow-row:nth-child(2) .r-bar {background:#666666;}
.pipo-report .r-flow-row:nth-child(3) .r-bar {background:var(--accent);}
.pipo-report .r-outcome {display:grid; grid-template-columns:minmax(0,1fr) auto; gap:14px; padding:10px 0;}
.pipo-report .r-outcome b {font-weight:500; white-space:nowrap;}
.pipo-report .r-priority {display:grid; grid-template-columns:minmax(0,1fr) auto; gap:10px 28px;
  padding:22px 0; border-bottom:1px solid var(--line);}
.pipo-report .r-priority:first-of-type {border-top:1px solid var(--line);}
.pipo-report .r-priority .r-count {font-size:30px; font-weight:300; text-align:right; line-height:1.2;}
.pipo-report .r-priority .r-detail {grid-column:1/-1; display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr); gap:24px; margin-top:8px;}
.pipo-report .r-detail small {display:block; font-size:14px; color:var(--sub); margin-bottom:4px;}
.pipo-report .r-detail p {font-size:15px; overflow-wrap:anywhere;}
.pipo-report .r-empty {padding:30px; background:var(--panel);}
.pipo-report .r-foot {margin-top:32px; padding-top:18px; border-top:1px solid var(--line); color:var(--sub); font-size:14px;}
.pipo-report .r-foot p+p {margin-top:7px;}
@media (prefers-color-scheme:dark) {
 .pipo-report {--paper:#171717; --panel:#262626; --ink:#f4f4f4; --sub:#bcbcbc; --line:#444444; --accent:#d4ff63;}
}
@media (max-width:767px) {
 .pipo-report .r-summary,.pipo-report .r-cols,.pipo-report .r-priority .r-detail {grid-template-columns:1fr; gap:22px;}
 .pipo-report .r-completion {border:0; padding:24px;}
 .pipo-report .r-summary .r-number {font-size:52px;}
 .pipo-report .r-brand {align-items:flex-start;} .pipo-report .r-brand span {max-width:170px; text-align:right;}
 .pipo-report .r-context {gap:5px 18px; font-size:14px;}
}
@media print {
 .pipo-report {--paper:#ffffff; --panel:#f0f0f0; --ink:#171717; --sub:#555555; --line:#d9d9d9; --accent:#c6f24a;}
 .pipo-report .r-priority,.pipo-report .r-summary {break-inside:avoid;}
}
"""


def e(value):
    return escape(str(value), quote=True)


def pct(value):
    return "집계 없음" if value is None else f"{value * 100:.1f}%"


def chapter(title,description):
    return f'<header class="r-chapter"><h2>{e(title)}</h2><p>{e(description)}</p></header>'


def report_parts(base):
    """공통 머리말·핵심 수치와 이탈 위치를 분리해 탭 밖/안에 배치."""
    marker='<section class="r-summary r-results"'
    if marker not in base:return {'header':base,'metrics':'','location':''}
    head=base[:base.index('<header class="r-chapter">')]+'</article>'
    start=base.index(marker);end=base.index('</section>',start)+len('</section>')
    metrics='<article class="pipo-report">'+base[start:end]+'</article>'
    start=base.index('<section class="r-exit-location">');end=base.index('</section>',start)+len('</section>')
    return {'header':head,'metrics':metrics,'location':base[start:end]}


def render_report(model):
    n = model["n"]
    ratio = lambda value: "비율 해석 보류" if model["small"] else pct(value)
    top = model["locations"][0] if model["locations"] else None
    notes = []
    if model["placeholder"]:
        notes.append("미확정 설정의 임시값 사용")
    if model["manual"]:
        notes.append("사전 추출한 페이지 정보로 계산")
    if model["unscored"]:
        notes.append("일부 성향 또는 관심도 정보 미채점")
    if model["warnings"]:
        notes.append("입력 및 계산 주의사항 포함")
    notice = "가상 사용자 시뮬레이션 결과"
    if notes:
        notice += '<span>' + e(" / ".join(notes)) + '</span>'
    # 요약 근처: 계산에서 빠진 미확인 항목과 직접 확인한 사실 수
    facts_note = ''
    missing = model.get("unconfirmed_names") or []
    if missing:
        facts_note += (f'<p>자동으로도, 직접 입력으로도 확인하지 못한 항목 {len(missing):,}개는 계산에서 빠졌습니다.</p>'
                       f'<p class="r-sub">{e(", ".join(missing))}</p>')
    if model.get("style_note"):
        facts_note += f'<p>{e(model["style_note"])}</p>'
    if model.get("dominant_note"):
        facts_note += f'<p>{e(model["dominant_note"])}</p>'
    if model.get("cta_low_note"):
        facts_note += f'<p>{e(model["cta_low_note"])}</p>'
    if model.get("disabled_note"):
        facts_note += f'<p>{e(model["disabled_note"])}</p>'
    if model.get("image_note"):
        facts_note += f'<p>{e(model["image_note"])} 조건이나 혜택이 이미지 안에 있으면 직접 답한 것만 반영됩니다.</p>'
    # 직접 확인한 사실: 무엇을 답했는지 표로 (기본은 접힘, 요약 줄을 누르면 펼쳐짐). 내려받는 HTML에도 그대로 들어감
    record = model.get("confirmed_answers")
    if record is not None:
        answered = [r for r in record if r.get("answered")]
        skipped = [r for r in record if not r.get("answered")]
        rows = ''.join(f'<tr><th scope="row">{e(r["question"])}</th><td>{e(r.get("answer"))}</td></tr>' for r in answered)
        body = (f'<table class="r-answers"><thead><tr><th scope="col">질문</th><th scope="col">고른 답</th></tr></thead><tbody>{rows}</tbody></table>'
                if answered else '<p class="r-sub">답한 질문 없음</p>')
        if skipped:
            body += (f'<p class="r-sub">모르겠어요로 둔 질문 {len(skipped):,}개: {e(", ".join(r["question"] for r in skipped))}</p>'
                     '<p class="r-sub">이 질문은 확인되지 않은 것으로 두고 계산했습니다.</p>')
        facts_note += (f'<details class="r-confirmed" id="confirmed-facts"><summary>직접 확인한 사실 {model.get("confirmed_facts") or 0:,}개'
                       f'<span class="r-sub">답한 질문 {len(answered):,}개, 모르겠어요 {len(skipped):,}개</span></summary>{body}</details>')
    elif model.get("confirmed_facts"):
        facts_note += f'<p>직접 확인한 사실 {model["confirmed_facts"]:,}개 <span class="r-sub">무엇을 답했는지는 기록 없음</span></p>'
    if facts_note:
        facts_note = '<div class="r-facts-note" role="note">' + facts_note + '</div>'
    if not n:
        return '<article class="pipo-report"><h1>선택한 집단의 기록 없음</h1><p>집단 필터 변경 필요</p></article>'
    if top:
        conclusion = e(top["name"])
        if top.get('kind')=='cta':
            finding_label='클릭하지 않고 종료' if not top.get('clicked_before_exit') else '클릭 전후 미완료 종료'
        else:finding_label='완료 전 이탈'
        finding = f'{finding_label} <strong>{top["count"]:,}명</strong>'
        context = e(top["position"]) + f' / 선택 집단 {n:,}명 중 {ratio(top["rate"])}'
    elif model['completed']==n:
        conclusion = "선택 집단 전원 참여 완료"
        finding = "이탈 지점 기록 없음"
        context = "페이지 개선 효과에 대한 별도 변형 비교 필요"
    else:
        conclusion = "종료 위치가 기록된 이탈 없음"
        finding = "후속 경로가 확인되지 않은 기록 포함"
        context = "경로 미확인 기록은 완료나 이탈로 분류하지 않습니다."
    rate = "비율 해석 보류" if model["small"] else pct(model["rate"])
    unconfirmed=model.get('unconfirmed',0)
    exited=model.get('exited',n-model['completed']-unconfirmed)
    location_title='미완료 종료가 가장 많은 위치'
    location_note='종료가 기록된 위치이며, 해당 요소가 이탈 원인이라는 뜻은 아닙니다.'
    extra=''
    reason=model.get('top_reason')
    if reason:
        # 맨 위: 인원이 가장 많은 이탈 사유 (exit_reasons 분류). 요소 하나가 아니라 사유 기준
        location_title='가장 많은 이탈 사유'
        conclusion=e(reason['name'])
        extra+=f'<p class="r-sub">{e(reason["description"])}</p>' if reason.get('description') else ''
        finding=f'<strong>{reason["count"]:,}명</strong>'
        context=f'선택 집단 {n:,}명 중 {ratio(reason["count"]/n)}'+(f', 이탈 {exited:,}명 중 {ratio(reason["count"]/exited)}' if exited else '')
        where=reason.get('location')
        if where:
            extra+=(f'<p class="r-sub">이 사유의 종료가 가장 많이 기록된 위치: {e(where["name"])} ({e(where["position"])}) {where["count"]:,}명</p>')
        if reason.get('drivers'):
            extra+=f'<p class="r-sub">{e(reason.get("drivers_label") or "이탈 전 감소가 기록된 요인")}: '+', '.join(f'{e(d["name"])} {d["count"]:,}명' for d in reason['drivers'])+' (중복 가능)</p>'
        location_note='시뮬레이션에 기록된 종료 사유와 위치입니다. 종료가 기록된 위치이며, 해당 요소가 이탈 원인이라는 뜻은 아닙니다.'
    # 참여 버튼이 없는 페이지: 완료 0%가 "전원이 이탈했다"로 읽히지 않게 맨 위에 알리고, 완료·이탈 비율을 내지 않음
    nocta=bool(model.get('no_cta'))
    nocta_block=''
    rate_html=f'<p class="r-conversion-rate">{rate}</p><p class="r-sub">{model["completed"]:,}명 / 분석 사용자 {n:,}명</p>'
    exit_html=f'<p class="r-exit-rate">{ratio(exited/n)}</p><p class="r-sub">{exited:,}명 / 분석 사용자 {n:,}명</p>'
    basis=f'완료와 이탈은 같은 {n:,}명을 기준으로 집계합니다. 실제 방문자의 전환율 예측과 구분'
    if nocta:
        from pipo.report.presentation import NO_CTA_BODY,NO_CTA_TITLE
        nocta_block=f'<div class="r-nocta" role="alert"><b>{e(NO_CTA_TITLE)}</b><span>{e(NO_CTA_BODY)}</span></div>'
        rate_html='<p class="r-conversion-rate r-uncounted">계산할 수 없음</p><p class="r-sub">참여 버튼을 찾지 못함</p>'
        exit_html='<p class="r-exit-rate r-uncounted">계산할 수 없음</p><p class="r-sub">참여 버튼이 없어 완료와 이탈을 나누지 않음</p>'
        basis=f'분석 사용자 {n:,}명의 읽기와 스크롤 기록은 남아 있습니다. 참여 완료와 이탈은 집계하지 않았습니다.'
        location_title,conclusion,finding,extra='참여 버튼 없음',e('참여 완료를 계산할 수 없음'),'',''
        context=f'분석 사용자 {n:,}명은 참여 버튼을 만나지 못한 채 페이지 읽기를 마쳤습니다.'
        location_note='이탈 사유와 위치는 참여 버튼이 정해진 뒤에 볼 수 있습니다.'
    reach_exited=model.get('reach_exited',0)
    exit_breakdown=(f'<p class="r-result-basis r-exit-breakdown">참여 버튼 도달 전 이탈 <strong>{reach_exited:,}명</strong> / 그 외 이탈 <strong>{exited-reach_exited:,}명</strong></p>' if reach_exited else '')
    unknown_note=f'<p class="r-result-basis">후속 경로 미확인 {unconfirmed:,}명: 완료와 이탈로 분류하지 않은 기록</p>' if unconfirmed else ''
    flow = []
    for row in model["steps"]:
        share = row["count"] / n
        width = max(0, min(100, share * 100))
        bar = f'<div class="r-bar" style="width:{width:.4f}%" aria-hidden="true"></div>' if row["count"] else ''
        flow.append(f'<div class="r-flow-row"><div class="r-label"><span>{e(row["name"])}</span>'
                    f'<b>{row["count"]:,}명 <span class="r-sub">{ratio(share)}</span></b></div>{bar}</div>')
    outcomes = ''.join(f'<div class="r-outcome"><span>{e(row["name"])}</span><b>{row["count"]:,}명</b></div>'
                       for row in model["outcomes"] if row["count"])
    priorities = []
    for row in model["locations"][:3]:
        reasons = ", ".join(f'{x["name"]} {x["count"]:,}명' for x in row["reasons"])
        priorities.append(f'<section class="r-priority"><div><p class="r-sub">{e(row["position"])}</p>'
                          f'<h3 title="{e(row.get("full") or row["name"])}">{e(row["name"])}</h3></div><div><p class="r-count">{row["count"]:,}명</p>'
                          f'<p class="r-sub">전체 선택 집단의 {ratio(row["rate"])}</p></div>'
                          f'<div class="r-detail"><div><small>모델에 기록된 종료 구분</small><p>{e(reasons)}</p></div>'
                          f'<div><small>다음 비교에서 확인할 항목</small><p>{e(row["action"])}</p></div></div></section>')
    if not priorities:
        priorities.append('<p class="r-empty">선택 집단에서 미완료 종료 기록 없음</p>')
    after_note = f"<p class=\"r-sub\">완료 전 종료: 버튼 클릭 전 {model['before_click']:,}명, 클릭 후 {model['after_click']:,}명</p>"
    if nocta:
        # 참여 버튼이 없는 실행: 아래쪽도 맨 위와 같은 말로. 방문 인원만 남기고 종료 상태·구간은 나누지 않음
        from pipo.report.presentation import NO_CTA_SPLIT
        flow = flow[:1]
        outcomes = f'<p class="r-sub">{e(NO_CTA_SPLIT)}</p>'
        after_note = ''
        priorities = [f'<p class="r-empty">{e(NO_CTA_SPLIT)}</p>']
    small_note = '<p class="r-sub">30명 미만 집단: 비율 순위의 일반화 주의, 개별 기록 확인 권장</p>' if model["small"] else ''
    condition_rows = [("페이지 기록", model["page"]), ("난수 재현 번호", model["seed"]),
                      ("분석 기록 식별자", model["run_id"]),
                      ("직접 확인한 사실", (f'{model["confirmed_facts"]}개' if model.get("confirmed_facts") else "없음")
                       + ("" if model.get("confirmed_answers") is not None else " (답 기록 없음)")),
                      ("임시 설정 항목", ", ".join(model["placeholder_keys"]) or "해당 없음"),
                      ("미채점 성향", ", ".join(model["unscored"]) or "해당 없음")]
    conditions = ''.join(f'<p><b>{e(label)}</b>: {e(value)}</p>' for label, value in condition_rows)
    warnings = ''.join(f'<p>{e(w)}</p>' for w in model["warnings"])
    return f'''<article class="pipo-report" aria-label="페이지 분석 리포트">
      <header><div class="r-brand"><b>PIPO</b><span>프로모션 페이지 사전 점검</span></div>
      <h1>페이지 분석 리포트</h1>
      <p class="r-sub" style="margin-top:10px">대상 페이지: {e(model.get('title') or '입력 페이지')}</p>
      <div class="r-context"><span>주제<b>{e(model['topic'])}</b></span><span>타깃<b>{e(model['age'])}</b></span>
      <span>선택 집단<b>{e(model['group'])}</b></span><span>분석 기록<b>{n:,}명 / 전체 {model['total']:,}명</b></span></div>
      {nocta_block}<div class="r-notice">{notice}</div>{facts_note}</header>
      {chapter('전체 결과','전환율과 완료 전 이탈을 확인합니다. 아래 사유와 위치는 종료 기록 기준입니다.')}
      <section class="r-summary r-results" aria-label="핵심 결과">
      <div><h2>{e(model.get("completion_label", "참여 완료"))}율</h2>{rate_html}</div>
      <div><h2>완료 전 이탈</h2>{exit_html}</div>
      {unknown_note}
      {exit_breakdown}
      <p class="r-result-basis">{basis}</p></section>
      <section class="r-exit-location"><h3>{location_title}</h3><p class="r-location-name">{conclusion}</p><p>{finding}</p><p class="r-sub">{context}</p>{extra}<p class="r-sub">{location_note}</p></section>
      {small_note}
      <section class="r-section"><h2>참여 과정에서 남은 인원</h2>
      <p class="r-sub">모든 비율의 분모: 선택 집단 {n:,}명. 막대 길이: 해당 단계 도달 인원</p>
      <div class="r-cols"><div>{''.join(flow)}</div><div><h3>분석 종료 시점의 상태</h3>{outcomes}
      {after_note}</div></div></section>
      <section class="r-section"><h2>미완료 종료가 많은 구간</h2>
      <p class="r-sub">종료 위치 기준 상위 3개. 종료 위치와 실제 원인은 별도 검증 대상</p>
      {''.join(priorities)}</section>
      <footer class="r-foot"><p>해석 범위: 설정한 가상 집단의 모의 행동 기록. 실제 사람의 성향 측정이나 전환율 예측에 대한 근거 제외</p>
      <p>활용 범위: 이탈 구간과 행동 양상을 점검하는 참고 자료. 실제 개선 효과는 실제 이용 기록으로 확인 필요</p>
      <p>단일 실행 결과: 난수에 따른 변동 범위와 표본 수렴 여부 미확인</p>
      <details style="margin-top:16px"><summary>계산 조건 및 기록</summary>{conditions}{warnings}</details></footer></article>'''


def render_document(model):
    return ('<!doctype html><html lang="ko"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>PIPO 페이지 분석 리포트</title><style>' + CSS +
            'body{margin:0;padding:28px;max-width:1120px;margin-inline:auto;background:#f8f9f5;}'
            '@media(prefers-color-scheme:dark){body{background:#171717;}}'
            '@media(max-width:767px){body{padding:18px;}}'
            '@media print{body{padding:0;background:#ffffff;}}'
            '</style></head><body>' + render_report(model) + '</body></html>')
