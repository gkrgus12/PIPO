# 세그먼트 채점 도구 (봇 메타데이터)

Nemotron 페르소나 100만 명을 규칙으로 채점해 엔진이 읽는 봇 집단 파일을 만드는 코드다. 채점 규칙은 `docs/bot_metadata_spec.md`(봇 메타데이터 명세서 v0.9)에 있다.

- 만드는 값: 신상 구간(연령대, 직업군 등), 성향 축 T1~T7(1~5단계), 주제 관심도 INT 14개(1~5단계)
- 채점은 규칙표와 계산만 쓴다. LLM을 쓰지 않는다. 같은 입력이면 같은 결과가 나온다
- 이 값은 페르소나의 신상과 서술에서 추정한 설정값이다. 실제 사람의 성향을 측정한 값이 아니다

이 폴더는 패키지(`src/pipo/`)와 따로 돈다. 패키지를 import하지 않고, 저장소의 테스트(`tests/`)에도 포함되지 않는다. 패키지의 `pipo pool build`가 이 폴더의 스크립트를 불러 쓴다.

## v0.9에서 바뀐 것

T2, T3, T5, T7의 재료가 바뀌었다. T1, T4, T6, INT 14개는 v0.8과 같다.

| 축 | v0.9의 재료 |
|---|---|
| T2 정보 처리 깊이 | 학력 + 개방성 + 성실성 |
| T3 변화 수용도 | 개방성 + 0.6 × 외향성 |
| T5 충동성 | 낮은 성실성 + 신경성 + 외향성 (UPPS 충동성 모델) |
| T7 개인정보 우려 성향 | 학력 + 2 × 성실성 + 우호성. 신호 비중 0.2 |

- T7의 이름이 "개인정보 민감도"에서 "개인정보 우려 성향"으로 바뀌었다. 열 이름(`t7_privacy`, `T7`)은 그대로다
- 축끼리 상관이 생겼다. 같은 재료를 여러 축이 나눠 쓰기 때문이다. 스피어만 상관(단계값, 100만 건 전체)이 T4–T5 +0.525, T2–T3 +0.344, T3–T5 +0.258이다. v0.8은 최대 0.101이었다
- T7은 96%가 개인 난수다. T7로 봇을 나눠도 차이가 거의 나지 않는 것이 정상이다
- 봇 파일 형식은 v0.8과 같은 40열이다. 파일은 저장소에 넣지 않는다. 쓰는 사람이 원본을 받아 각자 만든다 (저장소 루트에서 `python -m pipo setup --source <원본 parquet>`, 이 폴더의 코드를 그대로 실행한다)

근거와 한계는 `docs/bot_metadata_spec.md`의 4.3, 4.4, 4.6, 4.8, 4.12절에 있다.

## 폴더

| 경로 | 내용 |
|---|---|
| `docs/bot_metadata_spec.md` | 채점 규칙 명세서. 규칙을 바꾸면 이 문서의 버전을 올린다 |
| `docs/t_axis_patch_notes.md` | 성향 축 T1~T7과 INT의 패치노트. 버전마다 무엇을 왜 바꿨는지와 근거 자료 (v0.1 ~ v0.9) |
| `mappings/` | 규칙 숫자와 표. 코드 안에는 숫자를 두지 않는다 |
| `src/` | 가공 코드 |
| `tests/` | pytest. 원본 데이터 없이 `mappings/`만으로 돈다 |
| `sample.py`, `coverage2.py` | 이전에 쓴 표본 추출·사전 커버리지 확인 스크립트. 위 코드와 관계없다 |

`mappings/`의 파일:

| 파일 | 내용 |
|---|---|
| `rules.json` | 고정 규칙값 (연령대 구간, 가점, 복합 축 가중치, 주제 관심도 중심값과 경계 등) |
| `age_shift.json` | 연령대별 이동값과 rho |
| `occupation_group.csv` | 직업 1,140종 → 직업군 7개, T1 가점. 초안이고 검토 전이다 |
| `it_keywords.txt` | T1에 쓰는 IT 키워드 69개 |
| `interest_keywords.json` | 주제 14개의 키워드 |
| `botpool_columns.json` | 내부 열 이름 → 엔진 형식 열 이름 |
| `thresholds.json` | 100만 명 전체에서 계산한 5분위 경계와 합성 점수의 평균·표준편차. `fit_thresholds.py`가 만든다 |
| `thresholds_v0.8.json` | v0.8의 `thresholds.json`. 보관용 |

## 원본 데이터

- NVIDIA Nemotron-Personas-Korea-Extended, 100만 행. **NGC에서 받는다.** 받은 파일은 `nemotron-personas-dataset-ko_kr_v0.0.1/ko_KR.parquet`(약 2.85GB)이다
- **저장소에 넣지 않는다.** 이 폴더 아래 `data/`에 두면 `.gitignore`가 막는다
- 가공 결과(`outputs/`)도 저장소에 넣지 않는다
- 원본과 거기서 만든 파일을 다시 배포하지 않는다. 원본의 라이선스(NVIDIA Dataset License Agreement)를 따른다 (저장소 README의 데이터 출처 항목)

## 설치

Python 3.12에서 돌렸다. 이 폴더 안에서 실행한다.

```powershell
cd tools/segment_analysis
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## 실행 순서

아래에서 `<원본>`은 `data/nemotron-personas-dataset-ko_kr_v0.0.1/ko_KR.parquet`이다.

```powershell
# 0. 테스트 (원본 데이터 없이 돈다)
python -I -X utf8 -m pytest -q

# 1. 5분위 경계 계산 → mappings/thresholds.json
#    저장소에 든 thresholds.json을 그대로 쓰면 건너뛴다.
#    mappings/의 다른 파일을 바꿨으면 반드시 다시 돌린다 (안 돌리면 2번이 오류로 멈춘다)
python -X utf8 src/fit_thresholds.py --input <원본>

# 2. 전체 100만 명 가공 → 내부용 파일 (32열)
python -X utf8 src/build_bots.py --input <원본> --start 0 --end 999999 --output outputs/bots_all.parquet

# 3. 엔진 전달 형식으로 변환
python -X utf8 src/export_botpool.py --input outputs/bots_all.parquet --output outputs/bibo_botpool_v0.9.parquet

# 4. 검증 보고서 (전체 실행)
#    --prev 에 이전 버전의 내부용 파일을 주면 바꾸지 않은 축이 전부 같은지, 바꾼 축은 얼마나 달라졌는지를 보고서에 싣는다. 없으면 뺀다
python -X utf8 src/validate.py --input <원본> --bots outputs/bots_all.parquet --population --report outputs/validation_report_full.md --fig-dir outputs --fig-suffix _full --prev outputs/bots_all_v0.8.parquet
```

표본 1만 명으로 먼저 확인하려면:

```powershell
python -X utf8 src/make_sample.py --input <원본> --output outputs/sample_indices.csv --n 10000 --seed 42
python -X utf8 src/build_bots.py --input <원본> --indices outputs/sample_indices.csv --output outputs/bots_sample_10k.parquet
python -X utf8 src/validate.py --input <원본> --bots outputs/bots_sample_10k.parquet --indices outputs/sample_indices.csv --report outputs/validation_report.md --fig-dir outputs --full-check 100 --seed 42
```

걸린 시간 (Ryzen 7 7800X3D, 메모리 31GB): 1번 약 74초, 2번 약 76초. 원본은 5만 행씩 나눠 읽는다.

## 결과 파일과 엔진 형식

3번이 만드는 `bibo_botpool_<규칙 버전>.parquet`이 **`schemas/bot_pool_v1.md`** 의 parquet 열 형식에 맞는 파일이다 (v0.9 기준 100만 행, 40열, 약 46MB).

| 열 | 내용 |
|---|---|
| `persona_uuid` | 원본 `uuid` |
| `age`, `sex`, `province` | 원본 값. `province`는 원본 `region` |
| `age_group`, `occupation`, `occupation_group`, `income_bracket`, `family_type`, `marital_status`, `economic_status` | 신상 구간 |
| `T1` … `T7`, `T1_status` … `T7_status` | 성향 단계 1~5. 전부 `scored` |
| `INT_<주제>` 14개, `INT_status` | 주제 관심도 1~5. 금융(finance)은 없다 |

- 이 도구는 parquet만 만든다. manifest는 `python -m pipo pool build`(또는 `setup --source`)가 이 도구를 돌린 뒤 만든다. 이미 만든 parquet을 넣을 때는 `python -m pipo pool import --parquet <파일> --version v0.9 --spec <명세서 버전> --install`
- 열 이름 대응은 `mappings/botpool_columns.json`에 있다. 엔진 형식이 바뀌면 이 파일만 고친다
- 서술 원문, 이름·주소, OCEAN 원점수는 결과 파일에 들어가지 않는다

## 알아둘 점

- T1~T5와 T7은 전체 기준 5분위라 단계마다 약 20%다. T6와 INT는 그렇지 않다
- 축 사이에 상관이 있다 (위 "v0.9에서 바뀐 것"). T4와 T5의 효과를 따로 읽을 때 감안한다 (명세서 4.6, 4.12)
- INT는 주제마다 분포가 다르다 (산책·자연 5단계 39.0%, 쇼핑·패션 3.3%). 주제 사이의 같은 단계를 같은 뜻으로 읽으면 안 된다 (명세서 4.9)
- 직업 매핑표는 초안이다. 표에 없는 직업 값이 나오면 가공이 오류로 멈춘다
- 정해지지 않은 것은 명세서 8절에 있다
