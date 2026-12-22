"""Collect a timestamped FIRMS snapshot for reproducible portfolio analysis."""

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from firms_data import FirmsError, REGIONS, fetch_firms


def main():
    parser = argparse.ArgumentParser(description="NASA FIRMS 관측 기록 저장")
    parser.add_argument("--region", choices=list(REGIONS), default="한반도 남부")
    parser.add_argument("--days", type=int, choices=range(1, 11), default=3)
    args = parser.parse_args()
    load_dotenv()
    try:
        frame = fetch_firms(os.getenv("FIRMS_MAP_KEY", "").strip(), REGIONS[args.region], args.days)
    except FirmsError as exc:
        parser.exit(1, f"{exc}\n")
    stamp = datetime.now(timezone.utc)
    directory = Path("data") / stamp.strftime("%Y%m%dT%H%M%SZ")
    directory.mkdir(parents=True, exist_ok=True)
    frame.to_csv(directory / "observations.csv", index=False, encoding="utf-8-sig")
    metadata = {
        "collected_utc": stamp.isoformat(),
        "source": "NASA FIRMS VIIRS_NOAA20_NRT",
        "region": args.region,
        "bounds_west_south_east_north": REGIONS[args.region],
        "days": args.days,
        "observation_count": len(frame),
        "source_url": "https://firms.modaps.eosdis.nasa.gov/",
    }
    (directory / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{directory}: 관측 지점 {len(frame):,}개 저장")


if __name__ == "__main__":
    main()
