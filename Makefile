.PHONY: install test backfill daily rebuild dashboard

install:
	pip install -r requirements.txt

test:
	python -m pytest -q

backfill:            ## ~10 years for all locations
	python -m pipeline.run --start 2016-01-01

daily:               ## last 14 days (what the scheduled workflow runs)
	python -m pipeline.run --days 14

rebuild:             ## re-load raw files and rebuild models without calling the API
	python -m pipeline.run --skip-extract

dashboard:
	streamlit run dashboard/app.py
