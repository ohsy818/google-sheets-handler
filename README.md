# google-sheets-handler

구글 시트의 데이터를 빠르고 정확하게 조회/수정하는 스킬. 최소 권한, 안전한 로깅, 재시도/타임아웃, 대용량 배치 읽기 유틸을 제공합니다.

## 설치(의존성)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

요구사항: gspread, google-auth, tenacity

## 인증/보안

- 자격증명 경로 우선순위
  1) CLI: `--credentials PATH`
  2) 환경변수: `GOOGLE_APPLICATION_CREDENTIALS`
  3) 현재 디렉터리의 `./credentials.json`(기본)
- 최소 권한 기본값 유지: 기본 `--mode readonly` (스코프: spreadsheets.readonly + drive.readonly)
  - `--mode readwrite` 선택 시 경고 로그 출력. (스코프: spreadsheets + drive)
- 로그에 민감정보 비노출: 자격증명 "경로"만 노출하며, 파일 내용/토큰은 절대 출력하지 않습니다.

## 안정성(시간 제한/재시도)

- 모든 gspread/Google API 호출에 대해 지수 백오프 + 지터(tenacity) 재시도 적용
  - 총 5회 시도(`--retry`), 초기 대기 0.5s, 최대 대기 8s
  - 4xx(특히 403/404)는 즉시 실패, 429/5xx는 재시도
  - 요청 단위 타임아웃 기본 30s(`--timeout-sec`)

## 대용량 대응(읽기 배치)

- `read_rows_in_batches(worksheet, start_row=1, batch_size=1000)` 제너레이터 제공
  - 전체 시트를 한 번에 읽지 않고, 행 단위로 배치 조회 가능
  - 내부적으로 `worksheet.get("<rowStart>:<rowEnd>")` 범위 호출을 반복

## 에러 핸들링/UX

- 스프레드시트 미발견/권한없음/제목중복(여러 후보) 시 명확한 메시지와 해결 가이드 제공
- 제목 검색 시 다중 후보를 ID/URL과 함께 표로 요약해 보여주는 기능 포함

예: 후보 표
```
제목              | ID                                   | URL
------------------+--------------------------------------+-------------------------------------------------------------
Sales Dashboard   | 1AbcD...xyz                          | https://docs.google.com/spreadsheets/d/1AbcD...xyz
...
```

## CLI 사용법

```bash
python3 scripts/sheet_handler.py \
  --sheet "<제목|ID|URL>" \
  [--worksheet "워크시트명"] \
  [--header-row 1] \
  [--max-scan-rows 200] \
  [--max-records 50] \
  [--credentials ./path/to/credentials.json] \
  [--mode {readonly,readwrite}] \
  [--timeout-sec 30] \
  [--retry 5] \
  [--batch-size 1000] \
  [--verbose]
```

기본값: mode=readonly, timeout-sec=30, retry=5, batch-size=1000, verbose=False

### 예시 1: 제목으로 읽기(읽기전용)
```bash
python3 scripts/sheet_handler.py \
  --sheet "Your Google Sheet Name" \
  --mode readonly \
  --verbose
```

### 예시 2: ID로 배치 읽기
```bash
python3 - <<'PY'
from scripts.sheet_handler import read_rows_in_batches, build_client
from google.oauth2.service_account import Credentials
import gspread, os

cred_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "./credentials.json")
client = build_client(cred_path, mode="readonly")
sheet = client.open_by_key("<SPREADSHEET_ID>")
ws = sheet.sheet1
for rows in read_rows_in_batches(ws, start_row=1, batch_size=1000, timeout_sec=30, retry_attempts=5):
    print(f"Batch rows: {len(rows)}")
PY
```

### 예시 3: readwrite 모드로 업데이트
```bash
python3 scripts/sheet_handler.py \
  --sheet "<스프레드시트 ID>" \
  --worksheet "Sheet1" \
  --mode readwrite \
  --timeout-sec 30 --retry 5
# (예제 업데이트 코드는 스크립트 내 주석 참고: worksheet.update(...))
```

## 권한(공유) 체크리스트
- 대상 스프레드시트에서 서비스 계정 이메일(`...@...gserviceaccount.com`)을 뷰어/편집자로 공유했는지 확인
- 제목 매칭을 위해서는 Drive 목록 조회 권한이 필요합니다(`drive.readonly` 또는 `drive`)

## 자주 발생하는 오류와 해결 가이드
- 404 Not Found: 스프레드시트 ID/URL이 올바른지 확인, 또는 접근 권한 확인
- 403 Permission Denied: 서비스 계정에 공유되어 있는지, 스코프가 충분한지 확인
- 제목 중복/유사 후보 다수: 출력된 표에서 ID를 선택해 다시 시도
- 타임아웃: `--timeout-sec`를 늘리거나 네트워크 상태를 점검

## 변경 요약(하이라이트)
- 인증 경로 우선순위 추가(--credentials > env > ./credentials.json)
- 최소 권한 기본값(읽기전용) + readwrite 경고 로그
- tenacity 기반 재시도(429/5xx), 30s 타임아웃, 4xx(403/404) 즉시 실패
- 배치 행 읽기 유틸 제공: `read_rows_in_batches`
- CLI 옵션 추가: --credentials, --mode, --timeout-sec, --retry, --batch-size, --verbose
