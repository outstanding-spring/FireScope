"""FIRMS observations around a selected official incident."""

import math
from datetime import timedelta, timezone
from io import StringIO

import pandas as pd
import requests

from firms_data import FirmsError, _fetch_firms_window


def fetch_incident_firms(key, lat, lon, occurred):
    if not key:
        raise FirmsError("NASA FIRMS MAP_KEY가 설정되지 않았습니다.")
    try:
        response = requests.get(
            f"https://firms.modaps.eosdis.nasa.gov/api/data_availability/csv/{key}/all",
            timeout=30,
        )
        if response.status_code != 200:
            raise FirmsError(f"FIRMS 제공 기간 조회 실패 (HTTP {response.status_code})")
        availability = pd.read_csv(StringIO(response.text))
        ranges = {
            row["data_id"]: (pd.Timestamp(row["min_date"]).date(), pd.Timestamp(row["max_date"]).date())
            for _, row in availability.iterrows()
        }
    except (requests.RequestException, ValueError, KeyError, pd.errors.ParserError):
        raise FirmsError("FIRMS 제공 기간을 확인하지 못했습니다.") from None

    center = occurred.astimezone(timezone.utc)
    start, end = center - timedelta(hours=24), center + timedelta(hours=24)
    lat_delta = 10000 / 111320
    lon_delta = lat_delta / math.cos(math.radians(lat))
    bounds = (lon - lon_delta, lat - lat_delta, lon + lon_delta, lat + lat_delta)
    day, last = start.date(), end.date()
    frames, unavailable = [], []
    while day <= last:
        source = next((name for name in ("VIIRS_NOAA20_NRT", "VIIRS_NOAA20_SP")
                       if name in ranges and ranges[name][0] <= day <= ranges[name][1]), None)
        if source:
            data = _fetch_firms_window(key, bounds, 1, day, source=source)
            if not data.empty:
                data = data.assign(source=source)
                frames.append(data)
        else:
            unavailable.append(day.isoformat())
        day += timedelta(days=1)
    if not frames:
        return pd.DataFrame(), unavailable
    frame = pd.concat(frames, ignore_index=True)
    distance = 111.32 * ((frame["latitude"] - lat) ** 2 +
                        ((frame["longitude"] - lon) * math.cos(math.radians(lat))) ** 2) ** 0.5
    frame = frame[(distance <= 10) & (frame["observed_utc"] >= start) &
                  (frame["observed_utc"] <= end)].copy()
    frame["distance_km"] = distance.loc[frame.index]
    return frame.sort_values("observed_utc", ascending=False), unavailable
