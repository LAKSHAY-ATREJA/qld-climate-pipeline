"""Data-quality checks run after every build. Any failure fails the pipeline.

Each check is a SQL query that returns the *offending* rows (zero rows means
pass), so a failure message can show real examples - the same idea as dbt
tests or Great Expectations, without the dependency.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class Check:
    name: str
    sql: str
    severity: str = "error"  # "warn" checks are reported but do not fail the run


def checks(today: date | None = None, max_staleness_days: int = 10) -> list[Check]:
    today = today or date.today()
    oldest_ok = (today - timedelta(days=max_staleness_days)).isoformat()
    return [
        Check("stg_unique_location_day",
              "SELECT location_key, obs_date, COUNT(*) n FROM stg_daily_weather "
              "GROUP BY 1, 2 HAVING n > 1"),
        Check("stg_not_null_keys",
              "SELECT * FROM stg_daily_weather WHERE location_key IS NULL OR obs_date IS NULL"),
        Check("stg_min_not_above_max",
              "SELECT * FROM stg_daily_weather WHERE temp_min_c > temp_max_c"),
        Check("stg_every_location_has_data",
              "SELECT s.location_key FROM seed_locations s "
              "LEFT JOIN stg_daily_weather w USING (location_key) "
              "GROUP BY s.location_key HAVING COUNT(w.obs_date) = 0"),
        Check("raw_implausible_values",  # nulled in staging; surface them here
              "SELECT * FROM raw_daily_weather WHERE temp_max_c NOT BETWEEN -10 AND 55 "
              "OR temp_min_c NOT BETWEEN -15 AND 45 OR precip_mm NOT BETWEEN 0 AND 1000",
              severity="warn"),
        Check("stg_missing_temperature_share_below_5pct",
              "SELECT location_key, AVG(temp_max_c IS NULL) share FROM stg_daily_weather "
              "GROUP BY 1 HAVING share > 0.05",
              severity="warn"),
        Check("freshness",
              f"SELECT location_key, MAX(obs_date) latest FROM stg_daily_weather "
              f"GROUP BY 1 HAVING latest < '{oldest_ok}'",
              severity="warn"),
        Check("monthly_days_within_calendar",
              "SELECT * FROM fct_monthly_climate WHERE days_observed > 31 OR days_observed < 1"),
        Check("hot_spells_at_least_three_days",
              "SELECT * FROM fct_hot_spells WHERE length_days < 3 OR end_date < start_date"),
    ]


@dataclass
class Result:
    check: Check
    failing_rows: int
    examples: list[dict]

    @property
    def passed(self) -> bool:
        return self.failing_rows == 0


def run_checks(conn: sqlite3.Connection, today: date | None = None) -> list[Result]:
    results = []
    for check in checks(today):
        rows = conn.execute(check.sql).fetchall()
        results.append(Result(check, len(rows), [dict(r) for r in rows[:3]]))
    return results


def failed(results: list[Result]) -> list[Result]:
    return [r for r in results if not r.passed and r.check.severity == "error"]
