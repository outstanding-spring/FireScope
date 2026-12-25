"""Local South Korean district boundaries for filtering and approximate addresses."""

import json
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def district_names():
    """Return the bundled administrative district names used by point lookup."""
    path = Path(__file__).parent / "data" / "kr_sig.geojson"
    with path.open(encoding="utf-8") as source:
        features = json.load(source)["features"]
    return tuple(sorted({feature["properties"]["FULL_NM"] for feature in features
                         if feature.get("properties", {}).get("FULL_NM")}))


@lru_cache(maxsize=1)
def _districts():
    path = Path(__file__).parent / "data" / "kr_sig.geojson"
    with path.open(encoding="utf-8") as source:
        features = json.load(source)["features"]
    districts = []
    for feature in features:
        geometry = feature["geometry"]
        polygons = geometry["coordinates"]
        if geometry["type"] == "Polygon":
            polygons = [polygons]
        elif geometry["type"] != "MultiPolygon":
            continue
        for rings in polygons:
            outer = rings[0]
            bounds = (min(p[0] for p in outer), min(p[1] for p in outer),
                      max(p[0] for p in outer), max(p[1] for p in outer))
            districts.append((bounds, rings, feature["properties"]["FULL_NM"]))
    return districts


def _inside_ring(lon, lat, ring):
    inside = False
    previous = ring[-1]
    for current in ring:
        x1, y1 = previous[:2]
        x2, y2 = current[:2]
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            inside = not inside
        previous = current
    return inside


@lru_cache(maxsize=100000)
def district_address(lat, lon):
    """Return a district name for a point inside the bundled boundaries, or None."""
    for (west, south, east, north), rings, name in _districts():
        if west <= lon <= east and south <= lat <= north:
            if _inside_ring(lon, lat, rings[0]) and not any(
                _inside_ring(lon, lat, hole) for hole in rings[1:]
            ):
                return name
    return None


def filter_korean_observations(frame):
    if frame.empty:
        return frame
    names = [district_address(float(lat), float(lon))
             for lat, lon in zip(frame["latitude"], frame["longitude"])]
    result = frame.assign(district=names)
    return result.loc[result["district"].notna()].reset_index(drop=True)
