"""NOAA-21 FIRMS observations around official wildfire incidents."""

import math
from datetime import date, datetime, timedelta, timezone
from io import StringIO

import pandas as pd
import requests

from firms_data import FirmsError, _fetch_firms_window

SOURCES = ("VIIRS_NOAA21_NRT", "VIIRS_NOAA21_SP")


def _availability(key):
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
        return {
            row["data_id"]: (pd.Timestamp(row["min_date"]).date(), pd.Timestamp(row["max_date"]).date())
            for _, row in availability.iterrows()
        }
    except (requests.RequestException, ValueError, KeyError, pd.errors.ParserError):
        raise FirmsError("FIRMS 제공 기간을 확인하지 못했습니다.") from None


def _event_window(occurred):
    center = occurred.astimezone(timezone.utc)
    return center - timedelta(hours=24), center + timedelta(hours=24)


def fetch_noaa21_for_events(key, event_specs, bounds):
    """Fetch one regional NOAA-21 window covering the supplied incidents."""
    ranges = _availability(key)
    days_needed = set()
    for _, _, occurred in event_specs:
        start, end = _event_window(occurred)
        day = start.date()
        while day <= end.date():
            days_needed.add(day)
            day += timedelta(days=1)

    by_source = {source: [] for source in SOURCES}
    unavailable = []
    for day in sorted(days_needed):
        source = next((name for name in SOURCES
                       if name in ranges and ranges[name][0] <= day <= ranges[name][1]), None)
        if source is None:
            unavailable.append(day.isoformat())
        else:
            by_source[source].append(day)

    frames = []
    for source, days in by_source.items():
        index = 0
        while index < len(days):
            chunk = [days[index]]
            index += 1
            while index < len(days) and days[index] == chunk[-1] + timedelta(days=1) and len(chunk) < 5:
                chunk.append(days[index])
                index += 1
            data = _fetch_firms_window(key, bounds, len(chunk), chunk[0], source=source)
            if not data.empty:
                frames.append(data.assign(source=source))

    if not frames:
        return pd.DataFrame(), unavailable
    frame = pd.concat(frames, ignore_index=True)
    frame = frame.drop_duplicates(subset=["latitude", "longitude", "observed_utc", "satellite"])
    return frame, unavailable


def match_incident_firms(frame, lat, lon, occurred):
    """Keep positive-FRP NOAA-21 observations within 10 km and +/-24 hours."""
    if frame.empty:
        return frame.copy()
    start, end = _event_window(occurred)
    distance = 111.32 * ((frame["latitude"] - lat) ** 2 +
                         ((frame["longitude"] - lon) * math.cos(math.radians(lat))) ** 2) ** 0.5
    matches = frame[(distance <= 10) & (frame["observed_utc"] >= start) &
                    (frame["observed_utc"] <= end) & (frame["frp"].fillna(0) > 0)].copy()
    matches["distance_km"] = distance.loc[matches.index]
    return matches.sort_values("observed_utc", ascending=False)


def fetch_incident_firms(key, lat, lon, occurred):
    """Fetch NOAA-21 observations for one incident."""
    start, end = _event_window(occurred)
    lat_delta = 10000 / 111320
    lon_delta = lat_delta / math.cos(math.radians(lat))
    bounds = (lon - lon_delta, lat - lat_delta, lon + lon_delta, lat + lat_delta)
    frame, unavailable = fetch_noaa21_for_events(key, ((lat, lon, occurred),), bounds)
    return match_incident_firms(frame, lat, lon, occurred), unavailable
