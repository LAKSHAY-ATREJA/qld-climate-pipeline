"""Pipeline configuration: which places, which variables, where data lives."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("PIPELINE_DATA_DIR", ROOT / "data"))
RAW_DIR = DATA_DIR / "raw"
DB_PATH = Path(os.environ.get("PIPELINE_DB", DATA_DIR / "warehouse.db"))
MODELS_DIR = ROOT / "models"

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
TIMEZONE = "Australia/Brisbane"

# Open-Meteo daily variables -> warehouse column names
DAILY_VARIABLES = {
    "temperature_2m_max": "temp_max_c",
    "temperature_2m_min": "temp_min_c",
    "precipitation_sum": "precip_mm",
    "wind_speed_10m_max": "wind_max_kmh",
}


@dataclass(frozen=True)
class Location:
    key: str
    name: str
    latitude: float
    longitude: float
    region: str


LOCATIONS: tuple[Location, ...] = (
    Location("brisbane", "Brisbane", -27.4698, 153.0251, "South East Queensland"),
    Location("gold_coast", "Gold Coast", -28.0167, 153.4000, "South East Queensland"),
    Location("toowoomba", "Toowoomba", -27.5598, 151.9507, "Darling Downs"),
    Location("rockhampton", "Rockhampton", -23.3791, 150.5100, "Central Queensland"),
    Location("townsville", "Townsville", -19.2590, 146.8169, "North Queensland"),
    Location("cairns", "Cairns", -16.9186, 145.7781, "Far North Queensland"),
    Location("mount_isa", "Mount Isa", -20.7256, 139.4927, "North West Queensland"),
)

LOCATIONS_BY_KEY = {loc.key: loc for loc in LOCATIONS}
