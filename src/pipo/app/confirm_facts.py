"""사실 확인 화면: 페이지에서 자동으로 읽지 못한 사실을 사람이 답한다.

질문과 답 -> 사실 변환은 fact_questions(순수 계산)에 있고, 이 파일은 화면만 그린다.
답은 업로드 폴더의 _bibo/pending.json에 계속 저장해, 뒤로 가거나 새로 고쳐도 남는다.
분석을 시작하면 답을 _bibo/answers.json에 남겨, 같은 페이지를 다시 올렸을 때 미리 채운다 (요소 id와 답만, 페이지 본문은 넣지 않음).
"""
import json
from pathlib import Path

import streamlit as st

from pipo.app import fact_questions as Q
from pipo.app.analysis_input import TOPICS, load_pending, save_answers, save_pending, state_folder, stored_files

PREFIX = 'cf:'


@st.cache_resource(show_spinner=False, max_entries=2)
def _facts(path, mtime):
    return json.loads(Path(path).read_text(encoding='utf-8'))


@st.cache_data(show_spinner=False, max_entries=8)
def _prepared(path, mtime, picks=(), drops=()):
    """질문, 묻지 못하는 항목, 자동으로 읽은 내용 (캡처가 든 큰 요소 사실을 매번 다시 계산하지 않게).
    picks: 사람이 고른 참여 버튼. 고르면 그 버튼을 참여 버튼으로 둔 사실에서 나머지 질문이 나온다."""
    from pipo.page import load_rulebook
    from pipo.paths import config_path
    from pipo.pipeline import DEFAULT_CONFIG
    facts = _facts(path, mtime)
    rules = load_rulebook(config_path(DEFAULT_CONFIG['rulebook']))
    qs = Q.all_questions(facts, rules, picks, drops)
    picked = Q.with_cta(facts, picks, drops)
    return qs, Q.unaskable(picked, rules, qs), Q.auto_read(picked)


def current(db):
    """진행 중인 사실 확인 상태. 세션에 없으면 주소의 confirm 값으로 디스크에서 되살림 (새로 고침)."""
    state = st.session_state.get('confirm')
    if state:
        return state
    digest = st.query_params.get('confirm')
    if not digest:
        return None
    try:
        state = load_pending(db, digest)
    except ValueError:
        state = None
    if state:
        st.session_state['confirm'] = state
    else:
        st.query_params.clear()
    return state


def _choice(key, label, options, saved, help=None, horizontal=True):
    """기본값이 "모르겠어요"인 선택. 반환 = 고른 값."""
    values = [Q.UNKNOWN] + [v for v, _ in options]
    names = {Q.UNKNOWN: Q.UNKNOWN_LABEL, **dict(options)}
    wkey = PREFIX + key
    if wkey not in st.session_state:
        st.session_state[wkey] = saved.get(key) if saved.get(key) in values else Q.UNKNOWN
    return st.radio(label, values, format_func=names.get, key=wkey, help=help, horizontal=horizontal)


def _number(key, label, saved, step=1, min_value=0):
    wkey = PREFIX + key
    if wkey not in st.session_state:
        value = saved.get(key)
        st.session_state[wkey] = int(value) if isinstance(value, (int, float)) and value >= min_value else min_value
    return int(st.number_input(label, min_value=min_value, step=step, key=wkey))


def _item_note(it):
    """칸 이름 옆에 붙이는 종류·개인정보 분류·선택지."""
    bits = [x for x in (it.get('control'), it.get('category')) if x]
    if it.get('options'):
        bits.append('선택지: ' + ' / '.join(it['options']))
    return f" ({', '.join(bits)})" if bits else ''


def _ask_fields(q, saved):
    """입력 칸: 단계별 묶음. 묶음마다 한 번에 고르고, '하나씩 고르기'일 때만 칸별 선택을 펼친다."""
    out = {}
    st.markdown(f"**{q['label']}**")
    st.caption(q['help'])
    for g in q['groups']:
        items = g['items']
        with st.container(key=f"confirm_group_{g['id'].replace(':', '_')}", border=True):
            st.markdown(f"**{g['label']}** 칸 {len(items)}개")
            for it in items:
                if it.get('top'):
                    # 개인정보 분류가 가장 높은 칸은 묶음 안에서도 눈에 띄게
                    st.markdown(f":orange-badge[민감한 개인정보] **{it['label']}**{_item_note(it)}")
            rest = [it['label'] + _item_note(it) for it in items if not it.get('top')]
            if rest:
                st.caption(', '.join(rest))
            mode = out[g['id']] = _choice(g['id'], '이 단계의 칸', q['group_options'], saved)
            if mode == 'each':
                for it in items:
                    out[it['id']] = _choice(it['id'], it['label'] + _item_note(it), q['options'], saved)
    return out


def _ask_context(q, saved):
    """버튼 이동: 한 번에 고르는 선택이 먼저, 버튼별 선택은 접어 둔다."""
    out = {}
    st.markdown(f"**{q['label']}**")
    st.caption(q['help'])
    wkey = PREFIX + Q.CONTEXT_ALL
    if wkey not in st.session_state:
        st.session_state[wkey] = saved.get(Q.CONTEXT_ALL) == 'same_tab'
    out[Q.CONTEXT_ALL] = 'same_tab' if st.checkbox(f"아래 버튼 {len(q['items'])}개 전부 같은 화면에서 이어집니다", key=wkey) else Q.UNKNOWN
    with st.expander(f"버튼별로 고르기 ({len(q['items'])}개)"):
        st.caption('여기서 고른 답이 위의 한 번에 고른 답보다 먼저 적용됩니다.')
        for it in q['items']:
            out[it['id']] = _choice(it['id'], f"{it['label']} ({it['where']})", q['options'], saved)
    st.caption(q['note'])
    return out


@st.cache_data(show_spinner=False, max_entries=4)
def _shots(path, mtime, ids):
    """참여 버튼 목록의 작은 캡처: 요소 둘레를 포함하고 그 요소에 테두리를 그린 그림 (context_shot). element_id -> PNG."""
    from pipo.app.context_shot import context_shots
    return context_shots(_facts(path, mtime), ids)


def _shot(col, it, shots):
    """목록 한 줄의 캡처. 둘레를 포함한 그림이 없으면(그 장의 전체 캡처가 없음) 요소만 오린 그림."""
    import base64
    image = it.get('capture') or ''
    if it['element_id'] in shots:
        col.image(shots[it['element_id']], width='stretch')
    elif image.startswith('data:image/png;base64,'):
        col.image(base64.b64decode(image.split(',', 1)[1]), width='stretch')
    else:
        col.caption('캡처 없음')


CAND_SHOWN = 6     # 한 장에서 처음에 보여 주는 후보 수. 넘는 것은 "더 보기"로 접음 (화면 정리용 값, 계산과 무관)


def _row(it, shots, on, disabled=False):
    """목록 한 줄: 작은 캡처(둘레 포함, 그 요소에 테두리), 글자, 몇 번째 장·자리, 켜고 끄는 "참여 버튼" 스위치. 반환 = 켜져 있는가.
    찾은 참여 버튼은 켜진 채, 후보는 꺼진 채로 시작한다."""
    found = it['id'].startswith('notcta:')
    with st.container(key=f"confirm_{'found' if found else 'cta'}_{it['element_id']}", border=True):
        shot, pick = st.columns([1, 2.4], gap='medium', vertical_alignment='center')
        _shot(shot, it, shots)
        pick.markdown(f"**{it['label']}**")
        pick.caption(it['where'])
        if it.get('group') and it['group'].get('labels'):
            pick.caption('안에 든 것: ' + ' / '.join(it['group']['labels']))
        wkey = PREFIX + 'on:' + it['element_id']
        if wkey not in st.session_state:
            st.session_state[wkey] = on
        return bool(pick.toggle('참여 버튼', key=wkey, disabled=disabled))


CTA_FIRST = '참여 버튼이 맞아야 결과가 맞습니다. 아래 목록을 먼저 확인해 주세요.'


def _ask_buttons(kq, cq, saved, shots, facts=None):
    """참여 버튼 확인: 찾은 참여 버튼(켜진 채)과 후보(꺼진 채)를 목록 하나로, 항상 펼친 채 맨 위에.
    장별로 나누고 장 안에서는 페이지에 나오는 순서대로(찾은 것과 후보를 섞어) 보여 준다. 한 장의 후보가 많으면 "더 보기"로 접되 찾은 것은 접지 않는다.
    답의 형식은 그대로다: 찾은 것을 끄면 `notcta:<id>`, 후보를 켜면 `cta:<id>` (패치의 not_cta_elements, cta_elements)."""
    out = {}
    found = (kq or {}).get('items') or []
    cands = (cq or {}).get('items') or []
    missing = cq is not None and not cq.get('found')        # 첫 페이지에 참여 버튼을 못 찾음: 펼쳐서 보여 줌

    def on(it):
        """지금 켜져 있는가 (화면에서 바꾼 값이 있으면 그것, 없으면 저장된 답)."""
        base = saved.get(it['id']) is not True if it['id'].startswith('notcta:') else saved.get(it['id']) is True
        return bool(st.session_state.get(PREFIX + 'on:' + it['element_id'], base))

    with st.expander(Q.cta_title(kq, cq), expanded=True):
        st.markdown(f'**{CTA_FIRST}**')
        if facts is not None:
            # 틀렸을 가능성이 높을 때 알림 (잰 자리로만 정함, 막지 않음). 지금 켜고 끈 상태를 반영
            from pipo.report.presentation import cta_low_note
            low = cta_low_note(facts, [it['element_id'] for it in cands if on(it)], [it['element_id'] for it in found if not on(it)])
            if low:
                st.warning(low)
        if missing:
            st.markdown(f"**{cq['label']}**")
        if missing and not cands:
            st.caption('분석은 진행할 수 있지만 참여 완료는 계산할 수 없습니다. 리포트 맨 위에 그 사실이 표시됩니다.')
        else:
            st.caption('페이지에서 참여 버튼으로 읽은 것은 켜져 있고, 후보는 꺼져 있습니다. 참여와 상관없는 버튼(화면 안에서 내용만 넘기는 화살표 등)은 끄고, '
                       '누르면 참여(신청, 응모, 쿠폰 받기 등)가 시작되는 후보는 켜 주세요. 꺼 둔 것은 누르는 행동을 계산하지 않습니다.')
        none = False
        if missing and cands:
            nkey = PREFIX + Q.CTA_NONE
            if nkey not in st.session_state:
                st.session_state[nkey] = saved.get(Q.CTA_NONE) is True
            none = bool(st.session_state[nkey])
        pages = sorted({it['page'] for it in found + cands})
        for page in pages:
            mine = [it for it in cands if it['page'] == page]
            if len(pages) > 1:
                st.markdown(f"**{page}번째 장** (찾은 것 {sum(it['page'] == page for it in found)}개, 후보 {len(mine)}개)")
            # 후보는 처음에 앞의 CAND_SHOWN개와 이미 켠 것만. 나머지는 "더 보기"를 눌러야 보임 (접힌 것은 꺼진 것). 찾은 것은 접지 않음
            first = [it for i, it in enumerate(mine) if i < CAND_SHOWN or on(it)]
            rest = [it for it in mine if it not in first]
            more = bool(rest) and bool(st.session_state.get(f'confirm_more_{page}'))
            # 찾은 것과 후보를 섞어 페이지에 나오는 순서대로 (화면에 고정된 것 먼저, 그다음 위에서 아래)
            rows = [it for it in found if it['page'] == page] + first + (rest if more else [])
            for it in sorted(rows, key=lambda it: it.get('order') or [2, 0.0, 0.0]):
                if it['id'].startswith('notcta:'):
                    out[it['id']] = not _row(it, shots, on(it))
                else:
                    out[it['id']] = _row(it, shots, on(it) if it in first else False, disabled=none)
            if rest:
                st.checkbox(f'후보 {len(rest)}개 더 보기', key=f'confirm_more_{page}')
                if not more:
                    out.update({it['id']: False for it in rest})
        if missing and cands:
            out[Q.CTA_NONE] = bool(st.checkbox(Q.CTA_NONE_LABEL, key=PREFIX + Q.CTA_NONE))
            if out[Q.CTA_NONE]:
                st.caption('참여 버튼이 없는 것으로 두고 분석합니다. 참여 완료는 계산할 수 없고, 리포트 맨 위에 그 사실이 표시됩니다.')
            elif not Q.cta_picks(cq, out):
                st.caption('고르지 않고 분석하면 참여 완료를 계산할 수 없습니다.')
        off = sum(bool(out.get(it['id'])) for it in found)
        picked = len(Q.cta_picks(cq, out))
        if off and off == len(found) and not picked:
            st.caption('찾은 참여 버튼을 모두 껐습니다. 첫 페이지에 참여 버튼이 남지 않으면 참여 완료를 계산할 수 없습니다.')
        elif off:
            st.caption(f'끈 버튼 {off}개는 누르는 행동을 계산하지 않고, 그 버튼에 대한 질문도 묻지 않습니다.')
        if picked:
            st.caption(f'켠 후보 {picked}개는 참여 버튼으로 계산합니다. 그 버튼에 대한 질문이 아래에 이어집니다.')
            if any(it.get('group') for it in cands if out.get(it['id'])):
                st.caption('반복되는 묶음은 버튼 하나로 계산합니다. 묶음 안의 버튼 하나하나는 재지 않아, 버튼 크기·위치·글자 크기·색 대비는 확인되지 않은 것으로 둡니다.')
    for step in Q.emptied_steps(kq, out, cq):
        # 분석은 막지 않음: 엔진은 버튼이 없는 단계도 순서대로 지나가고(멈추지 않음), 그 단계의 버튼 누르기 판정만 빠진다
        st.warning(f'{step}단계에 참여 버튼이 하나도 남지 않습니다. 분석은 그대로 진행되고, 그 단계는 버튼을 누르는 판정 없이 지나간 것으로 계산합니다.')
    return out


def _ask(q, saved):
    """질문 하나를 그리고 답을 dict로 돌려 줌."""
    out = {}
    kind = q['kind']
    if kind == 'fields':
        return _ask_fields(q, saved)
    if kind == 'context':
        return _ask_context(q, saved)
    a = out[q['id']] = _choice(q['id'], q['label'], q['options'], saved, help=q.get('help'))
    if kind == 'min_spend' and a == 'amount':
        out['min_spend_amount'] = _number('min_spend_amount', '최소 지출 금액 (원)', saved, step=10000)
    elif kind == 'tasks' and a == 'some':
        cols = st.columns(3)
        with cols[0]:
            out['tasks_simple'] = _number('tasks_simple', '간단한 일 (클릭, 객관식, 룰렛)', saved)
        with cols[1]:
            out['tasks_short_text'] = _number('tasks_short_text', '짧은 글쓰기, 공유', saved)
        with cols[2]:
            out['tasks_long_text'] = _number('tasks_long_text', '긴 글쓰기, 사진 올리기, 만들기', saved)
    elif kind == 'conditions' and a == 'confirmed':
        # 조건 수는 넣은 숫자 그대로. 페이지에서 찾은 문장은 읽기만 하는 참고 (답·답 파일에 문장을 넣지 않음)
        out['conditions_extra'] = _number('conditions_extra', '조건 수', saved)
        st.caption(q['help'])
    if kind == 'conditions' and q['candidates']:
        with st.expander(f"조건처럼 보이는 문장 {len(q['candidates'])}개 (참고)"):
            st.caption('페이지에서 자동으로 찾은 문장입니다. 읽기만 하는 참고이고, 조건이 아닌 문장이 섞여 있거나 빠진 조건이 있을 수 있습니다.')
            from html import escape
            st.html('<ul class="pipo-candidates">' + ''.join(f'<li>{escape(text)}</li>' for text in q['candidates']) + '</ul>')
    if kind == 'invite' and a == 'invite':
        out['invite_count'] = _number('invite_count', '초대해야 하는 친구 수 (명)', saved, min_value=1)
    return out


def _clear_widgets():
    for key in [k for k in st.session_state if isinstance(k, str) and k.startswith(PREFIX)]:
        st.session_state.pop(key, None)


def _replace_answers(state, answers):
    """답을 통째로 바꾸고(다시 답하기, 답 파일 올리기) 화면의 선택을 그 답으로 다시 그림."""
    state['answers'] = dict(answers)
    for key in ('restored_at', 'dropped', 'moved'):
        state.pop(key, None)
    save_pending(state)
    _clear_widgets()


def _upload(state, questions_for):
    """답 파일 올리기: facts_patch_v1 JSON -> 이 페이지의 답. 안 맞는 점은 화면에 말해 줌.
    questions_for(고른 참여 버튼) = 그 버튼을 반영한 질문 목록 (답 파일이 참여 버튼을 골랐으면 그 버튼의 질문까지 맞춰 봄)."""
    file = st.file_uploader('답 파일 올리기', type=['json'], key='confirm_upload',
                            help='다른 사람이 같은 페이지에서 내려받은 답 파일입니다. 올리면 지금 답을 그 파일의 답으로 바꿉니다.')
    if file is None:
        st.session_state.pop('confirm_upload_done', None)
        return
    data = file.getvalue()
    token = f'{file.name}:{len(data)}:{hash(data)}'
    if st.session_state.get('confirm_upload_done') == token:
        return
    st.session_state['confirm_upload_done'] = token
    from pipo.facts_patch import FactsPatchError
    try:
        doc = json.loads(data.decode('utf-8-sig'))
        wanted = [x for x in (doc.get('cta_elements') or [] if isinstance(doc, dict) else []) if isinstance(x, str)]
        unwanted = [x for x in (doc.get('not_cta_elements') or [] if isinstance(doc, dict) else []) if isinstance(x, str)]
        base = questions_for((), ())
        cq = next((q for q in base if q['kind'] == 'cta_pick'), None)
        kq = next((q for q in base if q['kind'] == 'cta_check'), None)
        ok = {it['element_id'] for it in (cq or {}).get('items') or []}
        found = {it['element_id'] for it in (kq or {}).get('items') or []}
        qs = questions_for(tuple(x for x in wanted if x in ok), tuple(x for x in unwanted if x in found))
        answers, problems, notes = Q.answers_from_patch(qs, doc)
    except (ValueError, FactsPatchError):
        st.session_state['confirm_upload_note'] = ('error', '답 파일을 읽지 못했습니다. 사실 확인 화면에서 내려받은 JSON 파일인지 확인해 주세요.', [])
        return
    if not answers:
        st.session_state['confirm_upload_note'] = ('error', '이 페이지에 맞는 답이 답 파일에 없어 불러오지 않았습니다.', problems)
        return
    _replace_answers(state, answers)
    done, total = Q.progress(qs, answers)
    st.session_state['confirm_upload_note'] = ('ok', ' '.join([f'답 파일에서 질문 {total}개 중 {done}개의 답을 불러왔습니다.'] + notes), problems)
    st.rerun()


def _leave(state):
    """입력 화면으로: 올린 파일·주제·타깃은 유지, 답은 디스크에 남아 있음."""
    st.session_state['analysis_draft'] = {'files': stored_files(state), 'topic': state['topic'], 'age': tuple(state['age']), 'confirm': True,
                                          'n': state.get('n'), 'seed_text': state.get('seed_text', '')}
    st.session_state['restore_analysis_draft'] = True
    st.session_state.pop('confirm', None)
    st.session_state.pop('error', None)
    st.session_state.pop('confirm_upload_note', None)
    _clear_widgets()
    st.query_params.clear()


def _start(state, patch_path):
    st.session_state.pop('error', None)
    st.session_state['analysis_job'] = {'stage': 'run', 'db': state['db'], 'topic': state['topic'], 'age': tuple(state['age']),
                                        'seed': state['seed'], 'n': state['n'], 'placeholders': state['placeholders'],
                                        'refs': state['refs'], 'facts_path': state['facts_path'], 'patch_path': patch_path}
    st.rerun()


def show(state):
    from pipo.app.upload_guide import age_label
    path = state['facts_path']
    mtime = Path(path).stat().st_mtime_ns
    cq = Q.cta_question(_facts(path, mtime))     # 참여 버튼 후보: 켠 버튼에 따라 나머지 질문이 정해짐 (참여 버튼을 찾은 페이지에서도 보임)
    kq = Q.cta_check_question(_facts(path, mtime))   # 찾은 참여 버튼 확인: "아님"으로 표시한 버튼은 나머지 질문에서 빠짐
    if not state.get('matched'):
        # 처음 열 때 한 번: 저장해 둔 답 가운데 지금 질문에 맞는 것만 남김 (질문 목록이 달라졌으면 나머지는 모르겠어요)
        migrated, state['moved'] = Q.migrate_answers(state.get('answers') or {})      # 옛 답: 체크한 조건 문장 -> 조건 수
        state['answers'], state['dropped'] = Q.match_answers(_prepared(path, mtime, Q.cta_picks(cq, migrated), Q.cta_drops(kq, migrated))[0], migrated)
        state['matched'] = True
        save_pending(state)
    saved = state.get('answers') or {}
    st.html('<div class="pipo-intro"><h1>사실 확인</h1><p>페이지에서 자동으로 읽지 못한 내용입니다. 아는 것만 답해 주세요.<br>'
            '모르는 항목은 그대로 두면 확인되지 않은 것으로 두고 계산합니다.</p></div>')
    progress = st.empty()
    from pipo.report.presentation import image_note, style_note
    partial = style_note(_facts(path, mtime))
    if partial:
        st.warning(partial)
    images = image_note(_facts(path, mtime))
    if images:
        st.info(images + ' 조건이나 혜택이 이미지 안에 있으면 직접 답해 주세요.')
    if state.get('moved'):
        st.info(f"전에 체크해 둔 조건 문장 {state['moved']}개는 조건 수에 더해 옮겼습니다. 이제 조건은 수만 넣습니다.")
    if state.get('restored_at'):
        with st.container(key='confirm_restored'):
            note = f"지난번에 답한 내용을 불러왔습니다 ({state['restored_at']})."
            if state.get('dropped'):
                note += f" 질문이 달라져 답 {state['dropped']}개는 불러오지 못했습니다. 그 질문은 '모르겠어요'로 두었습니다."
            st.info(note)
            st.button('처음부터 다시 답하기', key='confirm_reset', on_click=_replace_answers, args=(state, {}))
    elif state.get('dropped'):
        st.info(f"질문이 달라져 전에 답한 내용 {state['dropped']}개는 불러오지 못했습니다.")
    upload_note = st.session_state.get('confirm_upload_note')
    if upload_note:
        (st.success if upload_note[0] == 'ok' else st.error)(upload_note[1])
        for problem in upload_note[2][:12]:
            st.caption('이 페이지와 맞지 않음: ' + problem)
    if st.session_state.get('error'):
        st.error(st.session_state['error'])
    answers = {}
    with st.container(key='confirm_workspace'):
        st.caption(f"파일 {len(state.get('raw') or state['refs'])}개, 주제 {TOPICS.get(state['topic'], state['topic'])}, 타깃 {age_label(state['age'])}")
        if cq or kq:
            with st.container(key='confirm_q_cta'):
                ids = tuple(it['element_id'] for q in (kq, cq) if q for it in q['items'])
                answers.update(_ask_buttons(kq, cq, saved, _shots(path, mtime, ids), _facts(path, mtime)))
        qs, unaskable, auto = _prepared(path, mtime, Q.cta_picks(cq, answers), Q.cta_drops(kq, answers))
        if not [q for q in qs if q['kind'] not in ('cta_check', 'cta_pick') or (q['kind'] == 'cta_pick' and not q.get('found'))]:
            st.info('직접 확인할 항목이 없습니다. 바로 분석을 시작할 수 있습니다.')
        for i, q in enumerate(qs):
            if q['kind'] in ('cta_pick', 'cta_check'):
                continue
            if i:
                st.divider()
            with st.container(key=f"confirm_q_{q['id']}"):
                answers.update(_ask(q, saved))
        if unaskable:
            st.divider()
            st.markdown('**자동으로도, 직접 입력으로도 확인하지 못한 항목**')
            st.caption(', '.join(unaskable))
            from pipo.report.presentation import disabled_note
            off = disabled_note(_facts(path, mtime))
            if off:
                st.caption(off)
            st.caption('이 항목은 확인되지 않은 것으로 두고 계산합니다.')
    if answers != saved:
        state['answers'] = answers
        save_pending(state)
    done, total = Q.progress(qs, answers)
    if total:
        progress.markdown(f'**질문 {total}개 중 {done}개 답함**')
    if qs:
        with st.expander('답 내려받기와 올리기'):
            st.caption('같은 페이지를 분석하는 사람끼리 답을 주고받을 수 있습니다. 파일에는 요소 이름과 답만 들어갑니다.')
            try:
                shared = Q.build_patch(qs, answers) if done else None
            except Q.AnswerError:
                shared = None
            st.download_button('답 내려받기', json.dumps(shared, ensure_ascii=False, indent=1) if shared else '',
                               file_name=f"pipo-answers-{state['digest'][:8]}.json", mime='application/json',
                               disabled=shared is None, key='confirm_download',
                               help='답한 내용이 있을 때 내려받을 수 있습니다.')
            _upload(state, lambda picks, drops: _prepared(path, mtime, tuple(picks), tuple(drops))[0])
    with st.expander('자동으로 읽은 내용'):
        st.caption('페이지에서 자동으로 읽은 값입니다. 여기서는 고칠 수 없습니다.')
        st.dataframe([{'항목': k, '읽은 값': v} for k, v in auto], hide_index=True, width='stretch')
    back, skip, go = st.columns([1, 1.2, 1.4], gap='medium')
    back.button('입력으로 돌아가기', width='stretch', key='confirm_back', on_click=_leave, args=(state,))
    if skip.button('확인 없이 바로 분석', width='stretch', key='confirm_skip'):
        _start(state, None)
    if go.button('답한 내용으로 분석', type='primary', width='stretch', key='confirm_go'):
        try:
            patch = Q.build_patch(qs, answers, record=True)
            n, errors = Q.check_patch(_facts(path, mtime), patch, qs)
        except Q.AnswerError as exc:
            patch, n, errors = None, 0, [str(exc)]
        if errors:
            for message in errors:
                st.error(message)
            return
        patch_path = None
        if patch is not None:
            patch_path = state_folder(state['db'], state['digest']) / f"facts_patch_{state['seed']}.json"
            patch_path.write_text(json.dumps(patch, ensure_ascii=False, indent=1), encoding='utf-8')
            patch_path = str(patch_path)
            save_answers(state['db'], state['digest'], answers, _facts(path, mtime))   # 같은 페이지를 다시 올리면 미리 채움
        _start(state, patch_path)
    st.html('<p class="pipo-app-note">가상 사용자의 모의 행동을 분석합니다. 실제 방문자의 반응과 다를 수 있습니다.</p>')
