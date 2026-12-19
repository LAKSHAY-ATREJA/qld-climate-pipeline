"""Run the pipeline end to end: extract -> load -> transform -> test.

    python -m pipeline.run --start 2015-01-01 --end 2026-12-10   # backfill
    python -m pipeline.run --days 14                             # incremental
    python -m pipeline.run --skip-extract                        # rebuild from raw files

Exit code is non-zero if extraction fails or any error-level data check fails,
so a scheduler (GitHub Actions, cron, Airflow) can alert on it.
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, timedelta
from pathlib import Path

from . import config
from .extract import ExtractError, extract
from .load import connect, load_all
from .quality import failed, run_checks
from .transform import run_models

log = logging.getLogger("pipeline")

# The archive API trails real time by a few days; ask for data up to here.
ARCHIVE_LAG_DAYS = 5


def parse_args(argv):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--start", type=date.fromisoformat)
    p.add_argument("--end", type=date.fromisoformat)
    p.add_argument("--days", type=int, default=14, help="incremental window when --start is not given")
    p.add_argument("--locations", nargs="*", choices=sorted(config.LOCATIONS_BY_KEY), help="default: all")
    p.add_argument("--skip-extract", action="store_true", help="only load existing raw files")
    p.add_argument("--raw-dir", type=Path, default=config.RAW_DIR)
    p.add_argument("--db", type=Path, default=config.DB_PATH)
    return p.parse_args(argv)


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = parse_args(argv)
    end = args.end or date.today() - timedelta(days=ARCHIVE_LAG_DAYS)
    start = args.start or end - timedelta(days=args.days - 1)
    locations = [config.LOCATIONS_BY_KEY[k] for k in args.locations] if args.locations else list(config.LOCATIONS)

    if not args.skip_extract:
        try:
            extract(locations, start, end, raw_dir=args.raw_dir)
        except ExtractError as exc:
            log.error("extract failed: %s", exc)
            return 2

    conn = connect(args.db)
    rows = load_all(conn, args.raw_dir)
    log.info("loaded %d rows from %s", rows, args.raw_dir)

    for name, n in run_models(conn):
        log.info("built %-24s %8d rows", name, n)

    results = run_checks(conn)
    for r in results:
        status = "PASS" if r.passed else ("FAIL" if r.check.severity == "error" else "WARN")
        log.info("%s  %-42s %s", status, r.check.name, "" if r.passed else f"{r.failing_rows} row(s) e.g. {r.examples[:1]}")
    bad = failed(results)
    if bad:
        log.error("%d data-quality check(s) failed", len(bad))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
