"""Korea Forest Service wildfire occurrence statistics."""

import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from urllib.parse import unquote
from zoneinfo import ZoneInfo

import requests

KST = ZoneInfo("Asia/Seoul")
FOREST_URL = "https://apis.data.go.kr/1400000/forestStusService/getfirestatsservice"


class ForestError(Exception):
    pass


def parse_occurrence(item):
    fields = {child.tag.lower(): (child.text or "").strip() for child in item}
    try:
        occurred = datetime.fromisoformat(
            f"{int(fields['startyear']):04d}-{int(fields['startmonth']):02d}-"
            f"{int(fields['startday']):02d}T{fields['starttime']}"
        ).replace(tzinfo=KST)
    except (KeyError, ValueError):
        return None
    address = " ".join(fields.get(name, "") for name in (
        "locsi", "locgungu", "locmenu", "locdong", "locbunji"
    ) if fields.get(name))
    return {
        "occurred": occurred,
        "address": address or "주소 미상",
        "cause": fields.get("firecause") or "미상",
        "area": fields.get("damagearea") or "미상",
    }


def fetch_forest_events(key, start_date, end_date):
    if not key:
        raise ForestError("공공데이터포털 인증키가 필요합니다.")
    results = []
    for page in range(1, 11):
        params = {
            "ServiceKey": unquote(key),
            "numOfRows": 100,
            "pageNo": page,
            "searchStDt": start_date,
            "searchEdDt": end_date,
        }
        try:
            response = requests.get(FOREST_URL, params=params, timeout=25)
            if response.status_code != 200:
                raise ForestError(f"산림청 API 응답 오류 (HTTP {response.status_code})")
            root = ET.fromstring(response.content)
        except (requests.RequestException, ET.ParseError):
            raise ForestError("산림청 API 연결 또는 응답 형식을 확인하세요.") from None
        code = root.findtext(".//resultCode")
        if root.tag == "OpenAPI_ServiceResponse" or (code and code.strip() not in {"0", "00"}):
            raise ForestError("산림청 API가 요청을 승인하지 않았습니다. 인증키와 활용신청 상태를 확인하세요.")
        items = root.findall(".//items/item")
        results.extend(event for item in items if (event := parse_occurrence(item)) is not None)
        if len(items) < 100:
            break
    return sorted(results, key=lambda event: event["occurred"], reverse=True)


def fetch_recent_forest_events(key, limit=10):
    end = datetime.now(KST).date()
    events = []
    for _ in range(12):
        start = end - timedelta(days=29)
        events.extend(fetch_forest_events(key, start.strftime("%Y%m%d"), end.strftime("%Y%m%d")))
        if len(events) >= limit:
            break
        end = start - timedelta(days=1)
    return sorted(events, key=lambda event: event["occurred"], reverse=True)[:limit]
