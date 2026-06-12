from __future__ import annotations

import argparse
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from dataclasses import dataclass
from typing import Any, Callable, Generator, Iterable, Sequence

import gspread
from gspread.exceptions import APIError
from google.oauth2.service_account import Credentials
from tenacity import (
    Retrying,
    retry_if_exception,
    wait_exponential_jitter,
    stop_after_attempt,
)

# ===== Scopes (principle of least privilege) =====
SCOPES_READONLY_WITH_SEARCH = [
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    # 사용자가 "시트 ID"를 모르는 경우가 많아 제목으로 매칭하려면 Drive 조회 권한이 필요합니다.
    "https://www.googleapis.com/auth/drive.readonly",
]
SCOPES_EDIT_WITH_SEARCH = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

# ===== Utility: ID/URL helpers =====

def _normalize_title(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def _looks_like_spreadsheet_id(s: str) -> bool:
    # Google file IDs are URL-safe base64-ish strings; keep it permissive.
    return bool(re.fullmatch(r"[A-Za-z0-9_-]{20,}", s.strip()))


def _extract_spreadsheet_id(value: str) -> str | None:
    v = value.strip()
    m = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", v)
    if m:
        return m.group(1)
    if _looks_like_spreadsheet_id(v):
        return v
    return None

# ===== Retry/Timeout helpers =====

def _status_code_from_api_error(err: APIError) -> int | None:
    try:
        if hasattr(err, "response") and err.response is not None:
            return getattr(err.response, "status_code", None) or getattr(err.response, "status", None)
    except Exception:
        return None
    return None


def _is_retryable_exception(err: Exception) -> bool:
    # Retry on 429 and 5xx, network hiccups; do not retry on 403/404 and most 4xx.
    if isinstance(err, APIError):
        code = _status_code_from_api_error(err)
        if code in (403, 404):
            return False
        if code == 429:
            return True
        if code is not None and 500 <= int(code) < 600:
            return True
        # Unknown code from APIError: be conservative, do not retry.
        return False
    # Generic network timeouts from our wrapper
    if isinstance(err, FuturesTimeout):
        return True
    # Other transient I/O errors can be considered retryable if needed.
    return False


def _call_with_timeout(func: Callable[[], Any], timeout_sec: int) -> Any:
    # Run blocking API call in a worker thread with a per-attempt timeout.
    with ThreadPoolExecutor(max_workers=1) as ex:
        fut = ex.submit(func)
        return fut.result(timeout=timeout_sec)


def call_api_with_retries(label: str, func: Callable[[], Any], *, timeout_sec: int, retry_attempts: int) -> Any:
    """Call Google API/gspread function with retry + timeout.

    - Exponential backoff + jitter
    - Per-attempt timeout
    - Retries on 429/5xx; immediate fail on 403/404
    """
    for attempt in Retrying(
        wait=wait_exponential_jitter(initial=0.5, max=8.0),
        stop=stop_after_attempt(max(1, retry_attempts)),
        retry=retry_if_exception(_is_retryable_exception),
        reraise=True,
    ):
        with attempt:
            return _call_with_timeout(func, timeout_sec)

# ===== Auth helpers =====

def _resolve_credentials_path(cli_path: str | None) -> str:
    # Priority: CLI --credentials > env GOOGLE_APPLICATION_CREDENTIALS > ./credentials.json
    if cli_path:
        return cli_path
    env_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    if env_path:
        return env_path
    return os.path.join(os.getcwd(), "credentials.json")


def build_client(credentials_path: str, mode: str) -> gspread.Client:
    # mode: "readonly" | "readwrite"
    scopes = SCOPES_READONLY_WITH_SEARCH if mode == "readonly" else SCOPES_EDIT_WITH_SEARCH
    creds = Credentials.from_service_account_file(credentials_path, scopes=scopes)
    client = gspread.authorize(creds)
    return client

# ===== Drive listing and open helpers (with UX messages) =====

def _iter_spreadsheet_files(client: gspread.Client, *, timeout_sec: int, retry_attempts: int) -> Iterable[dict[str, Any]]:
    return call_api_with_retries(
        "list_spreadsheet_files",
        lambda: list(client.list_spreadsheet_files()),
        timeout_sec=timeout_sec,
        retry_attempts=retry_attempts,
    )


def format_candidates_table(items: list[tuple[str, str]]) -> str:
    # items: [(title, id)]
    if not items:
        return "(후보 없음)"
    def mk_url(fid: str) -> str:
        return f"https://docs.google.com/spreadsheets/d/{fid}" if fid else ""
    rows = [(str(n), str(i), mk_url(str(i))) for n, i in items]
    name_w = max(len(n) for n, _, _ in rows)
    id_w = max(len(i) for _, i, _ in rows)
    url_w = max(len(u) for _, _, u in rows)
    lines = [
        f"{'제목'.ljust(name_w)} | {'ID'.ljust(id_w)} | {'URL'.ljust(url_w)}",
        f"{'-'*name_w}-+-{'-'*id_w}-+-{'-'*url_w}",
    ]
    for n, i, u in rows:
        lines.append(f"{n.ljust(name_w)} | {i.ljust(id_w)} | {u}")
    return "\n".join(lines)


def open_spreadsheet_smart(
    client: gspread.Client,
    sheet_name_or_id_or_url: str,
    *,
    timeout_sec: int,
    retry_attempts: int,
) -> gspread.Spreadsheet:
    sheet_id = _extract_spreadsheet_id(sheet_name_or_id_or_url)
    if sheet_id:
        return call_api_with_retries(
            "open_by_key",
            lambda: client.open_by_key(sheet_id),
            timeout_sec=timeout_sec,
            retry_attempts=retry_attempts,
        )

    target = _normalize_title(sheet_name_or_id_or_url)
    files = list(_iter_spreadsheet_files(client, timeout_sec=timeout_sec, retry_attempts=retry_attempts))
    if not files:
        raise RuntimeError(
            "접근 가능한 스프레드시트를 찾지 못했습니다. "
            "서비스 계정 이메일이 대상 스프레드시트에 공유되어 있는지(보기 또는 편집) 확인해 주세요."
        )

    def get_title(f: dict[str, Any]) -> str:
        return str(f.get("name") or f.get("title") or "")

    exact_matches = [f for f in files if _normalize_title(get_title(f)) == target]
    if len(exact_matches) == 1:
        return call_api_with_retries(
            "open_by_key",
            lambda: client.open_by_key(exact_matches[0]["id"]),
            timeout_sec=timeout_sec,
            retry_attempts=retry_attempts,
        )
    if len(exact_matches) > 1:
        cands = [(get_title(f), f.get("id", "")) for f in exact_matches]
        table = format_candidates_table(cands)
        raise RuntimeError(
            "같은 제목의 스프레드시트가 여러 개 발견되었습니다. ID로 지정해 주세요.\n"
            + table
        )

    partial_matches = [f for f in files if target and target in _normalize_title(get_title(f))]
    if len(partial_matches) == 1:
        return call_api_with_retries(
            "open_by_key",
            lambda: client.open_by_key(partial_matches[0]["id"]),
            timeout_sec=timeout_sec,
            retry_attempts=retry_attempts,
        )

    # 매칭 실패(또는 다수) 시: 사용자가 다음 입력을 쉽게 할 수 있도록 후보를 표로 보여줍니다.
    candidates = sorted(((get_title(f), f.get("id", "")) for f in partial_matches[:20]), key=lambda x: _normalize_title(x[0]))
    if not candidates:
        sample = sorted(((get_title(f), f.get("id", "")) for f in files[:20]), key=lambda x: _normalize_title(x[0]))
        table = format_candidates_table([(name, fid) for name, fid in sample if name])
        raise RuntimeError(
            f"'{sheet_name_or_id_or_url}' 제목과 매칭되는 스프레드시트를 찾지 못했습니다.\n"
            "- 대상 스프레드시트가 서비스 계정 이메일과 공유되었는지 확인하세요.\n"
            "- 제목이 정확한지, 또는 스프레드시트 URL/ID로 다시 시도하세요.\n"
            f"접근 가능한 예시(최대 20개):\n{table}"
        )

    table = format_candidates_table([(name, fid) for name, fid in candidates if name])
    raise RuntimeError(
        f"'{sheet_name_or_id_or_url}' 제목과 유사한 스프레드시트가 여러 개입니다.\n"
        "- 더 정확한 제목이나 정확한 스프레드시트 ID로 지정해 주세요.\n"
        f"후보 목록:\n{table}"
    )

# ===== Parsing helpers =====

def _is_blank(s: str | None) -> bool:
    return s is None or str(s).strip() == ""


def _stringish_ratio(values: Sequence[str]) -> float:
    # Values already strings; treat numeric-like strings as not-stringish.
    if not values:
        return 0.0
    numeric_like = 0
    non_blank = 0
    for v in values:
        t = v.strip()
        if t == "":
            continue
        non_blank += 1
        if re.fullmatch(r"[-+]?(\d+(\.\d+)?|\.\d+)", t):
            numeric_like += 1
    if non_blank == 0:
        return 0.0
    return 1.0 - (numeric_like / non_blank)


def _dedupe_headers(headers: list[str]) -> list[str]:
    """
    Make headers unique, even when the original headers already contain suffix-like names.

    Example that breaks naive implementations:
      ["A", "A", "A_2"]  -> must become ["A", "A_2", "A_2_2"] (or similar), not ["A", "A_2", "A_2"].
    """
    used: set[str] = set()
    out: list[str] = []
    for h in headers:
        base = str(h)
        candidate = base
        if candidate not in used:
            used.add(candidate)
            out.append(candidate)
            continue

        # Suffix until we find a unique key.
        n = 2
        while True:
            candidate = f"{base}_{n}"
            if candidate not in used:
                used.add(candidate)
                out.append(candidate)
                break
            n += 1
    return out


def _normalize_header_cell(value: str | None, col_index_1based: int) -> str:
    if value is None:
        return f"col_{col_index_1based}"
    s = str(value).strip()
    if s == "":
        return f"col_{col_index_1based}"
    s = re.sub(r"\s+", " ", s)
    return s


@dataclass(frozen=True)
class TableParseResult:
    header_row_1based: int
    headers: list[str]
    records: list[dict[str, str]]


def _trim_rect(rows: list[list[str]]) -> list[list[str]]:
    """
    Trim leading/trailing all-blank columns based on full rectangular data.
    rows: list of rows (each row list of cells) already padded to equal width.
    """
    if not rows:
        return rows
    width = max((len(r) for r in rows), default=0)
    if width == 0:
        return rows
    padded = [r + [""] * (width - len(r)) for r in rows]
    non_blank_cols = [False] * width
    for r in padded:
        for i, v in enumerate(r):
            if str(v).strip() != "":
                non_blank_cols[i] = True
    if not any(non_blank_cols):
        return padded
    left = next(i for i, ok in enumerate(non_blank_cols) if ok)
    right = len(non_blank_cols) - 1 - next(i for i, ok in enumerate(reversed(non_blank_cols)) if ok)
    return [r[left : right + 1] for r in padded]


def detect_header_row_1based(values: list[list[str]], max_scan_rows: int = 200) -> int:
    """
    Heuristic header-row detector.
    - Works for sheets where the top has 안내/설명/빈행 and the table starts later.
    - Picks the row with many non-blank, mostly string-like, high uniqueness.
    """
    scan = values[: max_scan_rows if max_scan_rows > 0 else len(values)]
    best_row = 1
    best_score = float("-inf")
    for idx0, row in enumerate(scan):
        # ignore very short rows
        if not row:
            continue
        non_blank = [c for c in row if str(c).strip() != ""]
        if len(non_blank) < 2:
            continue
        # uniqueness among non-blank header candidates
        norm = [re.sub(r"\s+", " ", str(c)).strip().lower() for c in non_blank]
        uniq = len(set(norm))
        uniq_ratio = uniq / max(len(norm), 1)
        str_ratio = _stringish_ratio([str(c) for c in non_blank])
        # penalize obvious "안내/설명" rows that are usually one long cell
        long_cell = max((len(str(c).strip()) for c in non_blank), default=0)
        multi_col_bonus = 1.0 if len(non_blank) >= 4 else 0.0
        score = (len(non_blank) * 2.0) + (uniq_ratio * 3.0) + (str_ratio * 2.0) + multi_col_bonus - (long_cell / 80.0)
        if score > best_score:
            best_score = score
            best_row = idx0 + 1
    return best_row


def worksheet_to_records_smart(
    worksheet: gspread.Worksheet,
    *,
    header_row_1based: int | None = None,
    max_scan_rows: int = 200,
    max_records: int | None = None,
    timeout_sec: int = 30,
    retry_attempts: int = 5,
) -> TableParseResult:
    # Using get_all_values is more robust than get_all_records for messy headers.
    values = call_api_with_retries(
        "get_all_values",
        lambda: worksheet.get_all_values(),
        timeout_sec=timeout_sec,
        retry_attempts=retry_attempts,
    )
    if not values:
        return TableParseResult(header_row_1based=1, headers=[], records=[])

    header_row = header_row_1based or detect_header_row_1based(values, max_scan_rows=max_scan_rows)
    header_idx0 = max(0, min(header_row - 1, len(values) - 1))

    # Trim columns based on header + data block below it.
    rect = _trim_rect(values[header_idx0 :])
    header_cells = rect[0] if rect else []
    headers = [_normalize_header_cell(v, i + 1) for i, v in enumerate(header_cells)]
    headers = _dedupe_headers(headers)

    data_rows = rect[1:] if len(rect) > 1 else []
    records: list[dict[str, str]] = []
    for r in data_rows:
        if all(str(v).strip() == "" for v in r):
            continue
        rec = {headers[i]: (r[i] if i < len(r) else "") for i in range(len(headers))}
        records.append(rec)
        if max_records is not None and len(records) >= max_records:
            break

    return TableParseResult(header_row_1based=header_idx0 + 1, headers=headers, records=records)

# ===== Batch row reader =====

def read_rows_in_batches(
    worksheet: gspread.Worksheet,
    *,
    start_row: int = 1,
    batch_size: int = 1000,
    timeout_sec: int = 30,
    retry_attempts: int = 5,
) -> Generator[list[list[str]], None, None]:
    """
    Generator yielding row batches without loading whole worksheet in memory.
    Each yield is a list of rows (list[list[str]]). Uses A1 row ranges like "1:1000".
    Stops when an empty batch is returned.
    """
    if start_row < 1:
        start_row = 1
    current = start_row
    while True:
        end = current + max(1, batch_size) - 1
        range_a1 = f"{current}:{end}"
        rows = call_api_with_retries(
            "get_rows_batch",
            lambda: worksheet.get(range_a1),
            timeout_sec=timeout_sec,
            retry_attempts=retry_attempts,
        )
        if not rows:
            break
        yield rows
        # If fewer than batch_size rows returned, we may have reached the end.
        if len(rows) < batch_size:
            break
        current = end + 1

# ===== CLI =====

def main() -> None:
    parser = argparse.ArgumentParser(description="Google Sheets 조회/수정 핸들러 (헤더 자동 탐지 포함)")
    parser.add_argument("--sheet", required=True, help="스프레드시트 제목/ID/URL")
    parser.add_argument("--worksheet", default=None, help="워크시트 이름(미지정 시 첫 번째 시트)")
    parser.add_argument("--header-row", type=int, default=None, help="헤더 행 번호(1부터). 미지정 시 자동 탐지")
    parser.add_argument("--max-scan-rows", type=int, default=200, help="헤더 자동 탐지 시 스캔할 최대 행 수")
    parser.add_argument("--max-records", type=int, default=50, help="출력/검증용으로 최대 몇 행까지 변환할지")

    # New/updated options
    parser.add_argument("--credentials", default=None, help="서비스 계정 키 파일 경로. 미지정 시 $GOOGLE_APPLICATION_CREDENTIALS > ./credentials.json 순")
    parser.add_argument("--mode", choices=["readonly", "readwrite"], default="readonly", help="기본 readonly (최소 권한)")
    parser.add_argument("--timeout-sec", type=int, default=30, help="단일 요청 타임아웃(초)")
    parser.add_argument("--retry", type=int, default=5, help="재시도 횟수 (429/5xx만 재시도)")
    parser.add_argument("--batch-size", type=int, default=1000, help="배치 행 크기 (read_rows_in_batches용)")
    parser.add_argument("--verbose", action="store_true", help="상세 로그 출력")

    args = parser.parse_args()

    # Logging (no sensitive data). Only show credential PATH, never file contents.
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="[%(levelname)s] %(message)s")

    cred_path = _resolve_credentials_path(args.credentials)
    if not os.path.exists(cred_path):
        logging.error("자격증명 파일을 찾을 수 없습니다: %s", cred_path)
        logging.info("--credentials 로 경로를 지정하거나, GOOGLE_APPLICATION_CREDENTIALS 환경변수를 설정하세요.")
        raise SystemExit(2)
    logging.info("자격증명 경로: %s", cred_path)

    if args.mode == "readwrite":
        logging.warning("readwrite 모드로 실행합니다. 최소 권한 원칙에 유의하세요 (필요 시에만 사용).")

    client = build_client(cred_path, args.mode)

    # 사용자가 시트 ID를 모르는 경우를 대비해 "제목/ID/URL" 모두 받습니다.
    try:
        sheet = open_spreadsheet_smart(
            client,
            args.sheet,
            timeout_sec=args.timeout_sec,
            retry_attempts=args.retry,
        )
    except APIError as e:
        code = _status_code_from_api_error(e)
        if code == 403:
            logging.error("권한이 없습니다(403). 대상 스프레드시트가 서비스 계정 이메일과 공유되었는지 확인하세요.")
        elif code == 404:
            logging.error("스프레드시트를 찾지 못했습니다(404). ID/URL이 정확한지 확인하세요.")
        else:
            logging.error("스프레드시트 열기 실패: HTTP %s", code)
        raise

    worksheet = None
    if args.worksheet:
        try:
            worksheet = call_api_with_retries(
                "open_worksheet_by_title",
                lambda: sheet.worksheet(args.worksheet),
                timeout_sec=args.timeout_sec,
                retry_attempts=args.retry,
            )
        except APIError as e:
            code = _status_code_from_api_error(e)
            logging.error("워크시트 '%s' 열기 실패 (HTTP %s). 존재 여부와 권한을 확인하세요.", args.worksheet, code)
            raise
    else:
        worksheet = sheet.sheet1

    parsed = worksheet_to_records_smart(
        worksheet,
        header_row_1based=args.header_row,
        max_scan_rows=args.max_scan_rows,
        max_records=args.max_records,
        timeout_sec=args.timeout_sec,
        retry_attempts=args.retry,
    )

    print(f"헤더 행(1부터): {parsed.header_row_1based}")
    print(f"헤더 수: {len(parsed.headers)}")
    print(f"변환된 레코드 수(비어있는 행 제외): {len(parsed.records)}")
    if parsed.records:
        print("첫 레코드 미리보기:")
        # 너무 길어지지 않게 일부만 출력
        first = parsed.records[0]
        preview_keys = list(first.keys())[: min(10, len(first))]
        preview = {k: first[k] for k in preview_keys}
        print(preview)

    # 배치 읽기 예시(옵션): 요청 시 전체 로딩을 피할 수 있음
    # for batch in read_rows_in_batches(worksheet, start_row=1, batch_size=args.batch_size, timeout_sec=args.timeout_sec, retry_attempts=args.retry):
    #     process(batch)  # 사용자 처리 로직

    # 데이터 수정 예제 (수정 스코프로 변경 필요)
    # if args.mode == "readwrite":
    #     call_api_with_retries("update_cell", lambda: worksheet.update("B2", [["Updated Value"]]), timeout_sec=args.timeout_sec, retry_attempts=args.retry)

    print("데이터 조회 및 (필요 시) 수정이 완료되었습니다.")


if __name__ == "__main__":
    main()
