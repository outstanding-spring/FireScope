"""Persistent local cache for official wildfire incident pages."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from safetydata_data import fetch_safety_events

CACHE_PATH = Path(__file__).parent / ".firescope" / "official_cache.sqlite3"


@contextmanager
def _connect():
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(CACHE_PATH, timeout=15)
    try:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS safety_pages (
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                page INTEGER NOT NULL,
                total INTEGER NOT NULL,
                events_json TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (start_date, end_date, page)
            )
        """)
        with connection:
            yield connection
    finally:
        connection.close()


def _decode(events_json):
    events = json.loads(events_json)
    for event in events:
        event["occurred"] = datetime.fromisoformat(event["occurred"])
    return events


def _read_page(start_date, end_date, page):
    with _connect() as connection:
        row = connection.execute(
            "SELECT total, events_json FROM safety_pages WHERE start_date=? AND end_date=? AND page=?",
            (start_date.isoformat(), end_date.isoformat(), page),
        ).fetchone()
    return (int(row[0]), _decode(row[1])) if row else None


def _write_page(start_date, end_date, page, total, events):
    payload = []
    for event in events:
        item = dict(event)
        item["occurred"] = item["occurred"].isoformat()
        payload.append(item)
    with _connect() as connection:
        connection.execute(
            "INSERT INTO safety_pages(start_date,end_date,page,total,events_json,updated_at) "
            "VALUES(?,?,?,?,?,?) ON CONFLICT(start_date,end_date,page) DO UPDATE SET "
            "total=excluded.total, events_json=excluded.events_json, updated_at=excluded.updated_at",
            (start_date.isoformat(), end_date.isoformat(), page, total,
             json.dumps(payload, ensure_ascii=False), datetime.now().astimezone().isoformat()),
        )


def get_safety_page(key, start_date, end_date, page):
    """Return a persistent page, fetching and saving it only on cache miss."""
    # TODO(deployment): Also cache returned page data in the user's browser for
    # repeat visits. Keep this shared server cache as the source for all users;
    # never send or store the API key in the browser.
    cached = _read_page(start_date, end_date, page)
    if cached is not None:
        total, events = cached
        return events, total, True
    events, total = fetch_safety_events(key, start_date, end_date, page)
    _write_page(start_date, end_date, page, total, events)
    return events, total, False
