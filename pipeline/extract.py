"""Extract: pull daily weather from the Open-Meteo historical archive API.

Responses are written unchanged to ``data/raw/<location>/<start>_<end>.json``.
Keeping the raw landing zone immutable means any later bug in parsing or
modelling can be fixed and replayed without calling the API again.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import date
from pathlib import Path

from .config import ARCHIVE_URL, DAILY_VARIABLES, RAW_DIR, TIMEZONE, Location

log = logging.getLogger(__name__)


class ExtractError(RuntimeError):
    pass


def build_params(location: Location, start: date, end: date) -> dict:
    if end < start:
        raise ValueError(f"end {end} is before start {start}")
    return {
        "latitude": location.latitude,
        "longitude": location.longitude,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "daily": ",".join(DAILY_VARIABLES),
        "timezone": TIMEZONE,
    }


def fetch(location: Location, start: date, end: date, session=None, retries: int = 4, backoff: float = 2.0) -> dict:
    """GET with exponential backoff on network errors, 429 and 5xx."""
    import requests  # lazy: tests and offline runs never need it

    session = session or requests.Session()
    params = build_params(location, start, end)
    for attempt in range(1, retries + 1):
        try:
            response = session.get(ARCHIVE_URL, params=params, timeout=30)
        except requests.RequestException as exc:
            error = f"network error: {exc}"
        else:
            if response.status_code == 200:
                payload = response.json()
                validate_payload(payload)
                return payload
            if response.status_code not in (429, 500, 502, 503, 504):
                raise ExtractError(f"{location.key}: HTTP {response.status_code}: {response.text[:200]}")
            error = f"HTTP {response.status_code}"
        if attempt == retries:
            raise ExtractError(f"{location.key}: giving up after {retries} attempts ({error})")
        wait = backoff ** attempt
        log.warning("%s: %s, retrying in %.0fs", location.key, error, wait)
        time.sleep(wait)
    raise AssertionError("unreachable")


def validate_payload(payload: dict) -> None:
    """Fail fast if the API changes shape, before anything is written."""
    daily = payload.get("daily")
    if not isinstance(daily, dict) or "time" not in daily:
        raise ExtractError("response has no daily.time array")
    n = len(daily["time"])
    for variable in DAILY_VARIABLES:
        if variable not in daily:
            raise ExtractError(f"response is missing daily.{variable}")
        if len(daily[variable]) != n:
            raise ExtractError(f"daily.{variable} has {len(daily[variable])} values, expected {n}")


def save_raw(location: Location, start: date, end: date, payload: dict, raw_dir: Path = RAW_DIR) -> Path:
    target = raw_dir / location.key / f"{start.isoformat()}_{end.isoformat()}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, separators=(",", ":")))
    tmp.replace(target)  # atomic rename: never leave half-written raw files
    return target


def extract(locations, start: date, end: date, raw_dir: Path = RAW_DIR, session=None) -> list[Path]:
    paths = []
    for location in locations:
        payload = fetch(location, start, end, session=session)
        paths.append(save_raw(location, start, end, payload, raw_dir))
        log.info("%s: %d days saved", location.key, len(payload["daily"]["time"]))
    return paths
