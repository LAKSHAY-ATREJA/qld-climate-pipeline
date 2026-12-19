"""Load: parse raw JSON files into the warehouse (SQLite) idempotently.

``raw_daily_weather`` has primary key (location_key, obs_date). Loading the
same file twice, or overlapping date ranges, never duplicates rows: later
loads overwrite earlier ones (``INSERT ... ON CONFLICT DO UPDATE``). Every
load is recorded in ``etl_runs`` for lineage.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .config import DAILY_VARIABLES, LOCATIONS, LOCATIONS_BY_KEY

DDL = """
CREATE TABLE IF NOT EXISTS raw_daily_weather (
    location_key  TEXT NOT NULL,
    obs_date      TEXT NOT NULL,
    temp_max_c    REAL,
    temp_min_c    REAL,
    precip_mm     REAL,
    wind_max_kmh  REAL,
    source_file   TEXT NOT NULL,
    loaded_at     TEXT NOT NULL,
    PRIMARY KEY (location_key, obs_date)
);
CREATE TABLE IF NOT EXISTS seed_locations (
    location_key TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    region       TEXT NOT NULL,
    latitude     REAL NOT NULL,
    longitude    REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS etl_runs (
    run_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT NOT NULL,
    source_file TEXT NOT NULL,
    rows_loaded INTEGER NOT NULL
);
"""


def connect(db_path: str | Path) -> sqlite3.Connection:
    if str(db_path) != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(DDL)
    seed_locations(conn)
    return conn


def seed_locations(conn: sqlite3.Connection) -> None:
    with conn:
        conn.executemany(
            "INSERT OR REPLACE INTO seed_locations VALUES (?, ?, ?, ?, ?)",
            [(l.key, l.name, l.region, l.latitude, l.longitude) for l in LOCATIONS],
        )


def parse_payload(location_key: str, payload: dict) -> list[dict]:
    """Turn Open-Meteo's column-oriented ``daily`` block into one row per day."""
    if location_key not in LOCATIONS_BY_KEY:
        raise ValueError(f"unknown location {location_key!r}")
    daily = payload["daily"]
    rows = []
    for i, day in enumerate(daily["time"]):
        row = {"location_key": location_key, "obs_date": day}
        for api_name, column in DAILY_VARIABLES.items():
            value = daily[api_name][i]
            row[column] = float(value) if value is not None else None
        rows.append(row)
    return rows


def load_file(conn: sqlite3.Connection, path: Path) -> int:
    location_key = path.parent.name
    rows = parse_payload(location_key, json.loads(path.read_text()))
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    columns = ["location_key", "obs_date", *DAILY_VARIABLES.values()]
    updates = ", ".join(f"{c} = excluded.{c}" for c in [*DAILY_VARIABLES.values(), "source_file", "loaded_at"])
    sql = (
        f"INSERT INTO raw_daily_weather ({', '.join(columns)}, source_file, loaded_at) "
        f"VALUES ({', '.join('?' * (len(columns) + 2))}) "
        f"ON CONFLICT (location_key, obs_date) DO UPDATE SET {updates}"
    )
    with conn:
        conn.executemany(sql, [[r[c] for c in columns] + [path.name, now] for r in rows])
        conn.execute(
            "INSERT INTO etl_runs (started_at, source_file, rows_loaded) VALUES (?, ?, ?)",
            (now, f"{location_key}/{path.name}", len(rows)),
        )
    return len(rows)


def load_all(conn: sqlite3.Connection, raw_dir: Path) -> int:
    total = 0
    for path in sorted(raw_dir.glob("*/*.json")):
        total += load_file(conn, path)
    return total
