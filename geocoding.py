"""On-demand location lookup for public forest-fire addresses."""

import os
import threading
import time

import requests

_lock = threading.Lock()
_last_request = 0.0


class LocationError(Exception):
    pass


def _search(query):
    global _last_request
    endpoint = os.getenv("NOMINATIM_SEARCH_URL", "https://nominatim.openstreetmap.org/search")
    with _lock:
        wait = 1.1 - (time.monotonic() - _last_request)
        if wait > 0:
            time.sleep(wait)
        try:
            response = requests.get(endpoint, params={
                "q": query, "format": "jsonv2", "countrycodes": "kr",
                "limit": 3, "addressdetails": 1,
            }, headers={"User-Agent": "FireScope/0.1 (local wildfire research dashboard)",
                        "Accept-Language": "ko"}, timeout=20)
            if response.status_code != 200:
                raise LocationError(f"주소 조회 실패 (HTTP {response.status_code})")
            data = response.json()
        except (requests.RequestException, ValueError):
            raise LocationError("주소 조회 서비스에 연결하지 못했습니다.") from None
        finally:
            _last_request = time.monotonic()
    return [{
        "lat": float(item["lat"]), "lon": float(item["lon"]),
        "label": item.get("display_name", query),
        "type": item.get("addresstype", item.get("type", "unknown")),
        "query": query,
    } for item in data if "lat" in item and "lon" in item]


def locate_address(address):
    if not address or address == "주소 미상":
        return []
    parts = address.split()
    cities = {"울산": "울산광역시", "부산": "부산광역시", "대구": "대구광역시",
              "인천": "인천광역시", "대전": "대전광역시", "서울": "서울특별시"}
    if parts[0] in cities:
        parts[0] = cities[parts[0]]
        if len(parts) > 1 and parts[1] in {"중", "동", "서", "남", "북"}:
            parts[1] += "구"
    if parts[-1].endswith(".0") and parts[-1][:-2].isdigit():
        parts[-1] = parts[-1][:-2]
    queries = [" ".join(parts)]
    if len(parts) > 2:
        queries.append(" ".join(parts[:-1]))
        queries.append(" ".join(parts[:2]))
    for query in dict.fromkeys(queries):
        found = _search(query)
        if found:
            return found
    return []
