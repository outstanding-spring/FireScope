"""Wildfire incidents from the Ministry of the Interior and Safety data platform."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

KST = ZoneInfo("Asia/Seoul")
SAFETY_URL = "https://www.safetydata.go.kr/V2/api/DSSP-IF-10346"


class SafetyDataError(Exception):
    pass


def _local_datetime(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace("/", "-"))
        return parsed.replace(tzinfo=KST) if parsed.tzinfo is None else parsed.astimezone(KST)
    except ValueError:
        return None


def parse_safety_event(row):
    occurred = _local_datetime(row.get("FRSTFR_GNT_DT"))
    if occurred is None:
        return None
    lat, lon = None, None
    try:
        y, x = float(row["FRSTFR_PSTN_YCRD"]), float(row["FRSTFR_PSTN_XCRD"])
        if 32 <= y <= 39 and 124 <= x <= 132:
            lat, lon = y, x
    except (KeyError, TypeError, ValueError):
        pass
    return {
        "id": str(row.get("FRSTFR_INFO_ID") or ""), "source": "행안부 산불정보",
        "occurred": occurred, "address": row.get("FRSTFR_DCLR_ADDR") or "주소 미상",
        "cause": row.get("FRSTFR_OCRN_CS_DTL_CN") or "미상",
        "area": row.get("GRS_FRSTFR_DAM_AREA") or "미상", "lat": lat, "lon": lon,
    }


def _request_safety(key, start, page, page_size):
    if not key:
        raise SafetyDataError("행안부 산불정보 서비스 키가 필요합니다.")
    params = {"serviceKey": key, "returnType": "json", "pageNo": page,
              "numOfRows": page_size, "startDt": start.strftime("%Y%m%d")}
    try:
        response = requests.get(SAFETY_URL, params=params, timeout=30)
        if response.status_code != 200:
            raise SafetyDataError(f"행안부 산불정보 응답 오류 (HTTP {response.status_code})")
        data = response.json()
    except (requests.RequestException, ValueError):
        raise SafetyDataError("행안부 산불정보 연결 또는 응답 형식을 확인하세요.") from None
    header = data.get("header") or {}
    if str(header.get("resultCode", "")) not in {"0", "00"}:
        raise SafetyDataError("행안부 산불정보 API 승인 상태와 서비스 키를 확인하세요.")
    body = data.get("body") or []
    if not isinstance(body, list):
        raise SafetyDataError("행안부 산불정보 목록 형식을 확인하세요.")
    try:
        total = int(data.get("totalCount", len(body)))
    except (TypeError, ValueError):
        total = len(body)
    return body, total


def fetch_safety_events(key, start, end, page=1, page_size=10):
    # The API supports startDt and returns newest first. Locate the end of the
    # requested range using the count of records after it.
    _, total_since_start = _request_safety(key, start, 1, 1)
    _, newer = _request_safety(key, end + timedelta(days=1), 1, 1)
    total = max(0, total_since_start - newer)
    offset = newer + (page - 1) * page_size
    if (page - 1) * page_size >= total:
        return [], total
    api_page, skip = divmod(offset, page_size)
    rows, _ = _request_safety(key, start, api_page + 1, page_size)
    if skip:
        following, _ = _request_safety(key, start, api_page + 2, page_size)
        rows += following
    events = [event for row in rows[skip:skip + page_size] if isinstance(row, dict)
              and (event := parse_safety_event(row)) is not None
              and start <= event["occurred"].date() <= end]
    events.sort(key=lambda event: event["occurred"], reverse=True)
    return events, total
