# PIPO 설치

처음 설치해서 화면이 뜰 때까지의 순서다. 윈도우(PowerShell)는 2026-12-03에 새 폴더·새 가상환경에서 처음부터 돌려 확인했다. 맥(zsh)은 같은 순서이고 명령만 다른데, 이 문서를 쓴 기기에서는 돌려 보지 못했다.

## 준비물

- Python 3.11 이상
- Git
- 봇 집단을 만들 원본 데이터: NVIDIA Nemotron-Personas-Korea **Extended판** (아래 2번). 저장소와 Release에 봇 파일이 없어 각자 받아서 만든다. 이미 만든 봇 파일 `bibo_botpool_v0.9.parquet`이 있으면 그것을 써도 된다
- 디스크 약 3.5GB (원본 약 2.85GB, 만드는 동안의 임시 파일과 결과 약 0.1GB, DB 약 0.3GB), 메모리 2GB 이상
- Google Chrome (분석할 페이지를 저장할 때)

## 1. 받아서 설치

윈도우 (PowerShell):

```powershell
git clone https://github.com/haxxn02/SW_BIBO
cd SW_BIBO
git checkout dev
python -m venv .venv
.venv\Scripts\activate
python -m pip install -e ".[app,test,pool]"
python -m playwright install chromium
```

맥 (zsh):

```zsh
git clone https://github.com/haxxn02/SW_BIBO
cd SW_BIBO
git checkout dev
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -e ".[app,test,pool]"
python3 -m playwright install chromium
```

- `git checkout dev`: 개발 중인 내용은 `dev` 브랜치에 있다.
- `pool`은 봇 파일을 원본에서 만들 때 쓰는 패키지(scipy)다. 이미 만든 봇 파일을 넣기만 할 때는 빼도 된다.
- `python -m playwright install chromium`은 페이지를 읽는 브라우저를 내려받는다 (한 번만). PIPO가 자동으로 내려받지 않으므로 직접 실행한다.
- 가상환경을 켠 뒤에는 맥에서도 `python`으로 써도 된다. 아래부터는 `python`으로 적는다.
- 윈도우에서 한글 출력이 깨지면 `python -X utf8 -m pipo ...`처럼 `-X utf8`을 붙인다.

## 2. 원본 데이터를 받아 봇 집단 만들기

봇 집단 파일은 저장소에도 Release에도 없다. NVIDIA Nemotron-Personas-Korea Extended판에서 만든 파생물이고, 그것을 다시 배포해도 되는지 확인되지 않았기 때문이다. 그래서 각자 원본을 받아 명령 하나로 만든다.

### 2-1. 어느 판을 받나

| | 기본판 | Extended판 |
|---|---|---|
| 받는 곳 | Hugging Face (`nvidia/Nemotron-Personas-Korea`) | NVIDIA NGC |
| 라이선스 | CC BY 4.0 | NVIDIA Dataset License Agreement |
| 성격 점수(개방성, 성실성, 외향성, 우호성, 신경성) | 없음 | 있음 |
| PIPO에서 | 쓸 수 없음 | 필요 |

성향 축 T1~T7의 채점에 성격 점수가 쓰인다. 기본판을 주면 `setup`이 없는 열의 이름을 알려 주고 멈춘다.

### 2-2. NGC에서 Extended판 받기

1. NVIDIA NGC(https://ngc.nvidia.com)에 가입하고 로그인한다.
2. NGC 카탈로그에서 Nemotron-Personas-Korea Extended 데이터셋을 찾아, 그 페이지의 **NVIDIA Dataset License Agreement를 읽고 본인이 동의한다.** 라이선스 조건을 지키는 것은 받는 사람의 책임이다.
3. 그 페이지의 안내대로 받는다. NGC CLI를 쓰는 경우 API 키가 필요하다. 키는 NGC의 계정 설정에서 만들고, `ngc config set`을 실행해 물어볼 때 넣는다(`<내 NGC 키>`). **키를 파일, 문서, 커밋, 명령 기록에 남기지 않는다.**
4. 받은 것을 풀면 `nemotron-personas-dataset-ko_kr_v0.0.1/ko_KR.parquet`(100만 행, 약 2.85GB)이 나온다. `data/` 아래에 둔다 (`data/`는 git에 올라가지 않는다).

NGC 페이지의 정확한 주소와 내려받기 명령은 이 문서에 적지 않았다. NGC의 그 데이터셋 페이지에 나오는 것을 따른다. PIPO는 원본을 대신 내려받지 않는다.

### 2-3. 준비 명령 실행

윈도우:

```powershell
python -m pipo setup --source data\nemotron-personas-dataset-ko_kr_v0.0.1\ko_KR.parquet
```

맥:

```zsh
python -m pipo setup --source data/nemotron-personas-dataset-ko_kr_v0.0.1/ko_KR.parquet
```

`setup`은 세 가지를 한다.

1. DB 파일(`data/pipo.duckdb`)이 없으면 만든다.
2. 원본에서 봇 집단 파일을 만들어 DB에 넣는다. 채점은 저장소의 `tools/segment_analysis/` 코드(봇 메타데이터 명세서 v0.9)를 그대로 실행한다. 100만 명에 약 1분 30초, 메모리 약 1.2GB를 쓴다 (Ryzen 7 7800X3D에서 잰 값).
3. Chromium이 깔려 있는지 확인한다. 없으면 깔 명령을 보여 준다.

다 되면 이렇게 나온다.

```
됨  DB: .../SW_BIBO/data/pipo.duckdb
됨  봇 집단: v0.9 1,000,000명 원본에서 만들어 넣음
이미 됨  Chromium: 설치됨
준비 끝. 다음: python -m pipo app
```

여러 번 돌려도 된다. 이미 된 단계는 "이미 됨"으로 넘어간다. "안 됨"이 있으면 그 줄 아래의 명령대로 고친 뒤 다시 돌린다.

- 만든 파일은 `data/pool/bibo_botpool_v0.9.parquet`이고 옆에 `bibo_botpool_v0.9.manifest.json`이 생긴다. manifest에는 원본 데이터셋 이름과 판, 원본 파일의 sha256, 채점 규칙 버전, 행 수, 만든 파일의 sha256, 라이선스 안내가 들어간다.
- 같은 원본이면 누가 만들어도 같은 파일이 나온다. 2026-12-06에 팀이 쓰던 v0.9 파일과 100만 행 모든 값이 같은 것을 확인했다.
- **만든 봇 집단 파일은 Extended판의 파생물이며 NVIDIA Dataset License Agreement를 따른다. 재배포 가능 여부는 각자 확인한다.**
- 만들기만 하고 넣지 않으려면: `python -m pipo pool build --source <원본 경로> --out <폴더>`
- 채점 도구가 저장소의 `tools/segment_analysis/`에 있어서, 만들기는 저장소를 받아 설치한 경우(위 1번)에만 된다.

### 2-4. 이미 만든 봇 파일이 있을 때

팀 안에서 이미 나눠 가진 `bibo_botpool_v0.9.parquet`은 그대로 쓸 수 있다. `data/incoming/`에 두고 경로를 준다. 파일 이름은 바꾸지 않는다(이름에서 버전을 읽는다).

```powershell
python -m pipo setup --pool data\incoming\bibo_botpool_v0.9.parquet
```

- 파일 이름이 `bibo_botpool_<버전>.parquet`이 아니면 버전을 직접 넣는다: `--version v0.9 --spec bot_metadata_spec_v0.9`
- 받은 파일을 `data/pool/` 안에 두지 않는다. 그 폴더는 검사한 파일을 쓰는 곳이다.
- 이 파일을 팀 밖으로 다시 나눠 줘도 되는지는 확인되지 않았다.

### 2-5. 인용

데이터셋 카드의 인용 형식이다. 저자 목록(12명)은 카드에서 그대로 옮긴다.

```
@software{nvidia/Nemotron-Personas-Korea,
  author = {<데이터셋 카드의 저자 목록 12명을 그대로 옮긴다>},
  title = {Nemotron-Personas-Korea: Synthetic Personas Aligned to Real-World Distributions for Korea},
  month = {April},
  year = {2026},
  url = {https://huggingface.co/datasets/nvidia/Nemotron-Personas-Korea}
}
```

## 3. 화면 열기

```powershell
python -m pipo app
```

브라우저가 열린다 (http://localhost:8501). HTML 파일, 주제, 타깃 연령을 넣고 "분석 시작"을 누른다. 페이지를 읽은 뒤 자동으로 읽지 못한 항목을 묻는 "사실 확인" 화면이 열리고, 답한 뒤 리포트가 나온다. 사실 확인은 입력 화면에서 끌 수 있다.

## 분석할 페이지를 저장하는 법

1. Chrome에서 페이지를 열고 **끝까지 스크롤**한다 (늦게 뜨는 이미지까지 불러오게).
2. `Ctrl+S`(맥 `⌘S`) → 형식 **"웹페이지, 전부"**(윈도우에서는 "웹페이지, 전체"로 보일 수 있다)로 저장한다. `.html` 파일과 `_files` 폴더가 생긴다.
3. 둘을 같이 골라 **ZIP 하나**로 묶어 올린다.
4. 여러 장(랜딩 → 다음 단계)은 `0_landing/`, `1_step/`처럼 폴더를 나눠 그 폴더들을 ZIP 하나로 묶는다. 이름순으로 읽는다.

화면의 "파일 준비 안내"에 사진과 함께 같은 내용이 있다. 스크립트 실행, 로그인 뒤에만 보이는 화면, 주소를 넣어 자동으로 방문하는 것은 지원하지 않는다. 페이지를 읽을 때 외부 주소로 나가는 요청은 기본으로 전부 막는다.

## 무엇이 빠졌는지 볼 때

```powershell
python -m pipo doctor
```

Python 버전, 패키지, DB 파일, 봇 집단(버전, 인원, 원본 이름과 채점 규칙 버전), Chromium을 한 줄씩 `됨 / 안 됨`으로 보여 주고, 안 된 줄 아래에 고치는 명령을 적는다. 안 된 것이 있으면 종료 코드가 1이다.

## 자주 막히는 곳

| 증상 | 까닭과 해결 |
|---|---|
| "분석 시작" 버튼이 눌리지 않는다 | 봇 집단이 없거나, HTML 파일이나 주제를 고르지 않았다. 버튼 옆에 빠진 것이 적혀 있다. 봇 집단이 없으면 화면 맨 위의 명령(원본이 있으면 `python -m pipo setup --source <원본 경로>`, 이미 만든 봇 파일이 있으면 `python -m pipo setup --pool <봇 parquet 경로>`)을 실행하고 화면을 새로 고친다 |
| "분석 시작"을 눌렀더니 브라우저(Chromium)가 준비되지 않았다고 나온다 | `python -m playwright install chromium`을 실행한 뒤 다시 누른다 |
| 스타일 파일이 빠졌다며 분석이 멈춘다 | HTML만 올렸거나 `_files` 폴더가 빠졌다. "웹페이지, 전부"로 다시 저장해 HTML과 `_files` 폴더를 ZIP 하나로 묶어 올린다. 화면이 스타일 없이 읽히면 결과가 틀리므로 일부러 멈춘다 |
| `setup --source`가 "채점에 필요한 열이 없음"이라고 멈춘다 | 받은 원본이 Extended판이 아니다. 성격 점수 열은 Extended판에만 있다. NGC에서 Extended판을 받는다 (2번) |
| `setup --source`가 "필요한 패키지가 없음: scipy"라고 멈춘다 | `python -m pip install -e ".[pool]"` |
| 화면 모양 정보가 빠져 있다며 분석이 멈춘다 | 화면 모양을 스크립트가 만드는 페이지다. Chrome에서 "웹페이지, 단일 파일(.mhtml)"로 다시 저장해 그 파일을 올린다 |
| 포트가 이미 쓰이고 있다고 나온다 | 다른 포트로 연다: `python -m pipo app --port 8502` |
| `python -m pipo`를 찾지 못한다 | 가상환경을 켜지 않았다. 윈도우 `.venv\Scripts\activate`, 맥 `source .venv/bin/activate` |
| "옛 이름의 DB 파일 data/bibo.duckdb을 그대로 엽니다" 안내가 나온다 | 이름이 바뀌기 전에 만든 DB다. 그대로 써도 된다. 파일 이름을 `pipo.duckdb`로 바꾸면 안내가 사라진다 |

## 더 알아 둘 것

- **명령줄로 돌리기**: `python -m pipo simulate --facts fixtures/synthetic/p1_coupon.json --age 25-34 --topic shopping --seed 42 --placeholders`. `--placeholders`는 아직 정하지 않은(TBD) 엔진 숫자를 임시값으로 채워 돌린다는 뜻이다. 결과는 가상 집단의 모의 행동이고 실제 전환율 예측이 아니다.
- **외부 스타일**: 명령줄에서는 `--allow-remote-styles`를 주면 https 공개 주소의 스타일시트와 글꼴만 불러온다 (이미지와 그 밖의 요청은 계속 막는다). 화면에는 이 선택이 없다.
- **DB 위치**: `--db`를 빼면 환경 변수 `PIPO_DB` → 저장소 안이면 `data/pipo.duckdb` 순으로 정한다. 옛 이름 `BIBO_DB`도 읽고, 쓰면 한 줄 안내가 나온다.
- **기존 명령**: `python -m pipo db init`, `python -m pipo pool build|import|install`은 그대로 있다. `setup`은 이 명령들을 부른다. 형식은 `schemas/bot_pool_v1.md`.
- **테스트**: `python -I -X utf8 -m pytest -q`
- **화면 설정**: `PIPO_APP_PLACEHOLDERS=0`이면 미확정 설정으로는 실행하지 않는다. 가상 사용자 수는 입력 화면의 "봇 수"(300 / 1,000 / 3,000 / 10,000, 기본 1,000)에서 고른다. `PIPO_APP_BOTS`를 주면 화면의 선택 대신 그 수로 고정한다(시험용). 같은 결과를 다시 뽑으려면 입력 화면 "고급 설정"의 난수 재현 번호에 리포트에 적힌 번호를 넣는다.
