# SW_BIBO 작업 안내 (Claude Code용)

공개SW프로젝트 6팀 PIPO. 프로모션 페이지를 배포 전에 한국인 페르소나 봇 집단이 지나가게 해서 어디서 왜 이탈하는지 요소 목록 위에 보여 주는 도구.

## 브랜치
- 작업은 `dev` 브랜치에서 한다. `main`은 팀에 보이는 브랜치라 직접 커밋하지 않고, 요청이 있을 때 `dev` → `main` PR로 합친다
- 작업 전 `git branch --show-current`가 `dev`인지 확인. 아니면 `git checkout dev`

## 시작할 때 읽을 것
1. `README.md` — 무엇을 하고 하지 않나, 폴더
2. `docs/design/통합_구현계획.md` — 시스템 형태, DB, 단계, 서브에이전트 분업
3. 필요할 때: `docs/design/설계_빈칸과_엔진계산.md`(엔진 계산), `docs/design/페이지구조화_업무분담.md`(하네스 계약), `schemas/`
4. 작성자 기기에는 개인 진행 기록이 `../dgu-3-1/공개sw프로젝트/BIBO/PROGRESS.md`에 있음 (있으면 먼저 읽고, 의미 있는 작업 뒤 갱신)

## 원칙
- 판단·점수는 규칙표와 확률 계산만. LLM·하네스는 페이지 요소의 **사실**만 뽑음
- 엔진 숫자는 설계 가정. 빈칸은 숫자로 몰래 채우지 않고 `status: TBD`
- "실제 전환율 예측", "성향 측정"이라고 쓰지 않음 → "가상 집단의 모의 행동 사전 점검", "서술로 추정한 설정값"
- 엔진은 DB·네트워크·LLM을 import하지 않는 순수 계산. 같은 seed면 결과 바이트 동일
- 엔진 판단은 DOM 사실·규칙만 사용. 2026-12-01 사용자 승인: 리포트에 같은 페이지 버전의 실제 캡처 표시, 이미지로 점수 판단하지 않음

## 작업 규칙
- Python은 `python -I -X utf8`. 개발 설치: `python -m pip install -e ".[app,test]"`
- 처음 준비: `python -m pipo setup --pool <봇 parquet 경로>` (DB 만들기 + 봇 넣기 + Chromium 확인, 여러 번 돌려도 됨). 점검: `python -m pipo doctor`. 화면: `python -m pipo app`. 순서는 `docs/INSTALL.md`
- 테스트: `python -I -X utf8 -m pytest -q` (상식 검사 포함, 봇 2,000명, 약 1분)
  - 상식 검사 끄기: `python -I -X utf8 -m pytest -q -m "not sanity"` (약 22초)
  - 상식 검사 전체(봇 1만 명, 약 3분 25초): PowerShell `$env:PIPO_SANITY_BOTS = "10000"; python -I -X utf8 -m pytest -q` (끝나면 `Remove-Item Env:PIPO_SANITY_BOTS`), bash `PIPO_SANITY_BOTS=10000 python -I -X utf8 -m pytest -q`
  - 상식 검사 = `tests/test_sanity_24slots.py`(마커 `sanity`). 엔진 식·숫자를 바꿨거나 병합 전이면 1만 명으로 돌림
- `data/`(봇 집단 파일, DB, 세그먼트 표본 `data/segment/`), `.env`, 키 파일은 git에 넣지 않음. Nemotron 다운로드는 파일명·크기를 사용자에게 확인한 뒤
- 서브에이전트 정의: `.claude/agents/`. 화면 확인: `.claude/launch.json`의 `pipo-app`

## 현재 앱 범위 (2026-12-03 사용자 확정)
- 새 분석만 제공. 이전 리포트 첨부·기존 비교 분석·새 검증 집단 자동 비교를 다시 추가하지 않음.
- 리포트는 단일 실행의 캡처·이탈·경로·집단별 양상과 열람용 HTML 다운로드. 비교용 데이터 내보내기 없음.
- 검정·라임 리포트 디자인 유지. 입력·진행·오류 화면은 친숙한 작업 화면으로 정리.
