"""Tests run fully offline. Payloads are generated in Open-Meteo's response
shape (column-oriented ``daily`` arrays) so the real parsing code is exercised;
they are synthetic test data, not observations."""
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from pipeline import config
from pipeline.extract import ExtractError, build_params, fetch, save_raw, validate_payload
from pipeline.load import connect, load_all, load_file, parse_payload
from pipeline.quality import failed, run_checks
from pipeline.run import main
from pipeline.transform import build_order, discover, run_models

TODAY = date(2026, 12, 18)


def payload(start: date, temps_max, precip=None, temps_min=None):
    n = len(temps_max)
    days = [(start + timedelta(days=i)).isoformat() for i in range(n)]
    return {
        "latitude": -27.5,
        "longitude": 153.0,
        "timezone": config.TIMEZONE,
        "daily_units": {"time": "iso8601", "temperature_2m_max": "°C"},
        "daily": {
            "time": days,
            "temperature_2m_max": list(temps_max),
            "temperature_2m_min": list(temps_min) if temps_min else [t - 10 if t is not None else None for t in temps_max],
            "precipitation_sum": list(precip) if precip else [0.0] * n,
            "wind_speed_10m_max": [20.0] * n,
        },
    }


class Workspace(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raw = Path(self.tmp.name) / "raw"
        self.db = Path(self.tmp.name) / "warehouse.db"

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, key, start, end, data):
        return save_raw(config.LOCATIONS_BY_KEY[key], start, end, data, self.raw)

    def fill_all_locations(self, start=date(2026, 11, 20), days=20):
        for loc in config.LOCATIONS:
            self.write(loc.key, start, start + timedelta(days=days - 1), payload(start, [28.0] * days))


class ExtractTests(unittest.TestCase):
    def test_params(self):
        p = build_params(config.LOCATIONS_BY_KEY["cairns"], date(2026, 1, 1), date(2026, 1, 31))
        self.assertEqual(p["daily"], "temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max")
        self.assertEqual(p["timezone"], "Australia/Brisbane")
        with self.assertRaises(ValueError):
            build_params(config.LOCATIONS_BY_KEY["cairns"], date(2026, 2, 1), date(2026, 1, 1))

    def test_payload_validation(self):
        good = payload(date(2026, 1, 1), [30.0, 31.0])
        validate_payload(good)
        bad = json.loads(json.dumps(good))
        bad["daily"]["precipitation_sum"] = [0.0]
        with self.assertRaises(ExtractError):
            validate_payload(bad)
        del bad["daily"]["precipitation_sum"]
        with self.assertRaises(ExtractError):
            validate_payload(bad)

    def test_retries_then_succeeds(self):
        class Resp:
            def __init__(self, code, body=None):
                self.status_code, self._body, self.text = code, body, "x"

            def json(self):
                return self._body

        class Session:
            def __init__(self, responses):
                self.responses, self.calls = list(responses), 0

            def get(self, url, params, timeout):
                self.calls += 1
                return self.responses.pop(0)

        body = payload(date(2026, 1, 1), [30.0])
        session = Session([Resp(503), Resp(429), Resp(200, body)])
        out = fetch(config.LOCATIONS_BY_KEY["brisbane"], date(2026, 1, 1), date(2026, 1, 1), session=session, backoff=0)
        self.assertEqual(out, body)
        self.assertEqual(session.calls, 3)

        with self.assertRaises(ExtractError):  # 4xx other than 429 is not retried
            fetch(config.LOCATIONS_BY_KEY["brisbane"], date(2026, 1, 1), date(2026, 1, 1), session=Session([Resp(400)]), backoff=0)


class LoadTests(Workspace):
    def test_parse_keeps_nulls(self):
        rows = parse_payload("brisbane", payload(date(2026, 1, 1), [30.0, None]))
        self.assertEqual(rows[1]["temp_max_c"], None)
        self.assertEqual(rows[0]["obs_date"], "2026-01-01")
        with self.assertRaises(ValueError):
            parse_payload("sydney", payload(date(2026, 1, 1), [30.0]))

    def test_load_is_idempotent_and_overlaps_update(self):
        conn = connect(self.db)
        first = self.write("brisbane", date(2026, 1, 1), date(2026, 1, 3), payload(date(2026, 1, 1), [30.0, 31.0, 32.0]))
        load_file(conn, first)
        load_file(conn, first)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM raw_daily_weather").fetchone()[0], 3)

        corrected = self.write("brisbane", date(2026, 1, 3), date(2026, 1, 4), payload(date(2026, 1, 3), [33.5, 34.0]))
        load_file(conn, corrected)
        rows = conn.execute("SELECT obs_date, temp_max_c FROM raw_daily_weather ORDER BY obs_date").fetchall()
        self.assertEqual([tuple(r) for r in rows],
                         [("2026-01-01", 30.0), ("2026-01-02", 31.0), ("2026-01-03", 33.5), ("2026-01-04", 34.0)])
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM etl_runs").fetchone()[0], 3)


class TransformTests(Workspace):
    def test_build_order_puts_staging_first(self):
        order = build_order(discover())
        self.assertLess(order.index("stg_daily_weather"), order.index("fct_monthly_climate"))
        self.assertLess(order.index("stg_daily_weather"), order.index("fct_hot_spells"))

    def test_cycles_and_unknown_refs_are_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "a.sql").write_text("SELECT * FROM {{ ref('b') }}")
            (Path(d) / "b.sql").write_text("SELECT * FROM {{ ref('a') }}")
            with self.assertRaisesRegex(ValueError, "cycle"):
                build_order(discover(Path(d)))
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "a.sql").write_text("SELECT * FROM {{ ref('nope') }}")
            with self.assertRaisesRegex(ValueError, "unknown"):
                build_order(discover(Path(d)))

    def test_hot_spells_and_monthly_rollup(self):
        conn = connect(self.db)
        #            2 hot days (no spell)   gap   3-day spell          gap  impossible 99 is not "hot"
        temps = [36, 37, 30, 35, 38, 36, 29, 99, 36, 31]
        self.write("townsville", date(2026, 1, 1), date(2026, 1, 10),
                   payload(date(2026, 1, 1), temps, precip=[0, 0, 60, 0, 0, 0, 2, 0, 0, 0]))
        load_all(conn, self.raw)
        run_models(conn)

        spells = conn.execute("SELECT start_date, end_date, length_days, peak_temp_c FROM fct_hot_spells").fetchall()
        self.assertEqual([tuple(s) for s in spells], [("2026-01-04", "2026-01-06", 3, 38.0)])

        month = conn.execute("SELECT * FROM fct_monthly_climate").fetchone()
        self.assertEqual(month["days_observed"], 10)
        self.assertEqual(month["hot_days"], 6)        # 36,37,35,38,36,36 (99 excluded)
        self.assertEqual(month["heavy_rain_days"], 1)
        self.assertEqual(month["rain_days"], 2)
        self.assertEqual(month["hottest_c"], 38.0)     # 99 nulled in staging


class QualityTests(Workspace):
    def test_clean_build_passes(self):
        self.fill_all_locations()
        conn = connect(self.db)
        load_all(conn, self.raw)
        run_models(conn)
        self.assertEqual(failed(run_checks(conn, today=TODAY)), [])

    def test_missing_location_and_bad_rows_fail(self):
        self.write("brisbane", date(2026, 12, 1), date(2026, 12, 2),
                   payload(date(2026, 12, 1), [30.0, 25.0], temps_min=[20.0, 27.0]))  # day 2: min > max
        conn = connect(self.db)
        load_all(conn, self.raw)
        run_models(conn)
        names = {r.check.name for r in failed(run_checks(conn, today=TODAY))}
        self.assertEqual(names, {"stg_every_location_has_data", "stg_min_not_above_max"})


class EndToEndTests(Workspace):
    def test_offline_run(self):
        self.fill_all_locations()
        code = main(["--skip-extract", "--raw-dir", str(self.raw), "--db", str(self.db)])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
