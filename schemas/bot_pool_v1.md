# 봇 집단 파일 형식 v1 (초안 2026-11-29, 개정 2026-11-30: 봇 집단 v0.8 반영)

채점한 결과를 **파일 하나**로 묶는 형식. 이 파일을 `python -m pipo pool install`로 로컬 DB에 넣음. Nemotron 원본과 서술 문장은 들어가지 않음.

**2026-12-06부터 이 파일은 배포하지 않는다. 쓰는 사람이 원본(Nemotron-Personas-Korea Extended)을 받아 각자 만든다** (`python -m pipo setup --source <원본 parquet>` 또는 `python -m pipo pool build`). 지금 기준은 봇 집단 **v0.9**(봇 메타데이터 명세서 v0.9)이고 형식은 v0.8과 같은 40열이다. 아래의 v0.8 설명은 형식을 정할 때의 기록이다.

**기준 봇 집단 (2026-11-30부터): 세그먼트 담당의 `bibo_botpool_v0.8.parquet`** (100만 명, 채점 규칙은 팀원의 봇 메타데이터 명세서 v0.8). 그 전 표본 2,500명(`v2-sample2500-20261129`, 규칙표 v2)은 임시 데이터.

2026-11-30 개정 (v0.8에 맞춤, 이전 파일도 그대로 설치됨):
- 신상 선택 열에 `occupation`(직업 원문), `marital_status` 추가
- `INT_<topic>`이 1~5 전부 (이전 1·3·5만). 엔진은 1·3·5 기준값 사이를 보간
- 세그먼트 담당은 이 열 이름의 parquet만 만들면 됨. manifest는 받는 쪽이 `pipo pool import`로 만듦

- 만드는 쪽:
  - (기본) 세그먼트 담당이 이 열 이름으로 parquet을 만들어 넘김 → 받는 쪽: `python -m pipo pool import --parquet <파일> --version <pool_version> --spec <채점 문서 버전> --install` (값 검사 → 형 맞춤·uuid 정렬 → 이름 규칙대로 parquet + manifest → 적재)
  - (이전 방식) 원본이 있는 PC에서 `python -m pipo pool export` (규칙표 v2 채점 결과 jsonl + 표본 parquet → 이 형식)
- 받는 쪽: `pipo.store`의 `persona_profile`, `persona_trait_wide`, `persona_interest`, `persona_trait_rule`, `pool_manifest`로 적재
- 이름 규칙: `bibo_botpool_<pool_version>.parquet` + `bibo_botpool_<pool_version>.manifest.json` (예: `pool_version = v0.8`)

---

## 1. parquet 열

한 행 = 페르소나 한 명. `persona_uuid` 순으로 정렬해서 씀 (`pool import`가 정렬함).

| 열 | 형 | 필수 | 내용 |
|---|---|---|---|
| `persona_uuid` | string | ✔ | Nemotron uuid (32자 소문자 hex). 중복 없음 |
| `age` | int16 | ✔ | 19 이상 (`pool import`가 int64를 int16으로 바꿈) |
| `sex` | string | ✔ | `남자` / `여자` (원본 값 그대로) |
| `province` | string | ✔ | 시도 (원본 `region` 값 그대로 17개, 예: `경기`, `충청북`, `전북`) |
| `age_group` | string |  | v0.8: `19~29세`, `30대` … `70대 이상`. 없으면 적재할 때 계산 |
| `occupation_group`, `income_bracket`, `economic_status`, `family_type`, `marital_status` | string |  | 리포트 필터용 신상 구간 (v0.8 직업군 7개: 전문직·IT·개발·사무·관리직·서비스·판매직·생산·기능·노무직·구직중·무직) |
| `occupation` | string |  | 직업 원문 (v0.8: 2,124종). 엔진 계산·필터에 쓰지 않음 |
| `T1` … `T7` | int8 | ✔ | 단계 1~5. 채점 안 된 축은 **3** |
| `T1_status` … `T7_status` | string | ✔ | `scored` / `unscored` |
| `INT_<topic_id>` | int8, null 허용 |  | 주제별 관심 단계 1~5. v0.8 주제 14개: game, beauty, shopping, food, travel, health, tech, video, music, sports, reading, home, culture, outdoor (**finance 없음**) |
| `INT_status` | string | ✔ | `scored` / `unscored` (INT 열이 하나도 없으면 `unscored`) |
| `T1_rules` … `T7_rules` | string |  | 이 단계를 만든 규칙 번호, `;`로 이음. v0.8에는 없음 |
| `row_idx` | int32, null 허용 |  | 원본 행 번호. v0.8에는 없음 |

넣지 않는 것: 이름·주소 등 식별 필드, 서술(`persona`, `*_persona`, `cultural_background` …), 근거 문장(`evidence_text`), OCEAN 원점수. 허용 목록 밖 열이 있으면 `import`·`install` 모두 거부.

### 값 규칙
- `T*`는 반드시 1~5 정수, 빈 값 없음. 저장 점수(1·3·5·7·9)를 넣지 않음 (설계\_빈칸 S9)
- `*_status = unscored`인 축은 엔진이 3단계 고정, R2(단계 안 개인차) 없음, 리포트에서 회색
- v0.8의 주의: T1~T5·T7은 100만 명 기준 5분위라 단계마다 약 20%. INT는 주제마다 분포가 다름(산책·자연 5단계 39%, 쇼핑·패션 3.3%) → 주제 사이의 같은 단계를 같은 뜻으로 읽지 않음 (명세서 4.9)

## 2. manifest.json

`pool import`가 만든 예 (v0.8):

```json
{
  "format": "bibo_botpool",
  "format_version": "v1",
  "pool_version": "v0.8",
  "created_at": "2026-11-30T00:00:00Z",
  "rows": 1000000,
  "parquet_file": "bibo_botpool_v0.8.parquet",
  "parquet_sha256": "<64자 hex>",
  "rulebook": {"version": "bot_metadata_spec_v0.8", "file": "bot_metadata_spec.md", "sha256": "<hex>"},
  "axes": {"T1": "scored", "T2": "scored", "T3": "scored", "T4": "scored", "T5": "scored", "T6": "scored", "T7": "scored"},
  "topics": ["beauty", "culture", "food", "game", "health", "home", "music", "outdoor", "reading", "shopping", "sports", "tech", "travel", "video"],
  "source": {"dataset": "Nemotron-Personas-Korea-Extended (NGC)", "revision": null, "row_range": [0, 999999], "sampling": "전체"},
  "imported_from": {"file": "bibo_botpool_v0.8.parquet", "sha256": "<받은 원본 파일 hex>"},
  "trace_level": "none",
  "license": {"status": "TBD", "notice": "공개 배포 전 원본 라이선스 확인 필요"}
}
```

- `parquet_sha256`이 안 맞으면 설치를 거부함
- `trace_level`: `none`(규칙 번호 없음, v0.8) / `rule_only`(규칙 번호까지) / `full`(원본이 있어 근거 문장까지)
- `imported_from`: `pool import`로 만든 경우 받은 원본 파일 이름과 sha256
- `license`: `pool build`로 만든 파일에는 원본 라이선스 안내(`notice`)가 들어간다. 원본과 만든 파일을 다시 배포하지 않는다

## 3. 정해지지 않은 것

| 항목 | 상태 | 누가 |
|---|---|---|
| 주제(INT) `topic_id` 목록 확정, finance 주제 | v0.8에 14개(취미 목록 기반), finance 없음 | 세그먼트 담당 |
| T8 사회적 증거 민감도 | 넣지 않음 (명세서 4.10) | 팀 |
| 채점 근거(`T*_rules` 또는 근거 문장) 필요 여부 | v0.8에 없음 | 팀 |
| Extended판 파생 파일 공개 배포 가능 여부 | 확인되지 않음. 그래서 배포하지 않고 각자 만든다 | |
