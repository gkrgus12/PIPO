# 배포 절차 (패키지. 봇 집단 파일은 배포하지 않음)

이 문서는 절차만 적는다. 실제 업로드(GitHub Release, PyPI), 푸시, 토큰 입력은 **사용자가 직접** 한다.

## 0. 올리기 전에 정할 것 (사용자 결정)

| 항목 | 상태 | 막는 것 |
|---|---|---|
| 코드 라이선스 (MIT / Apache-2.0) | TBD | `LICENSE` 파일, `pyproject.toml`의 `license`, 공개 README |
| 봇 집단 파일 공개 배포 가능 여부 (Extended판 파생물) | 확인되지 않음. 그래서 배포하지 않는다 (1장) | 확인되면 Release 첨부를 다시 검토 |
| 팀 저장소 `SW_BIBO` 주소 | https://github.com/haxxn02/SW_BIBO (2026-11-30 비공개) | INSTALL.md의 `git clone` 줄 |

## 1. 봇 집단 파일: 올리지 않는다, 각자 만든다 (2026-12-06)

봇 집단 파일은 NVIDIA Nemotron-Personas-Korea **Extended판**(NGC, NVIDIA Dataset License Agreement)에서 만든 파생물이다. 성향 축 채점에 쓰는 성격 점수가 Extended판에만 있어서 기본판(Hugging Face, CC BY 4.0)만으로는 만들 수 없다. 이 파생물을 다시 배포해도 되는지는 확인되지 않았다. 그래서 **저장소에도 GitHub Release에도 봇 집단 파일을 올리지 않는다.**

### 1-1. 쓰는 사람이 하는 일

1. NGC에서 Extended판을 직접 받는다. 라이선스 동의도 본인이 한다 (`docs/INSTALL.md` 2번).
2. `python -m pipo setup --source <원본 경로>`로 봇 집단을 만들어 넣는다. 만들기만 하려면 `python -m pipo pool build --source <원본 경로> --out <폴더>`.

만든 파일 옆의 manifest에는 원본 데이터셋 이름과 판, 원본 파일의 sha256, 채점 규칙 버전, 행 수, 만든 파일의 sha256, 라이선스 안내가 들어간다. 같은 원본·같은 규칙이면 누가 만들어도 같은 파일이 나온다.

### 1-2. 팀 안에서 이미 나눠 가진 파일

팀 안에서 이미 나눠 가진 `bibo_botpool_v0.9.parquet`은 `python -m pipo setup --pool <파일>`로 그대로 쓸 수 있다. 팀 밖으로 내보내지 않는다.

### 1-3. 저장소를 공개하기 전에 확인할 것

- 저장소, Release, 패키지(wheel)에 봇 집단 파일과 원본 데이터가 들어 있지 않은지 (`.gitignore`의 `data/`, `tools/segment_analysis/outputs/`)
- NGC 키나 토큰이 코드, 문서, 커밋 기록에 없는지

### 1-4. 재배포가 확인되면

Extended판 파생물의 재배포가 허용되는 것으로 확인되면 Release 첨부를 다시 검토할 수 있다. 그때는 manifest의 `license`를 확인된 조건으로 바꾸고, 올리기 전에 서술·식별 열이 없는지(`pool install`이 열 목록으로 검사)와 새 가상환경에서의 적재를 다시 확인한다. 실제 업로드는 사용자가 직접 한다. `pipo.pool.fetch`의 http(s) 내려받기는 구현되지 않았다 (`NotImplementedError`).

## 2. 패키지 (wheel) 만들기

1. 패키지 데이터 사본 확인. 저장소의 `config/`·`schemas/page_facts_v1.json`이 원본이고, `src/pipo/` 안은 배포용 사본이다

   ```powershell
   python -I -X utf8 -m pipo.resources --check     # 다르면 종료 코드 1
   python -I -X utf8 -m pipo.resources --sync      # 원본 -> 사본 복사
   ```

   DB 스키마는 `src/pipo/sql/schema.sql` 하나만 있다 (사본 없음)
2. 테스트: `python -I -X utf8 -m pytest -q`
3. 버전: `pyproject.toml`의 `version`을 올린다 (지금 `0.1.0.dev0`)
4. wheel: `python -m pip wheel . --no-deps -w dist`. 시험했다. wheel 안에 `pipo/config/*`, `pipo/schemas/page_facts_v1.json`, `pipo/sql/schema.sql`이 들어 있다
5. 새 가상환경에 `pip install dist/<wheel>`을 하고, 저장소 밖 폴더에서 `db init`·`pool install`·`simulate`를 돌린다
6. 라이선스가 정해지면 `pyproject.toml`에 `license`·`readme`를 채우고 `LICENSE` 파일을 더한다
7. PyPI 업로드(`twine upload`)는 이름 `pipo`가 비어 있는지와 라이선스를 확인한 뒤 사용자가 한다. 먼저 TestPyPI로 해 본다

## 3. 코드 라이선스 후보와 데이터 라이선스의 관계

`LICENSE` 파일은 아직 만들지 않았다. 고르는 것은 사용자(팀)가 한다.

| | MIT | Apache-2.0 |
|---|---|---|
| 요지 | 저작권 표시만 남기면 자유롭게 사용·수정·재배포 | MIT와 비슷 + 특허 사용 허락·특허 소송 시 종료 조항, 변경 사항 표시 의무, NOTICE 파일 |
| 길이·부담 | 아주 짧음 | 김. 기여자 특허 문제를 명시적으로 다룸 |
| 맞는 경우 | 수업 프로젝트, 빨리 공개 | 회사·기관이 가져다 쓸 가능성, 특허 걱정 |

데이터와의 관계:

- 코드 라이선스는 **코드에만** 적용된다. 봇 집단 파일(parquet)은 Nemotron에서 파생한 데이터라서 원본 데이터셋 라이선스를 따른다. 코드를 MIT로 해도 데이터는 MIT가 되지 않는다
- 그래서 봇 집단 파일은 저장소에 넣지 않고(`.gitignore`의 `data/`) Release에도 올리지 않는다. 쓰는 사람이 원본을 받아 만든다(1장). 원본 라이선스 문구는 만든 파일의 manifest `license.notice`에 들어간다
- HF판이 CC BY 4.0이라면 파생 파일을 배포할 때 출처 표시(attribution)가 필요하다. Extended판(NVIDIA Dataset License)은 파생물 재배포 조건을 원문에서 확인해야 한다. 이 문서에서 판단하지 않는다
- 저장소 `config/`·`schemas/`·`src/pipo/sql/`은 팀이 쓴 파일이라 코드 라이선스를 따른다. `세그먼트_설계/data/`처럼 원본 표본이 든 폴더는 배포 대상이 아니다
