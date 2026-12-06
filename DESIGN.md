---
name: PIPO
description: 단일 분석을 시작하고 결과를 읽는 작업 화면
colors:
  lime: "#c6f24a"
  lime-dark: "#d4ff63"
  paper: "#f8f9f5"
  panel: "#ffffff"
  ink: "#20251c"
  sub: "#535e49"
  line: "#d6ddce"
  paper-dark: "#171717"
  panel-dark: "#202020"
  ink-dark: "#f4f4f4"
  sub-dark: "#bcbcbc"
  line-dark: "#414141"
typography:
  headline:
    fontFamily: "Pretendard, Malgun Gothic, sans-serif"
    fontSize: "32px"
    fontWeight: 550
    lineHeight: 1.35
    letterSpacing: "-0.035em"
  body:
    fontFamily: "Pretendard, Malgun Gothic, sans-serif"
    fontSize: "16px"
    lineHeight: 1.7
  label:
    fontSize: "14px"
    fontWeight: 600
rounded:
  control: "4px"
  workspace: "8px"
spacing:
  compact: "12px"
  section: "28px"
components:
  button-primary:
    backgroundColor: "{colors.lime}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    height: "46px"
---

# PIPO 화면 기준

## Overview

리포트에서 확정한 중립 검정·라임 정체성을 작업 화면에 연결. 사용자가 HTML을 올리고 대상을 설정하는 일을 먼저 인식할 수 있는 단일 작업 영역.

## Colors

라임은 분석 시작 등 주요 행동에 사용. 바탕·설명·경계는 중립 단계로 구분. 시스템의 밝은/어두운 모드에 맞춰 조정. 보고서 내부 토큰은 기존 report_view.py 기준을 유지하며 shell.py는 보고서 내용을 덮어쓰지 않음.

## Typography

한글을 읽기 쉬운 산세리프 한 계열. 제목32px·영역18px·라벨14px·안내13px. 모바일 제목27px. 긴 안내는 본문보다 작게 두되 대비 유지. 장식용 대문자·과도한 제목 크기·서로 다른 글꼴 조합을 추가하지 않음.

## Layout

최대 폭1080px. 데스크톱은 업로드와 대상 설정을 나란히 배치하고 아래에서 선택 요약과 시작 버튼 제공. 모바일은 업로드→주제→타깃→시작 순으로 이어짐. 파일 준비 안내와 이전 결과는 접힌 영역. 가로 넘침 없이 세로 스크롤 허용.

## Elevation & Depth

그림자·그라데이션 없이 배경 단계와 1px 경계로 구분. 기존 보고서의 평면 구성 유지.

## Shapes

작업 영역8px, 입력·버튼4px. 이는 작업 화면에만 적용하며 기존 리포트의 직각 구조는 변경하지 않음.

## Components

네이티브 업로드·콤보박스·범위 입력 사용. 주요 버튼은 필요한 입력 전 비활성화하고 이유를 설명. 분석 중 임의의 퍼센트나 예측 시간을 만들지 않고 진행 상태 제공. 오류는 입력을 유지하고 해결 방법 안내. 파일 형식·크기 안내는 툴팁 없이 확인 가능.

## 화면 문구

제목은 내용을 바로 알 수 있는 짧은 명사구로 작성. 질문형 제목, 대화체 수사, 불필요한 부제는 사용하지 않음. 예: `사용자 행동 흐름`, `이탈 구간 상세`, `사용자별 행동 기록`. 안내는 필요한 행동만 짧게 설명. 중간점으로 항목을 나열하지 않고, 지표는 `30명 (60.0%)`처럼 수와 비율을 함께 표시. 독립된 정보는 줄이나 필드로 나누고, 관련 항목은 쉼표로 구분.

## Do's and Don'ts

- 입력·진행·오류·완료 상태를 우선 검토.
- 실제 분석 결과·페이지 캡처만 사용.
- 반복되는 홍보 카드, 가짜 지표, 장식용 배지·아이콘, 무의미한 모션 추가 금지.
- 이전 리포트 첨부·전후 비교 컨트롤을 되살리지 않음.
