---
name: google-sheets-handler
description: 구글 시트의 데이터를 빠르고 정확하게 조회 및 수정한다. 안전한 쓰기 트랜잭션(임시→검증→커밋), 완료 게이트(필수 필드 검증), 재시도 루틴, 메타데이터 저장 원칙을 포함해 빈 값이 본 범위에 기록되거나 성공으로 처리되지 않도록 보장한다.
---

## 개요

이 스킬은 사용자가 제공한 `credentials.json` 파일을 활용하여 특정 구글 시트의 데이터를 1분 이내에 정확하게 조회하고, 요청에 따라 수정 작업을 수행합니다. 데이터 보안과 개인정보 보호를 최우선으로 고려하며, 사용자가 이해하기 쉬운 말투로 안내합니다.

또한, 외부 데이터(예: 주가/경제지표) 결과를 시트에 반영할 때도 “안전한 쓰기 트랜잭션”과 “완료 게이트”를 적용하여 불완전/빈 값이 운영 범위에 남지 않도록 합니다.

## 사용 시기

- 구글 시트의 데이터를 빠르게 조회해야 할 때
- 구글 시트의 데이터를 수정해야 할 때
- 외부 조회 결과를 시트에 반영해야 할 때(예: 전날 종가 기록)
- 데이터 보안과 개인정보 보호가 중요한 경우
- 사용자가 시트 ID를 모르고 “시트명(제목)”만 알고 있을 때

## 핵심 원칙

- 데이터 보안: 모든 작업은 안전한 방식으로 수행되며, 개인정보 보호를 최우선으로 고려합니다.
- 정확성: 모든 조회 및 수정 작업은 높은 성공률을 목표로 합니다.
- 사용자 친화적: 사용자가 이해하기 쉬운 말투로 안내하며, 기술적인 질문에도 전문적으로 답변합니다.
- 무결성 보장: 필수 필드가 비어있거나 형식이 잘못된 결과는 절대 본 범위에 커밋하지 않습니다.

## 단계별 절차

### 1. `credentials.json` 파일 준비

사용자는 구글 API 콘솔에서 `credentials.json` 파일을 다운로드하여 준비합니다. 이 파일은 구글 시트 API에 접근하기 위한 인증 정보를 포함하고 있습니다.

### 1.1 서비스 계정 접근 권한(공유) 확인 (중요)

- 서비스 계정은 권한이 “자동으로” 생기지 않습니다.
- 조회/수정 대상 스프레드시트(파일)에서, 서비스 계정 이메일(예: `...@...gserviceaccount.com`)에 공유(뷰어/편집자)가 되어 있어야 합니다.

### 2. 스크립트 실행

`scripts/sheet_handler.py` 스크립트를 실행하여 구글 시트에 접근합니다. 이 스크립트는 `credentials.json` 파일을 사용하여 인증을 수행합니다.

#### 2.0 실행 예시(권장)

```bash
# 1) 시트명(제목)으로 열기 (ID를 몰라도 됨)
python3 scripts/sheet_handler.py --sheet "Your Google Sheet Name"

# 2) 스프레드시트 URL로 열기
python3 scripts/sheet_handler.py --sheet "https://docs.google.com/spreadsheets/d/<SPREADSHEET_ID>/edit"

# 3) 스프레드시트 ID로 열기
python3 scripts/sheet_handler.py --sheet "<SPREADSHEET_ID>"

# 4) 워크시트(탭) 이름 지정
python3 scripts/sheet_handler.py --sheet "Your Google Sheet Name" --worksheet "Sheet1"

# 5) 헤더 행을 명시(자동 탐지가 애매할 때)
python3 scripts/sheet_handler.py --sheet "Your Google Sheet Name" --header-row 27
```

### 2.1 시트 식별자 입력 가이드 (ID를 몰라도 됨)

이 스킬은 사용자가 입력한 값을 아래 우선순위로 해석합니다.

- 스프레드시트 URL: `.../spreadsheets/d/<ID>` 형태에서 ID를 추출해 엽니다.
- 스프레드시트 ID: 보통 20자 이상인 영숫자/`_`/`-` 문자열을 ID로 간주해 엽니다.
- 시트명(제목): Drive에서 접근 가능한 스프레드시트 목록을 조회한 뒤, 제목을 매칭해 엽니다.

제목이 중복되거나 유사 후보가 여러 개면, 후보(제목 + ID)를 출력하므로 다음 시도에서 ID로 지정하면 빠르게 해결됩니다.

### 2.2 헤더(컬럼명) 자동 탐지 원칙 (형식이 제각각인 시트 대응)

현실의 시트는 다음처럼 “표가 1행부터 시작하지 않는” 경우가 많습니다.

- 상단에 안내/설명 영역이 있고, 실제 표는 중간 행부터 시작
- 헤더 행에 빈 칸이 있거나, 같은 컬럼명이 반복(중복)
- 표 좌측에 공백 열이 있거나(예: A열 비고정), 데이터 영역이 오른쪽에서 시작

이 스킬은 기본적으로 전체 값을 읽은 뒤 헤더로 보이는 행을 자동 탐지하고, 다음 보정도 수행합니다.

- 헤더 셀이 비어 있으면 `col_1`, `col_2`…처럼 자동 이름을 부여
- 헤더가 중복되면 `제목`, `제목_2`…처럼 중복을 해소

자동 탐지가 애매하면 `--header-row`로 헤더 행을 강제 지정하는 것을 권장합니다.

### 2.3 OAuth Scopes 설정 원칙 (실패의 1순위 원인)

스코프가 누락되거나 잘못 설정되면, API 호출 이력이 남더라도 실제 데이터 조회/수정이 `insufficient authentication scopes` / 403 등으로 실패할 수 있습니다.

- 조회 전용(권장 기본):
  - `https://www.googleapis.com/auth/spreadsheets.readonly`
  - (시트명(제목) 매칭/목록 조회가 필요하면 필수) `https://www.googleapis.com/auth/drive.readonly`
- 수정 필요 시:
  - `https://www.googleapis.com/auth/spreadsheets`
  - (시트명(제목) 매칭/파일 탐색이 필요하면) `https://www.googleapis.com/auth/drive`

특히 다음 두 생성자는 스코프 적용 방식이 다릅니다.

- `Credentials.from_service_account_file(..., scopes=scopes)`
- `Credentials.from_service_account_info(..., scopes=scopes)` (scopes 인자 누락 금지)

## 3. 안전한 쓰기 트랜잭션(임시→검증→커밋)

외부 조회 결과를 시트에 반영할 때는 다음 순서를 반드시 따른다. 목적은 “빈 값/불완전 데이터가 본 범위에 남지 않게 하는 것”.

1) 임시 기록:
- 숨김 탭 `tmp_prices`(권장) 또는 임시 범위 `tmp!A:Z`에 먼저 기록한다.
- 함께 저장할 메타데이터 필드(권장):
  - stock_name, stock_code, closing_price, record_date, record_date_kst, queried_at_utc, data_source, command_used, mapping_source, resolution_note, status

2) 임시 검증:
- 방금 쓴 임시 범위를 다시 읽어 다음을 확인한다.
  - 필수 필드 존재: closing_price, record_date
  - closing_price가 숫자형으로 파싱 가능한가
  - record_date가 YYYY-MM-DD 형식이며(KST 기준), 공란 아님

3) 본 커밋:
- 검증 통과 시에만 운영 범위(target_range, 예: `prices!A:Z`)로 반영한다.
- 커밋 후 임시 범위를 정리(삭제 또는 최근 성공 로그로 보존)한다.

4) 실패 시 롤백:
- 본 범위는 변경하지 않는다.
- 임시 범위를 정리하고, 실패 사유와 재현 가능한 힌트를 사용자에게 전달한다.

## 4. 완료 게이트(성공/실패 판정 규칙)

- 성공 반환 조건(모두 충족):
  - closing_price와 record_date가 모두 채워져 있고 형식 검증 통과
  - 본 범위 커밋까지 완료됨
- 위 조건 미충족 시:
  - 절대 성공으로 리턴하지 말 것
  - status=failed로 마킹하고 상세 reason/code/message를 포함하여 반환
  - 시트에는 쓰지 않거나(임시 범위는 정리), 운영 범위에는 반영하지 않음

권장 오류 코드 예시:
- INPUT_MISSING, QUERY_EMPTY_RESULT, NETWORK_ERROR, MAPPING_AMBIGUOUS, DEPENDENCY_NOT_FOUND, VALIDATION_FAILED

## 5. 재시도 루틴(사용자 “다시 시도” 입력 시)

- 순서:
  1) 임시/캐시 정리: temp_range, `tmp_prices` 탭 등 임시 데이터 삭제/초기화
  2) 외부 의존성 재확인(필요 시): 의존 스킬/스크립트 경로가 접근 가능한지 재점검
  3) 강제 재조회 플래그로 외부 조회 모듈에 전달(캐시 무시)
  4) 결과가 비어있으면 시트 미기록 + 사용자에게 원인을 구조화 안내
     - 원인 템플릿: [스킬/스크립트 미탐], [네트워크 오류], [종목 매핑 실패], [API 응답 비정상]
- 재시도 성공 시에만 3. 트랜잭션 커밋 수행

## 6. 메타데이터 저장 원칙(추적 가능성)

- record_date_kst: KST 기준 YYYY-MM-DD
- queried_at_utc: ISO8601(UTC)
- data_source: 예) naver_stock
- command_used: 실제 실행한 명령(재현을 위해 필수)
- mapping_source/resolution_note: 종목명→코드 해석 시 출처/메모
- status: success | failed | needs_confirmation

## 7. 외부 의존성 사전 점검 훅(옵션)

오케스트레이션 단계에서 외부 조회 스킬/스크립트를 사용할 경우, 시트에 쓰기 전에 접근 가능성을 미리 확인한다. 예시 체크 순서:
- /skills/localhost/local/<skill_name>
- /skills/<skill_name>
- 조직 표준 Git URL 또는 사용자가 제공한 Git URL

모두 실패 시 즉시 중단하고, status=failed와 함께 경로/Git URL 확인을 요청한다. 시트에는 값을 기록하지 않는다.

## 8. 데이터 조회 및 수정(기본 기능)

- 데이터 조회: 특정 구글 시트의 데이터를 조회합니다. 조회된 데이터는 사용자가 이해하기 쉽게 출력됩니다.
- 데이터 수정: 요청에 따라 구글 시트의 데이터를 수정합니다. 모든 수정 작업은 정확성을 보장하기 위해 위 “쓰기 트랜잭션”과 “완료 게이트”를 따른 후 수행합니다.

## 추가 파일

- `scripts/sheet_handler.py`: 구글 시트의 데이터를 조회하고 수정하는 스크립트입니다. `credentials.json` 파일을 사용하여 인증을 수행합니다.

## 예시 (스코프 적용이 빠지지 않게)

```python
from google.oauth2.service_account import Credentials
import gspread

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    # 필요 시만:
    # "https://www.googleapis.com/auth/drive.readonly",
]

creds = Credentials.from_service_account_info(service_account_info, scopes=SCOPES)
client = gspread.authorize(creds)
```

## 자주 발생하는 문제(빠른 점검)

- 목록은 나오는데 원하는 시트가 없다:
  - 서비스 계정 이메일이 해당 스프레드시트에 공유되어 있는지 확인하세요.
- 목록 조회에서 403이 난다:
  - `drive.readonly`(또는 `drive`) 스코프가 빠졌을 가능성이 큽니다.
- 제목 매칭이 애매하다:
  - 출력된 후보의 ID로 다시 지정하면 즉시 해결됩니다.
- 헤더가 이상해서 레코드 변환이 깨진다(컬럼명이 비어있거나 안내문이 헤더로 잡힘):
  - `--header-row`로 실제 헤더 행을 지정해 보세요. (예: `--header-row 27`)
- 외부 결과를 썼는데 빈 값이 운영 범위에 남았다:
  - 반드시 임시→검증→커밋 절차를 따르고, 완료 게이트에서 필수 필드 검사를 수행해야 합니다.
