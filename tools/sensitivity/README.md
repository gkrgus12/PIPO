# 엔진 민감도 측정 도구

리포트가 말하는 내용이 엔진의 어느 숫자와 어느 성향 축에 기대고 있는지 잰다. 설계는 `docs/design/엔진_패치노트.md` 8절(D17)에 있고, 결과를 내기 전에 적어 따로 커밋했다.

- **숫자를 고치는 도구가 아니다.** 결과를 보고 숫자·식·분류 기준·페이지 구성을 바꾸지 않는다 (패치노트 D9).
- 엔진(`pipo.engine.simulate`)을 직접 부른다. 엔진 코드 안에 측정용 분기는 없다. 숫자를 바꿀 때는 설정 파일을 고치지 않고 읽어 온 값을 메모리에서 덮어쓴다.
- 가상 집단의 모의 행동을 잰 것이다. 합성 페이지라 전환율의 절대값은 해석하지 않는다.

## 준비

- 로컬 DB `data/pipo.duckdb`에 봇 집단 v0.9가 적재돼 있어야 한다. E6은 v0.8도 필요하다(없으면 건너뜀). 적재 방법은 `docs/INSTALL.md` 3장.
- 추가로 설치할 것은 없다. 그림은 SVG를 직접 쓴다.

## 돌리기

저장소 폴더에서 돌린다.

```
python -I -X utf8 tools/sensitivity/run.py --exp E0            # 수렴 검사. 봇 수와 잡음 기준을 정함 (가장 먼저)
python -I -X utf8 tools/sensitivity/run.py --exp E1            # 실험 하나씩: E1 E2 E3 E4 E5 E6
python -I -X utf8 tools/sensitivity/run.py --exp all           # E0부터 E6까지 차례로 돌리고 요약·그림까지
python -I -X utf8 tools/sensitivity/run.py --exp all --quick   # 빨리 확인: 봇 200명, 숫자 3개만
python -I -X utf8 tools/sensitivity/report.py                  # 표(CSV)에서 summary.md와 그림만 다시 만듦
python -I -X utf8 tools/sensitivity/run.py --exp repro --param k14   # E1의 숫자 하나를 두 번 돌려 바이트 단위로 같은지 확인
```

- E1~E6은 E0이 `run_meta.json`에 적어 둔 봇 수와 잡음 기준을 읽는다. E0을 먼저 돌려야 한다.
- `--quick`의 결과는 `data/sensitivity/quick/`에 따로 쓴다. 본 결과 폴더를 건드리지 않는다.
- 걸리는 시간(봇 1만 명 기준, Windows 노트북): E0 약 1분 30초, E1 약 11분, E2~E6 합쳐 약 3분. 전체 약 15분.

## 실험

| 실험 | 내용 |
|---|---|
| E0 | 봇 수 100~10,000 × seed 42~46 × 페이지 3종. 본 실험의 봇 수와 잡음 기준을 정함 |
| E1 | 엔진이 읽는 숫자를 하나씩 0.8배, 1.2배 |
| E2 | 클릭 기울기 `click_tau`를 0.05, 0.1, 0.2, 0.4 |
| E3 | `w23`을 0, 0.2, 0.4. 중간 페이지에서 S23이 4단계·2단계인 두 경우 |
| E4 | 축 여덟 개(T1~T7, INT): 단계별로 나눠 보기 + 그 축만 3으로 고정 |
| E5 | T4 단계 × T5 단계 25칸 |
| E6 | 봇 집단 v0.8 대 v0.9 |

## 고정 조건

- 페이지: `fixtures/synthetic/s1_slots_base.json`의 사실값을 코드(`pages.py`)에서 바꾼 세 가지(가벼움 `light`, 중간 `mid`, 무거움 `heavy`). 파일은 만들지 않고, 등급은 규칙표가 다시 매긴다.
- 봇: 봇 v0.9, 주제 shopping, 연령 19~99세(전 범위). 저장소의 `sample_bots`를 그대로 쓴다.
- seed: 기준 42, 잡음 측정 42~46. seed 하나를 봇 추출과 엔진 주사위 양쪽에 쓴다.

## 결과

| 곳 | 내용 | git |
|---|---|---|
| `docs/validation/sensitivity_v1/summary.md` | 실험별 요약 (맨 위에 전제와 한계) | 포함 |
| `docs/validation/sensitivity_v1/*.csv` | `convergence`(E0), `params_summary`(E1·E2), `w23`(E3), `axes_summary`·`axes_levels`(E4), `t4t5_grid`(E5), `pool_compare`(E6), `pages_grades`(세 페이지의 실제 등급) | 포함 |
| `docs/validation/sensitivity_v1/fig_*.svg` | 숫자별 전환율 변화(페이지별), 봇 수별 흔들림, T4×T5 25칸 | 포함 |
| `docs/validation/sensitivity_v1/run_meta.json` | E0이 정한 봇 수와 잡음 기준 | 포함 |
| `data/sensitivity/raw/` | 실행별 원자료(결말 수, 이탈 사유 비율, 축 단계별 수), 실행 시간 | 제외 |

같은 명령을 두 번 돌리면 결과 폴더의 파일이 바이트 단위로 같다. 봇 추출과 엔진 주사위가 seed에 묶여 있고, 표의 소수 자릿수를 고정해 쓴다.

## 파일

| 파일 | 하는 일 |
|---|---|
| `pages.py` | 측정용 페이지 세 가지. 사실값을 바꾸는 방식은 `tests/test_sanity_24slots.py`와 같다 |
| `core.py` | 설정·봇 읽기, 엔진 실행 한 번과 그 기록, 이탈 사유의 슬롯별 비율, 분류 기준 |
| `run.py` | 실험 E0~E6 |
| `report.py` | 표에서 `summary.md`와 그림을 만듦. 계산을 새로 하지 않음 |
