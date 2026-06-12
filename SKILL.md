---
name: google-sheets-handler
description: 구글 시트의 데이터를 빠르고 정확하게 조회 및 수정하는 스킬입니다. 데이터 보안과 개인정보 보호를 최우선으로 고려합니다.
---

## 개요

이 스킬은 서비스 계정 `credentials.json` 파일(경로 우선순위 적용)을 활용하여 구글 시트 데이터를 정확하게 조회하고, 필요 시 수정합니다. 최소 권한(기본 읽기 전용), 안전한 로깅, 지수 백오프 재시도, 요청 타임아웃, 대용량 배치 읽기를 제공합니다.

## 설치(의존성)

- Python 3.9+
- 설치 방법
  - `python3 -m venv .venv && source .venv/bin/activate`
  - `pip install -r requirements.txt` (gspread, google-auth, tenacity 포함)

## 인증/보안

- 자격증명 경로 우선순위
  1) CLI: `--credentials PATH`
  2) 환경변수: `GOOGLE_APPLICATION_CREDENTIALS`
  3) 현재 디렉터리의 `./credentials.json`(기본)
- 최소 권한 기본값 유지: `--mode readonly`
  - 읽기 전용 스코프: spreadsheets.readonly + drive.readonly (제목 검색용)
  - `--mode readwrite` 사용 시 경고 로그 출력(필요 시에만 사용)
- 로그 민감정보 비노출: 파일 경로만 로그에 남기고, 파일 내용/토큰은 출력하지 않습니다.

## CLI 사용법

기본 실행(헤더 자동 탐지, 읽기 전용):
- `python3 scripts/sheet_handler.py --sheet "Your Google Sheet Name"`

주요 옵션(기본값):
- `--credentials PATH` 자격증명 경로(기본: env 또는 ./credentials.json)
- `--mode {readonly,readwrite}` 접근 모드(기본: readonly)
- `--timeout-sec INT` 단일 요청 타임아웃(초, 기본: 30)
- `--retry INT` 재시도 횟수(429/5xx만, 기본: 5)
- `--batch-size INT` 배치 행 크기(read_rows_in_batches용, 기본: 1000)
- `--verbose` 상세 로그
- `--worksheet NAME` 워크시트 이름(미지정 시 첫 번째 시트)
- `--header-row N` 헤더 행(1부터, 미지정 시 자동 탐지)
- `--max-scan-rows N` 헤더 자동 탐지 스캔 최대 행(기본: 200)
- `--max-records N` 출력/검증 샘플 최대 행(기본: 50)

예시:
- 제목으로 열기(읽기 전용):
  - `python3 scripts/sheet_handler.py --sheet "Your Google Sheet Name" --mode readonly --verbose`
- URL 또는 ID로 열기:
  - `python3 scripts/sheet_handler.py --sheet "https://docs.google.com/spreadsheets/d/<ID>/edit"`
  - `python3 scripts/sheet_handler.py --sheet "<SPREADSHEET_ID>"`
- 헤더 행 명시:
  - `python3 scripts/sheet_handler.py --sheet "Your Google Sheet Name" --header-row 27`

## 대용량 대응(읽기 배치)

- `read_rows_in_batches(worksheet, start_row=1, batch_size=1000, timeout_sec=30, retry_attempts=5)` 제너레이터 제공
  - A1 범위(`"1:1000"`, `"1001:2000"` ...)로 나눠서 읽어 전체 로딩을 피합니다.

## 에러 핸들링/UX

- 스프레드시트 미발견(404): ID/URL이 정확한지 확인
- 권한 없음(403): 대상 파일이 서비스 계정 이메일과 공유되었는지 확인(뷰어/편집자)
- 제목 중복/유사 후보 다수: 후보를 표(제목/ID/URL)로 출력 → 표시된 ID로 재시도 권장
- 429/5xx: 자동 재시도(지수 백오프 + 지터). 지속 실패 시 타임아웃/네트워크 점검

## OAuth Scopes 원칙(요약)

- 읽기 전용(기본):
  - `https://www.googleapis.com/auth/spreadsheets.readonly`
  - `https://www.googleapis.com/auth/drive.readonly` (제목 검색/목록 조회용)
- 쓰기 필요 시:
  - `https://www.googleapis.com/auth/spreadsheets`
  - `https://www.googleapis.com/auth/drive`

생성자 사용 예:
- `Credentials.from_service_account_file(..., scopes=scopes)`
- `Credentials.from_service_account_info(..., scopes=scopes)`

## 내부 동작 요약

- 모든 주요 gspread 호출은 tenacity로 래핑되어 429/5xx에서 재시도, 403/404는 즉시 실패
- 요청 단위 타임아웃(`--timeout-sec`) 적용
- 헤더 자동 탐지 + 중복/공백 헤더 보정, 레코드 변환

## 자주 발생하는 문제(빠른 점검)

- 목록은 나오는데 원하는 시트가 없다 → 서비스 계정 이메일에 공유되었는지 확인
- 목록 조회 403 → drive.readonly(또는 drive) 스코프 누락 가능성 큼
- 제목 매칭이 애매 → 출력된 후보 표에서 ID를 선택해 다시 시도
- 헤더 인식 이상 → `--header-row`로 실제 헤더 행 지정(예: `--header-row 27`)
