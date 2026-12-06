-- PIPO 저장 계층 스키마 v1 (통합_구현계획.md 3-2)
--
-- 규칙
--   표준 SQL만 쓴다 (DuckDB와 PostgreSQL이 둘 다 받는 형). DuckDB 전용 문법은 적재 함수 한 곳에만
--   id는 UUID 문자열(TEXT), 시각은 UTC TIMESTAMP (시간대 없이 UTC 값을 넣음)
--   열 이름은 소문자 (PostgreSQL은 따옴표 없는 이름을 소문자로 바꿈). T1 -> t1
--   외래키는 두지 않는다 (대량 적재 속도, DuckDB 외래키 제약). 무결성은 pipo.store가 지킴
--   봇 집단 표 4개(persona_*)는 PRIMARY KEY도 두지 않는다. 100만 행 시험에서 PK 색인이 DB 1.7GB 중 1.4GB,
--   적재 시간 26초 중 20초를 차지함 (검증/적재시험_100만행_2026-11-30). 유일성은 적재 때 확인하고,
--   이 표들은 install_pool만 쓴다. 옛 DB에 남은 PK는 그대로 둬도 동작은 같음
--   스크린샷 관련 열 없음
--   이 파일은 세미콜론으로 문장을 나눠 실행함. 주석 안에 세미콜론을 쓰지 않음

CREATE TABLE IF NOT EXISTS schema_meta (
    meta_key   TEXT PRIMARY KEY,
    meta_value TEXT NOT NULL
);

-- 적재한 봇 집단 파일 (schemas/bot_pool_v1.md 2장 manifest)
CREATE TABLE IF NOT EXISTS pool_manifest (
    pool_version     TEXT PRIMARY KEY,
    format_version   TEXT NOT NULL,
    row_count        INTEGER NOT NULL,
    parquet_file     TEXT NOT NULL,
    parquet_sha256   TEXT NOT NULL,
    rulebook_version TEXT,
    rulebook_sha256  TEXT,
    axes_json        TEXT NOT NULL,
    topics_json      TEXT NOT NULL,
    trace_level      TEXT,
    license_status   TEXT,
    manifest_json    TEXT NOT NULL,
    created_at       TEXT,
    installed_at     TIMESTAMP NOT NULL
);

-- 신상 (서술 원문·이름·주소 없음)
CREATE TABLE IF NOT EXISTS persona_profile (
    pool_version     TEXT NOT NULL,
    persona_uuid     TEXT NOT NULL,
    age              SMALLINT NOT NULL,
    sex              TEXT NOT NULL,
    province         TEXT NOT NULL,
    age_group        TEXT,
    occupation       TEXT,              -- 직업 원문 (봇 집단 v0.8부터. 리포트 필터는 occupation_group)
    occupation_group TEXT,
    income_bracket   TEXT,
    economic_status  TEXT,
    family_type      TEXT,
    marital_status   TEXT,
    row_idx          INTEGER
    -- 유일 키 (pool_version, persona_uuid): 적재 때 pipo.store가 확인 (PRIMARY KEY 없음)
);

-- 봇 추출은 이 표 하나 (+ 주제를 줄 때 persona_interest)
CREATE TABLE IF NOT EXISTS persona_trait_wide (
    pool_version TEXT NOT NULL,
    persona_uuid TEXT NOT NULL,
    t1 SMALLINT NOT NULL,
    t2 SMALLINT NOT NULL,
    t3 SMALLINT NOT NULL,
    t4 SMALLINT NOT NULL,
    t5 SMALLINT NOT NULL,
    t6 SMALLINT NOT NULL,
    t7 SMALLINT NOT NULL,
    t1_status TEXT NOT NULL,
    t2_status TEXT NOT NULL,
    t3_status TEXT NOT NULL,
    t4_status TEXT NOT NULL,
    t5_status TEXT NOT NULL,
    t6_status TEXT NOT NULL,
    t7_status TEXT NOT NULL,
    int_status TEXT NOT NULL
    -- 유일 키 (pool_version, persona_uuid): 적재 때 pipo.store가 확인 (PRIMARY KEY 없음)
);

-- INT_<topic_id> 열을 세로로 편 것 (주제 목록이 정해지기 전에는 비어 있음)
CREATE TABLE IF NOT EXISTS persona_interest (
    pool_version TEXT NOT NULL,
    persona_uuid TEXT NOT NULL,
    topic_id     TEXT NOT NULL,
    level        SMALLINT NOT NULL
    -- 유일 키 (pool_version, persona_uuid, topic_id): 적재 때 pipo.store가 확인 (PRIMARY KEY 없음)
);

-- 근거 문장 대신 규칙 번호 (세미콜론 구분 문자열)
CREATE TABLE IF NOT EXISTS persona_trait_rule (
    pool_version TEXT NOT NULL,
    persona_uuid TEXT NOT NULL,
    axis         TEXT NOT NULL,
    rule_ids     TEXT NOT NULL
    -- 유일 키 (pool_version, persona_uuid, axis): 적재 때 pipo.store가 확인 (PRIMARY KEY 없음)
);

-- 하네스 출력 한 장 (schemas/page_facts_v1.json). screenshot 열 없음
CREATE TABLE IF NOT EXISTS page (
    page_id         TEXT PRIMARY KEY,
    schema_version  TEXT NOT NULL,
    source_kind     TEXT,
    source_sha256   TEXT,
    harness_version TEXT,
    viewport_w      INTEGER NOT NULL,
    viewport_h      INTEGER NOT NULL,
    device          TEXT,
    page_height_px  DOUBLE PRECISION NOT NULL,
    captured_at     TEXT,
    meta_json       TEXT NOT NULL,
    created_at      TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS page_element (
    page_id    TEXT NOT NULL,
    element_id TEXT NOT NULL,
    elem_pos   INTEGER NOT NULL,
    order_idx  INTEGER NOT NULL,
    phase      TEXT NOT NULL,
    step_no    INTEGER,
    kind       TEXT NOT NULL,
    destination TEXT NULL,
    bbox_x     DOUBLE PRECISION,
    bbox_y     DOUBLE PRECISION,
    bbox_w     DOUBLE PRECISION,
    bbox_h     DOUBLE PRECISION,
    facts_json TEXT NOT NULL,
    PRIMARY KEY (page_id, element_id)
);

-- 슬롯 규칙표 결과
CREATE TABLE IF NOT EXISTS element_grade (
    page_id          TEXT NOT NULL,
    rulebook_version TEXT NOT NULL,
    element_id       TEXT NOT NULL,
    grade_id         TEXT NOT NULL,
    level            SMALLINT,
    rule_id          TEXT,
    PRIMARY KEY (page_id, rulebook_version, element_id, grade_id)
);

-- 검증 실험 묶음 (원본 vs 변형 비교 포함)
CREATE TABLE IF NOT EXISTS experiment (
    experiment_id TEXT PRIMARY KEY,
    name          TEXT,
    kind          TEXT,
    description   TEXT,
    config_json   TEXT NOT NULL,
    owner         TEXT NULL,
    created_at    TIMESTAMP NOT NULL
);

-- 실행 하나 = run_id 하나. owner는 서버 이전 때 쓰는 자리 (로컬은 NULL)
CREATE TABLE IF NOT EXISTS simulation_run (
    run_id                TEXT PRIMARY KEY,
    experiment_id         TEXT,
    page_id               TEXT NOT NULL,
    variant_page_id       TEXT,
    topic                 TEXT NOT NULL,
    age_lo                SMALLINT NOT NULL,
    age_hi                SMALLINT NOT NULL,
    n_requested           INTEGER NOT NULL,
    n_bots                INTEGER NOT NULL,
    n_in_target           INTEGER,
    seed                  BIGINT NOT NULL,
    contract_version      TEXT,
    engine_version        TEXT,
    pool_version          TEXT,
    params_version        TEXT,
    rulebook_version      TEXT,
    sampling_version      TEXT,
    has_placeholder       BOOLEAN NOT NULL,
    placeholder_keys_json TEXT NOT NULL,
    config_json           TEXT NOT NULL,
    summary_json          TEXT,
    status                TEXT NOT NULL,
    owner                 TEXT NULL,
    created_at            TIMESTAMP NOT NULL,
    finished_at           TIMESTAMP
);

-- 실행에 뽑힌 봇과 세션 끝 (session_json = 엔진 세션 dict 전체, depth_px = T2 도달 깊이 px)
CREATE TABLE IF NOT EXISTS bot (
    run_id         TEXT NOT NULL,
    bot_id         INTEGER NOT NULL,
    persona_uuid   TEXT NOT NULL,
    in_target      BOOLEAN NOT NULL,
    sample_weight  DOUBLE PRECISION NOT NULL,
    sample_u       DOUBLE PRECISION,
    sample_rank    INTEGER,
    end_type       TEXT,
    end_element_id TEXT,
    end_axis       TEXT,
    clicked        BOOLEAN,
    submitted      BOOLEAN,
    m_final        DOUBLE PRECISION,
    p_final        DOUBLE PRECISION,
    depth_px       DOUBLE PRECISION NULL,
    session_json   TEXT,
    PRIMARY KEY (run_id, bot_id)
);

-- 요소마다 결정 + 장부 (pipo.engine.walk emit 한 건 = 한 행). ev_idx = 엔진이 낸 순서.
-- unknown = 모름(null) 사실을 파라미터로 가정한 항목 (required / sensitive / destination ...)
-- participation = landing CTA 판정 이벤트(5_decide)만 참여 CTA면 TRUE, 아니면 FALSE. 그 밖 이벤트는 NULL
CREATE TABLE IF NOT EXISTS bot_event_log (
    run_id        TEXT NOT NULL,
    ev_idx        INTEGER NOT NULL,
    persona_uuid  TEXT NOT NULL,
    seq           INTEGER NOT NULL,
    phase         TEXT,
    element_id    TEXT,
    step          TEXT NOT NULL,
    outcome       TEXT,
    d_m           DOUBLE PRECISION NOT NULL,
    d_p           DOUBLE PRECISION NOT NULL,
    m_after       DOUBLE PRECISION NOT NULL,
    p_after       DOUBLE PRECISION NOT NULL,
    axis          TEXT,
    u             DOUBLE PRECISION,
    p             DOUBLE PRECISION,
    rule_id       TEXT,
    grade_rule_id TEXT,
    detail        TEXT,
    unknown       TEXT NULL,
    participation BOOLEAN NULL,
    PRIMARY KEY (run_id, persona_uuid, seq)
);

CREATE INDEX IF NOT EXISTS idx_profile_age ON persona_profile (pool_version, age);
CREATE INDEX IF NOT EXISTS idx_run_experiment ON simulation_run (experiment_id);

-- 옛 DB 맞추기: 처음 스키마 뒤에 더한 칸. 이미 있으면 그대로 (DuckDB·PostgreSQL 모두 받는 형)
-- 칸을 새로 더할 때는 위 CREATE TABLE과 여기 두 곳에 같이 적는다
ALTER TABLE page_element ADD COLUMN IF NOT EXISTS destination TEXT NULL;
ALTER TABLE bot ADD COLUMN IF NOT EXISTS depth_px DOUBLE PRECISION NULL;
ALTER TABLE bot_event_log ADD COLUMN IF NOT EXISTS unknown TEXT NULL;
ALTER TABLE bot_event_log ADD COLUMN IF NOT EXISTS participation BOOLEAN NULL;
ALTER TABLE persona_profile ADD COLUMN IF NOT EXISTS occupation TEXT NULL;
ALTER TABLE persona_profile ADD COLUMN IF NOT EXISTS marital_status TEXT NULL;
