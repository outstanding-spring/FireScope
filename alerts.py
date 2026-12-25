"""Local FIRMS monitoring state and alerts for newly observed heat anomalies."""

import math
import os
import sqlite3
import time
from pathlib import Path

from dotenv import load_dotenv

from firms_data import FirmsError, REGIONS, fetch_firms
from korea_regions import district_address, district_names

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / ".firescope" / "monitor.db"
POLL_SECONDS = 15 * 60
MAX_AGE_SECONDS = 6 * 60 * 60
NEARBY_KM = 3
DISTRICTS = district_names()


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=15)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS watches (
            region TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0,
            initialized INTEGER NOT NULL DEFAULT 0, last_attempt REAL,
            last_success REAL, error TEXT
        );
        CREATE TABLE IF NOT EXISTS seen (
            region TEXT NOT NULL, observation_id TEXT NOT NULL, observed REAL NOT NULL,
            PRIMARY KEY (region, observation_id)
        );
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY, region TEXT NOT NULL, observed REAL NOT NULL,
            detected REAL NOT NULL, latitude REAL NOT NULL, longitude REAL NOT NULL,
            frp REAL, confidence TEXT, acknowledged INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS events_region_time ON events(region, observed);
        CREATE TABLE IF NOT EXISTS worker_status (
            id INTEGER PRIMARY KEY CHECK(id=1), heartbeat REAL NOT NULL
        );
    """)
    return db


def watches():
    db = connect()
    try:
        return {row["region"]: dict(row) for row in db.execute("SELECT * FROM watches")}
    finally:
        db.close()


def save_regions(regions):
    selected = set(regions) & set(DISTRICTS)
    db = connect()
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            existing = {row["region"]: row["enabled"] for row in db.execute("SELECT region, enabled FROM watches")}
            for region in selected:
                if not existing.get(region):
                    db.execute("""
                        INSERT INTO watches(region, enabled, initialized) VALUES (?, 1, 0)
                        ON CONFLICT(region) DO UPDATE SET enabled=1, initialized=0,
                        last_attempt=NULL, last_success=NULL, error=NULL
                    """, (region,))
            for region, enabled in existing.items():
                if enabled and region not in selected:
                    db.execute("UPDATE watches SET enabled=0 WHERE region=?", (region,))
    finally:
        db.close()


def distance_km(lat1, lon1, lat2, lon2):
    a, b = math.radians(lat1), math.radians(lat2)
    dlat, dlon = b - a, math.radians(lon2 - lon1)
    h = math.sin(dlat / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(dlon / 2) ** 2
    return 6371 * 2 * math.asin(min(1, math.sqrt(h)))


def _claim_due_regions(regions, force):
    now = time.time()
    due = []
    interval = 60 if force else POLL_SECONDS
    db = connect()
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            for region in regions:
                watch = db.execute("SELECT * FROM watches WHERE region=? AND enabled=1", (region,)).fetchone()
                if not watch or (watch["last_attempt"] and now - watch["last_attempt"] < interval):
                    continue
                db.execute("UPDATE watches SET last_attempt=? WHERE region=?", (now, region))
                due.append((region, bool(watch["initialized"])))
    finally:
        db.close()
    return now, due


def _process_region(region, frame, initialized, now):
    if frame.empty:
        region_frame = frame
    elif "district" in frame:
        region_frame = frame.loc[frame["district"] == region]
    else:
        region_frame = frame.loc[
            [district_address(float(row.latitude), float(row.longitude)) == region
             for row in frame.itertuples()]
        ]
    created = 0
    db = connect()
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            active = db.execute("SELECT enabled FROM watches WHERE region=?", (region,)).fetchone()
            if not active or not active["enabled"]:
                return None
            if not region_frame.empty:
                for _, row in region_frame.sort_values("observed_utc").iterrows():
                    observed = row["observed_utc"].timestamp()
                    lat, lon = float(row["latitude"]), float(row["longitude"])
                    satellite = str(row["satellite"])
                    observation_id = f"{satellite}|{int(observed)}|{lat:.5f}|{lon:.5f}"
                    inserted = db.execute(
                        "INSERT OR IGNORE INTO seen(region, observation_id, observed) VALUES (?, ?, ?)",
                        (region, observation_id, observed),
                    ).rowcount
                    confidence = str(row["confidence"]).lower()
                    if not inserted or not initialized or confidence not in {"n", "h"}:
                        continue
                    if not 0 <= now - observed <= MAX_AGE_SECONDS:
                        continue
                    nearby = db.execute(
                        "SELECT latitude, longitude FROM events WHERE region=? AND observed BETWEEN ? AND ?",
                        (region, observed - MAX_AGE_SECONDS, observed + MAX_AGE_SECONDS),
                    ).fetchall()
                    if any(distance_km(lat, lon, item["latitude"], item["longitude"]) <= NEARBY_KM for item in nearby):
                        continue
                    frp = float(row["frp"]) if row["frp"] == row["frp"] else None
                    db.execute("""
                        INSERT INTO events(region, observed, detected, latitude, longitude, frp, confidence)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (region, observed, now, lat, lon, frp, confidence))
                    created += 1
            db.execute("DELETE FROM seen WHERE region=? AND observed<?", (region, now - 7 * 86400))
            db.execute(
                "UPDATE watches SET initialized=1, last_success=?, error=NULL WHERE region=?",
                (now, region),
            )
        return {"region": region, "new_events": created, "baseline": not initialized}
    finally:
        db.close()


def poll_region(region, force=False):
    if region not in DISTRICTS:
        return None
    results = poll_enabled(force=force, regions=[region])
    return results[0] if results else None


def poll_enabled(force=False, regions=None):
    state = watches()
    selected = list(regions) if regions is not None else [
        region for region, watch in state.items() if watch["enabled"] and region in DISTRICTS
    ]
    selected = [region for region in selected if region in DISTRICTS]
    now, due = _claim_due_regions(selected, force)
    if not due:
        return []
    load_dotenv(ROOT / ".env")
    try:
        frame = fetch_firms(os.getenv("FIRMS_MAP_KEY", "").strip(), REGIONS["한반도 남부"], 2)
    except FirmsError as exc:
        db = connect()
        try:
            with db:
                db.executemany("UPDATE watches SET error=? WHERE region=?", [(str(exc), region) for region, _ in due])
        finally:
            db.close()
        return [{"region": region, "error": str(exc)} for region, _ in due]
    if not frame.empty:
        frame = frame.copy()
        frame["district"] = [district_address(float(row.latitude), float(row.longitude))
                             for row in frame.itertuples()]
    results = []
    for region, initialized in due:
        result = _process_region(region, frame, initialized, now)
        if result is not None:
            results.append(result)
    return results


def recent_events(limit=30):
    db = connect()
    try:
        return [dict(row) for row in db.execute(
            "SELECT * FROM events ORDER BY detected DESC, id DESC LIMIT ?", (limit,)
        ) if district_address(row["latitude"], row["longitude"]) is not None]
    finally:
        db.close()


def acknowledge():
    db = connect()
    try:
        with db:
            db.execute("UPDATE events SET acknowledged=1 WHERE acknowledged=0")
    finally:
        db.close()


def heartbeat():
    db = connect()
    try:
        with db:
            db.execute(
                "INSERT INTO worker_status(id, heartbeat) VALUES (1, ?) "
                "ON CONFLICT(id) DO UPDATE SET heartbeat=excluded.heartbeat", (time.time(),)
            )
    finally:
        db.close()


def worker_is_active():
    db = connect()
    try:
        row = db.execute("SELECT heartbeat FROM worker_status WHERE id=1").fetchone()
        return bool(row and time.time() - row["heartbeat"] < 150)
    finally:
        db.close()
