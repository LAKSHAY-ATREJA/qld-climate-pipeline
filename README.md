# qld-climate-pipeline

A small but complete batch data pipeline: daily weather for seven Queensland cities is pulled from the Open-Meteo historical archive API, landed as immutable raw files, loaded idempotently into a warehouse, modelled with SQL, tested for data quality, and served through a dashboard. A scheduled GitHub Actions workflow runs it every morning.

```
Open-Meteo API ──► extract ──► data/raw/<city>/<start>_<end>.json   (immutable landing zone)
                                   │
                                   ▼
                                 load ──► raw_daily_weather  (upsert on location+date, etl_runs lineage)
                                   │
                                   ▼
                    transform (SQL models, dependency-ordered)
                     stg_daily_weather ──► fct_monthly_climate
                                       └─► fct_hot_spells
                                   │
                                   ▼
                       data-quality checks ──► fail the run on errors
                                   │
                                   ▼
                     Streamlit dashboard · CSV artifacts
```

Cities: Brisbane, Gold Coast, Toowoomba, Rockhampton, Townsville, Cairns, Mount Isa.
Variables: daily max/min temperature, rainfall, max wind speed.

## Run it

```bash
pip install -r requirements.txt
make backfill      # ~10 years for every city (one API call per city)
make daily         # incremental: the last 14 days
make rebuild       # reload raw files and rebuild models, no API calls
make dashboard
make test
```

## What it demonstrates

| Concern | How it is handled |
|---|---|
| **Replayability** | Raw API responses are stored unchanged (atomic write via temp file + rename). Parsing or modelling bugs are fixed and replayed with `make rebuild`, without calling the API again. |
| **Idempotency** | `raw_daily_weather` has primary key `(location_key, obs_date)`; loads use `INSERT … ON CONFLICT DO UPDATE`, so re-runs and overlapping windows never duplicate rows, and late corrections overwrite earlier values. |
| **Lineage** | Every load is recorded in `etl_runs` (file, row count, time); every raw row keeps its `source_file`. |
| **Resilient extraction** | Exponential backoff on network errors, HTTP 429 and 5xx; other 4xx fail immediately. The response shape is validated before anything is written. |
| **SQL modelling** | A ~60-line dbt-style runner: models are `SELECT` files with `{{ ref('…') }}`; dependencies are discovered and topologically sorted, and cycles or unknown refs fail before anything is built. |
| **Analytics SQL** | `fct_hot_spells` finds runs of 3+ consecutive days ≥ 35 °C with a gaps-and-islands window query. |
| **Data quality** | Checks are SQL queries returning offending rows: uniqueness, not-null keys, min ≤ max temperature, every city has data, plausible ranges, missing-value share, freshness. Error-level failures exit non-zero so the scheduler alerts. Implausible readings are nulled in staging, not dropped, so the checks can still count them. |
| **Scheduling** | `scheduled-pipeline.yml` runs daily (06:17 Brisbane), restores the warehouse from the Actions cache so runs stay incremental, and publishes the marts as CSV artifacts. A manual dispatch accepts a backfill start date. |

## Tests

```bash
python -m pytest -q
```

All tests run offline with synthetic payloads in Open-Meteo's response shape: request building and retry behaviour (with a fake HTTP session), payload validation, idempotent and overlapping loads, model ordering and cycle detection, hot-spell detection on a hand-checked series, the monthly roll-up, and the quality checks catching injected bad data.

## Data source

[Open-Meteo](https://open-meteo.com/) historical weather API (`archive-api.open-meteo.com`), which is free for non-commercial use and needs no API key. The archive trails real time by a few days, so incremental runs end five days before today. No data is committed to this repository; it is fetched when the pipeline runs.

## Design notes

- **SQLite** keeps the warehouse a single file with no services to run. The SQL is standard and ports to DuckDB or Postgres; the materialisation step is the only engine-specific part.
- **Why not Airflow/dbt?** For seven API calls a day they add more moving parts than they remove. The structure (landing zone → staging → marts → tests, idempotent loads, lineage) is the same, so moving to them later is straightforward.

## License

MIT
