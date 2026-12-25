"""NASA FIRMS observations and clearly labeled sample data."""

from io import StringIO
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests


REGIONS = {
    "한반도 남부": (124.0, 33.0, 132.0, 39.0),
    "동해안": (128.0, 35.0, 130.5, 38.7),
    "수도권": (125.8, 36.7, 127.9, 38.1),
    "충청·전라": (125.5, 34.0, 128.0, 37.4),
    "경상": (127.5, 34.4, 130.0, 37.2),
}


class FirmsError(Exception):
    """An error safe to display without exposing the API key."""


def prepare_observations(frame: pd.DataFrame) -> pd.DataFrame:
    required = {"latitude", "longitude", "acq_date", "acq_time"}
    if not required.issubset(frame.columns):
        raise FirmsError("FIRMS 응답 형식을 확인할 수 없습니다.")
    frame = frame.copy()
    for column in ("latitude", "longitude", "frp"):
        if column not in frame:
            frame[column] = float("nan")
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    times = pd.to_numeric(frame["acq_time"], errors="coerce").astype("Int64")
    time_text = times.astype("string").str.zfill(4)
    frame["observed_utc"] = pd.to_datetime(
        frame["acq_date"].astype(str) + " " + time_text.str[:2] + ":" + time_text.str[2:],
        utc=True, errors="coerce",
    )
    frame["observed_kst"] = frame["observed_utc"].dt.tz_convert("Asia/Seoul")
    if "confidence" not in frame:
        frame["confidence"] = ""
    if "satellite" not in frame:
        frame["satellite"] = "알 수 없음"
    return frame.dropna(subset=["latitude", "longitude", "observed_utc"]).sort_values(
        "observed_utc", ascending=False
    ).reset_index(drop=True)


def _fetch_firms_window(key: str, bounds: tuple, days: int, start_date=None,
                        source="VIIRS_NOAA21_NRT") -> pd.DataFrame:
    area = ",".join(str(value) for value in bounds)
    url = f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/{key}/{source}/{area}/{days}"
    if start_date:
        url += f"/{start_date.isoformat()}"
    try:
        response = requests.get(url, timeout=30)
    except requests.RequestException:
        raise FirmsError("NASA FIRMS에 연결하지 못했습니다. 네트워크 상태를 확인하세요.") from None
    if response.status_code != 200:
        raise FirmsError(f"NASA FIRMS 요청이 실패했습니다 (HTTP {response.status_code}).") from None
    body = response.text.strip()
    if not body or body.lower().startswith("no data"):
        return pd.DataFrame()
    try:
        frame = pd.read_csv(StringIO(body))
    except (ValueError, pd.errors.ParserError):
        raise FirmsError("FIRMS 응답을 읽지 못했습니다. MAP_KEY와 요청 조건을 확인하세요.") from None
    if "latitude" not in frame.columns:
        raise FirmsError("FIRMS 응답을 확인하세요. MAP_KEY 또는 API 요청 한도를 확인해야 할 수 있습니다.")
    return prepare_observations(frame)


def fetch_firms(key: str, bounds: tuple, days: int,
                source="VIIRS_NOAA21_NRT") -> pd.DataFrame:
    if not key:
        raise FirmsError("FIRMS MAP_KEY가 설정되지 않았습니다.")
    if days < 1:
        raise FirmsError("조회 기간은 1일 이상이어야 합니다.")
    # NASA accepts at most five days per Area API request.
    if days <= 5:
        return _fetch_firms_window(key, bounds, days, source=source)
    today = datetime.now(timezone.utc).date()
    frames = []
    remaining = days
    end = today
    while remaining:
        size = min(5, remaining)
        start = end - timedelta(days=size - 1)
        frame = _fetch_firms_window(key, bounds, size, start, source)
        if not frame.empty:
            frames.append(frame)
        remaining -= size
        end = start - timedelta(days=1)
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True).drop_duplicates(
        subset=["latitude", "longitude", "observed_utc", "satellite"]
    ).sort_values("observed_utc", ascending=False).reset_index(drop=True)


def sample_observations(bounds: tuple, days: int) -> pd.DataFrame:
    """Synthetic examples for UI exploration. Never presented as observations."""
    now = pd.Timestamp.now(tz="UTC")
    locations = [
        (37.75, 128.90, 18.2, "h"), (37.72, 128.85, 9.7, "n"),
        (36.35, 128.65, 12.4, "n"), (35.52, 128.12, 5.6, "n"),
        (36.78, 127.42, 7.1, "h"), (35.94, 127.32, 3.8, "n"),
        (37.12, 129.18, 14.9, "h"), (34.82, 127.57, 4.3, "n"),
    ]
    rows = []
    for i, (lat, lon, frp, confidence) in enumerate(locations):
        time = now - pd.Timedelta(hours=(i + 1) * 2)
        if bounds[0] <= lon <= bounds[2] and bounds[1] <= lat <= bounds[3]:
            rows.append({
                "latitude": lat, "longitude": lon, "frp": frp,
                "confidence": confidence, "satellite": "N21",
                "acq_date": time.strftime("%Y-%m-%d"), "acq_time": time.strftime("%H%M"),
            })
    return prepare_observations(pd.DataFrame(rows)) if rows else pd.DataFrame()
