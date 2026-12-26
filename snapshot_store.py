"""Persist the latest NASA FIRMS response as a selectable observation snapshot."""

import json
from datetime import datetime, timezone
from pathlib import Path
import re
from zoneinfo import ZoneInfo

import pandas as pd

from firms_data import prepare_observations


DATA_ROOT = Path(__file__).resolve().parent / "data"
SOURCE_URL = "https://firms.modaps.eosdis.nasa.gov/"


def _api_cache_dir(region, days, source):
    safe_region = "".join(char if char.isalnum() or char in "-_" else "_" for char in region)
    safe_source = re.sub(r"[^A-Za-z0-9_-]+", "_", source)
    return DATA_ROOT / f"api-cache_{safe_region}_{days}d_{safe_source}"


def _write(frame, directory, metadata):
    directory.mkdir(parents=True, exist_ok=True)
    if frame.empty and not len(frame.columns):
        frame = pd.DataFrame(columns=["latitude", "longitude", "acq_date", "acq_time",
                                      "frp", "confidence", "satellite"])
    csv_path = directory / "observations.csv"
    csv_temp = directory / "observations.csv.tmp"
    frame.to_csv(csv_temp, index=False, encoding="utf-8-sig")
    csv_temp.replace(csv_path)
    metadata_path = directory / "metadata.json"
    metadata_temp = directory / "metadata.json.tmp"
    metadata_temp.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    metadata_temp.replace(metadata_path)


def save_api_cache(frame, region, bounds, days, source):
    """Overwrite one latest-cache snapshot for a query instead of growing history."""
    saved = datetime.now(timezone.utc)
    metadata = {
        "storage_type": "api_cache",
        "collected_utc": saved.isoformat(),
        "label": f"API 최신 캐시 · {region} · {days}일 · {saved.astimezone(ZoneInfo('Asia/Seoul')).strftime('%Y-%m-%d %H:%M')} KST",
        "source": f"NASA FIRMS {source}",
        "region": region,
        "bounds_west_south_east_north": list(bounds),
        "days": days,
        "observation_count": len(frame),
        "source_url": SOURCE_URL,
    }
    directory = _api_cache_dir(region, days, source)
    _write(frame, directory, metadata)
    return directory / "metadata.json"


def load_fresh_api_cache(region, days, source, max_age_seconds=900):
    """Reuse a recent persisted query after a process restart when possible."""
    directory = _api_cache_dir(region, days, source)
    metadata_path = directory / "metadata.json"
    csv_path = directory / "observations.csv"
    if not metadata_path.exists() or not csv_path.exists():
        return None
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        saved = datetime.fromisoformat(metadata["collected_utc"])
        if saved.tzinfo is None:
            saved = saved.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - saved.astimezone(timezone.utc)).total_seconds()
        if metadata.get("storage_type") != "api_cache" or age > max_age_seconds or age < 0:
            return None
        raw = pd.read_csv(csv_path, encoding="utf-8-sig")
        return prepare_observations(raw), metadata
    except (OSError, ValueError, KeyError, pd.errors.EmptyDataError):
        return None
