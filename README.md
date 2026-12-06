# PIPO

PIPO는 프로모션 페이지를 배포하기 전에 한국인 페르소나 봇 집단이 그 페이지를 지나가게 하는 도구다. 봇이 어느 요소에서 왜 이탈하는지를 요소 목록 위에 보여 준다.

**상태:** 초기 개발 단계 (0.1.0.dev0). 공개SW프로젝트 수업 6팀 프로젝트. 엔진 숫자 상당수가 아직 정하지 않은 설계 가정이고, 봇 집단 파일은 배포하지 않고 쓰는 사람이 원본 데이터를 받아 만든다(아래 데이터 출처).

## 무엇을 하고 무엇을 하지 않나

- 하는 것: HTML·주제·타깃으로 **페이지 하나의 이탈·전환·행동 흐름을 분석**한다. 실행마다 새로운 표본과 난수 조건으로 계산한다
- 하지 않는 것: **실제 전환율 예측이 아니다.** 봇의 성향은 페르소나 서술로 추정한 설정값이고, 실제 사람의 성향을 측정한 값이 아니다. 실제 사용자 실험(A/B 테스트)을 대신하지 않는다
- 판단 방식: 이탈·클릭 판단은 규칙표와 확률 계산만 쓴다. LLM은 페이지 요소의 사실(문구, 위치, 종류)을 뽑는 데에만 쓰고 점수를 매기지 않는다

왜 시뮬레이션인가: 배포 전에는 실제 방문자가 없다. 그래서 가상 사용자의 행동 기록으로 이탈 구간과 집단별 양상을 먼저 점검한다.

## 빠른 시작

Python 3.11 이상이 필요하다. 맥 명령, 페이지 저장법, 자주 막히는 곳은 [docs/INSTALL.md](docs/INSTALL.md)에 있다.

```powershell
git clone https://github.com/haxxn02/SW_BIBO
cd SW_BIBO
git checkout dev
python -m venv .venv
.venv\Scripts\activate
python -m pip install -e ".[app,test,pool]"
python -m playwright install chromium
python -m pipo setup --source <받아 둔 Extended판 원본 경로>
python -m pipo app
```

봇 집단 파일은 저장소에도 Release에도 없다. 쓰는 사람이 원본 데이터(Nemotron-Personas-Korea Extended판)를 직접 받아 `setup --source`로 만든다(아래 데이터 출처, 순서는 `docs/INSTALL.md`). `setup`은 DB를 만들고, 원본에서 봇 파일을 만들어 넣고, Chromium이 있는지 확인한다. 이미 만든 봇 파일이 있으면 `python -m pipo setup --pool <봇 parquet 경로>`로 넣는다. 여러 번 돌려도 된다. 무엇이 빠졌는지는 `python -m pipo doctor`로 본다.

브라우저 화면: `python -m pipo app`. HTML·주제·타깃 연령을 입력하면 페이지를 읽고, 자동으로 읽지 못한 항목을 묻는 사실 확인 화면을 거쳐(끌 수 있음) 실제 DOM 캡처와 모의 행동 로그를 보여 준다. 입력 화면은 업로드·대상 설정·분석 시작으로 구성하며, 이탈 구간·행동 경로·연령·성향별 차이를 확인할 수 있다. 하단에서 현재 결과를 HTML로 내려받는다. 이전 리포트 첨부·전후 비교·재분석용 데이터 내보내기는 제공하지 않는다.

HTML 추출 범위: 정적 DOM과 실제 PNG 캡처. HTML과 리소스 폴더는 ZIP 하나로 올릴 수 있다. CSS 누락은 잘못된 화면 분석을 막기 위해 중단한다. 페이지를 읽을 때 외부 주소로 나가는 요청은 기본으로 전부 막는다. 스크립트 실행·로그인 상태·URL 자동 방문·이미지 내부 OCR은 지원하지 않는다.

## 데이터 출처와 라이선스

봇 집단은 NVIDIA Nemotron-Personas-Korea의 합성 페르소나(19세 이상)를 규칙으로 채점해 만든다. 이 데이터셋은 두 판이 있고, PIPO는 **Extended판이 필요하다.** 성향 축 T1~T7의 채점에 쓰는 성격 점수가 Extended판에만 있다.

| | 기본판 | Extended판 |
|---|---|---|
| 받는 곳 | Hugging Face (`nvidia/Nemotron-Personas-Korea`) | NVIDIA NGC |
| 라이선스 | CC BY 4.0 | NVIDIA Dataset License Agreement |
| 성격 점수(개방성, 성실성, 외향성, 우호성, 신경성) | 없음 | 있음 |
| PIPO에서 | 쓸 수 없음 | 필요 |

- **봇 집단 파일은 배포하지 않는다.** 저장소에도 Release에도 없다. Extended판의 파생물을 다시 배포해도 되는지 확인되지 않았기 때문이다. 쓰는 사람이 Extended판을 직접 받고(라이선스 동의도 본인이) `python -m pipo setup --source <원본 경로>`로 만든다. 순서는 `docs/INSTALL.md`
- 만든 봇 집단 파일은 Extended판의 파생물이며 NVIDIA Dataset License Agreement를 따른다. 재배포 가능 여부는 각자 확인한다. 같은 문구가 파일 옆 manifest의 `license.notice`에 들어간다
- 봇 집단 파일의 내용: 채점 규칙(봇 메타데이터 명세서 v0.9, `tools/segment_analysis/`)으로 100만 명 전체를 채점한 결과다. 열은 나이, 성별, 시도, 직업·소득 등 신상 구간, 성향 단계(T1~T7), 주제 관심도 14개뿐이다. 서술 원문, 이름·주소, 근거 문장, 성격 점수 원값은 넣지 않는다 (형식: `schemas/bot_pool_v1.md`). 성향 단계는 서술로 추정한 설정값이고 실제 사람의 성향을 잰 값이 아니다
- **코드 라이선스와 데이터 라이선스는 따로다.** 코드 라이선스는 정하는 중이다. 정해져도 코드에만 적용되고, 원본 데이터와 거기서 만든 봇 집단 파일은 위 데이터 라이선스를 따른다

인용 (데이터셋 카드의 형식. 저자 목록은 카드에서 그대로 옮긴다):

```
@software{nvidia/Nemotron-Personas-Korea,
  author = {<데이터셋 카드의 저자 목록 12명을 그대로 옮긴다>},
  title = {Nemotron-Personas-Korea: Synthetic Personas Aligned to Real-World Distributions for Korea},
  month = {April},
  year = {2026},
  url = {https://huggingface.co/datasets/nvidia/Nemotron-Personas-Korea}
}
```

## 한계

- 실제 전환율 예측이 아니다. 설정한 가상 집단의 모의 행동을 점검하는 참고 자료다
- 엔진 숫자 상당수가 설계 가정이고, 정하지 않은 값은 `status: TBD`로 둔다. `--placeholders` 없이 돌리면 TBD가 남아 있다는 이유로 실행을 거부한다
- 봇 집단 v0.9는 성향 축 T1~T7과 주제 관심도 14개가 모두 채점돼 있다. 14개 밖의 주제를 주면 관심도 없이 계산하고 결과에 경고로 표시한다. 엔진은 요소의 사실을 24개 슬롯으로 읽어 계산한다
- 엔진은 이미지로 점수를 매기지 않는다. 리포트에는 DOM 사실과 같은 페이지 버전의 전체·요소 캡처를 표시한다. 캡처 없는 과거 기록은 미확보로 표시한다.

## 폴더

| 폴더 | 내용 |
|---|---|
| `src/pipo/` | 패키지: 계약(`contracts.py`), 파이프라인, 엔진(`engine/`), 봇 추출, 저장 계층(`store/`, DuckDB), 리포트, 화면(`app/`), CLI |
| `schemas/` | 요소 사실 스키마 `page_facts_v1.json`, 봇 집단 파일 형식 `bot_pool_v1.md` |
| `config/` | 엔진 파라미터(설계 가정, TBD 표시), 추출 설정, 요소 등급 규칙표 |
| `fixtures/` | 하네스 정답지: 얼굴 인증 가입 페이지(실제 페이지 사실), `synthetic/` 합성 7장(작동 시험용) |
| `testpages/synthetic/` | 합성 프로모션 페이지 7장 (가상 브랜드) |
| `tests/` | pytest |
| `docs/` | 설치·배포 문서, `design/` 설계 문서(통합 구현계획, 엔진 계산 명세, 페이지 구조화 업무 분담서, 아키텍처) |
| `tools/segment_analysis/` | 세그먼트 분석 도구 |
