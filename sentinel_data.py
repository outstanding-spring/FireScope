"""Sentinel Hub scene search and local comparison of Sentinel-2 observations."""

import math
import os
from datetime import datetime, timedelta, timezone
from io import BytesIO

import numpy as np
import requests
import tifffile
from PIL import Image

TOKEN_URL = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
CATALOG_URL = "https://sh.dataspace.copernicus.eu/catalog/v1/search"
PROCESS_URL = "https://sh.dataspace.copernicus.eu/process/v1"

EVALSCRIPT = """
//VERSION=3
function setup() {
  return {
    input: [{bands: ["B04", "B03", "B02", "B08", "B12", "SCL", "dataMask"]}],
    output: {bands: 7, sampleType: "FLOAT32"}
  };
}
function evaluatePixel(s) {
  return [s.B04, s.B03, s.B02, s.B08, s.B12, s.SCL, s.dataMask];
}
"""


class SentinelError(Exception):
    pass


def request_json(url, **kwargs):
    try:
        response = requests.post(url, timeout=45, **kwargs)
        if response.status_code != 200:
            raise SentinelError(f"Copernicus 요청 실패 (HTTP {response.status_code})")
        return response.json()
    except (requests.RequestException, ValueError):
        raise SentinelError("Copernicus 연결 또는 응답을 확인하세요.") from None


def access_token():
    client_id = os.getenv("COPERNICUS_CLIENT_ID", "").strip()
    secret = os.getenv("COPERNICUS_CLIENT_SECRET", "").strip()
    if not client_id or not secret:
        raise SentinelError("Copernicus Client ID와 Secret을 .env에 설정하세요.")
    data = request_json(TOKEN_URL, data={
        "grant_type": "client_credentials", "client_id": client_id, "client_secret": secret,
    })
    if not data.get("access_token"):
        raise SentinelError("Copernicus 인증 응답에 토큰이 없습니다.")
    return data["access_token"]


def bbox_2000m(lat, lon):
    half_lat = 1000 / 111320
    half_lon = 1000 / (111320 * max(0.01, math.cos(math.radians(lat))))
    return [lon - half_lon, lat - half_lat, lon + half_lon, lat + half_lat]


def iso_time(value):
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def find_scenes(token, bbox, start, end):
    if end <= start:
        return []
    result = request_json(CATALOG_URL, headers={"Authorization": f"Bearer {token}"}, json={
        "collections": ["sentinel-2-l2a"], "bbox": bbox,
        "datetime": f"{iso_time(start)}/{iso_time(end)}",
        "limit": 100, "filter": {"op": "<=", "args": [{"property": "eo:cloud_cover"}, 80]},
        "filter-lang": "cql2-json",
    })
    scenes = []
    for feature in result.get("features", []):
        props = feature.get("properties", {})
        try:
            date = datetime.fromisoformat(props["datetime"].replace("Z", "+00:00"))
            scenes.append((date, float(props.get("eo:cloud_cover", 100))))
        except (KeyError, ValueError, TypeError):
            continue
    return scenes


def process_scene(token, bbox, date):
    # A narrow interval keeps the comparison tied to the selected acquisition.
    payload = {
        "input": {
            "bounds": {"bbox": bbox, "properties": {"crs": "http://www.opengis.net/def/crs/OGC/1.3/CRS84"}},
            "data": [{"type": "sentinel-2-l2a", "dataFilter": {
                "timeRange": {"from": iso_time(date - timedelta(minutes=1)),
                              "to": iso_time(date + timedelta(minutes=1))},
                "mosaickingOrder": "leastCC",
            }}],
        },
        "output": {"width": 256, "height": 256, "responses": [
            {"identifier": "default", "format": {"type": "image/tiff"}}
        ]},
        "evalscript": EVALSCRIPT,
    }
    try:
        response = requests.post(PROCESS_URL, json=payload, headers={
            "Authorization": f"Bearer {token}", "Accept": "image/tiff",
        }, timeout=60)
        if response.status_code != 200:
            raise SentinelError(f"위성영상 처리 실패 (HTTP {response.status_code})")
        array = tifffile.imread(BytesIO(response.content))
    except (requests.RequestException, ValueError, OSError):
        raise SentinelError("위성영상 응답을 읽지 못했습니다.") from None
    if array.shape == (7, 256, 256):
        array = np.moveaxis(array, 0, -1)
    if array.shape != (256, 256, 7):
        raise SentinelError("위성영상 밴드 형식을 확인할 수 없습니다.")
    return array


def choose_scene(token, bbox, start, end, before):
    scenes = find_scenes(token, bbox, start, end)
    # Prefer nearby acquisitions with less cloud cover.
    anchor = end if before else start
    scenes.sort(key=lambda s: abs((s[0] - anchor).total_seconds()) / 86400 + s[1] / 8)
    best = None
    for date, cloud in scenes[:3]:
        array = process_scene(token, bbox, date)
        scl, mask = array[:, :, 5], array[:, :, 6] > 0
        clear = mask & np.isin(scl, [4, 5, 6, 7])
        land = mask & np.isin(scl, [4, 5]) & ((array[:, :, 3] + array[:, :, 4]) > 0)
        candidate = {"date": date.isoformat(), "cloud": cloud, "array": array,
                     "clear": clear, "land": land}
        if best is None or land.mean() > best["land"].mean():
            best = candidate
        if land.mean() >= 0.8:
            break
    return best


def rgb_image(scene):
    rgb = np.clip(scene["array"][:, :, :3] * 2.5, 0, 1) ** (1 / 2.2)
    rgba = np.concatenate([rgb, scene["clear"][:, :, None]], axis=2)
    return Image.fromarray((rgba * 255).astype("uint8"), "RGBA")


def dnbr_image(before, after):
    def nbr(scene):
        nir, swir = scene["array"][:, :, 3], scene["array"][:, :, 4]
        return np.divide(nir - swir, nir + swir, out=np.zeros_like(nir), where=(nir + swir) > 0)
    delta = nbr(before) - nbr(after)
    valid = before["land"] & after["land"]
    # Blue for negative change, white near zero, orange/red for positive change.
    strength = np.clip(np.abs(delta) / 0.8, 0, 1)[:, :, None]
    target = np.where((delta >= 0)[:, :, None], [190, 42, 24], [35, 100, 190])
    rgb = 255 * (1 - strength) + target * strength
    rgba = np.concatenate([rgb, valid[:, :, None] * 255], axis=2)
    return Image.fromarray(rgba.astype("uint8"), "RGBA"), float(valid.mean())


def load_comparison(lat, lon, observed_iso):
    observed = datetime.fromisoformat(observed_iso).astimezone(timezone.utc)
    now = datetime.now(timezone.utc)
    token = access_token()
    bbox = bbox_2000m(lat, lon)
    before = choose_scene(token, bbox, observed - timedelta(days=60), observed, True)
    after = choose_scene(token, bbox, observed, min(now, observed + timedelta(days=30)), False)
    result = {}
    for name, scene in (("before", before), ("after", after)):
        if scene:
            result[name] = {"image": rgb_image(scene), "date": scene["date"],
                            "cloud": scene["cloud"], "clear_fraction": float(scene["clear"].mean())}
    if before and after:
        result["dnbr"], result["valid_fraction"] = dnbr_image(before, after)
    return result
