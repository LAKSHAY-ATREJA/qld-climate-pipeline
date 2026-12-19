"""Streamlit dashboard over the warehouse marts.

    streamlit run dashboard/app.py
"""
import sqlite3
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # so `pipeline` imports when run by streamlit
from pipeline.config import DB_PATH  # noqa: E402

st.set_page_config(page_title="Queensland climate", layout="wide")
st.title("Queensland climate, from the warehouse marts")


@st.cache_data(ttl=600)
def query(sql: str) -> pd.DataFrame:
    with sqlite3.connect(DB_PATH) as conn:
        return pd.read_sql_query(sql, conn)


if not DB_PATH.exists():
    st.warning(f"No warehouse at {DB_PATH}. Run `python -m pipeline.run --start 2020-01-01` first.")
    st.stop()

monthly = query("SELECT * FROM fct_monthly_climate ORDER BY year_month")
spells = query("SELECT * FROM fct_hot_spells ORDER BY start_date DESC")
locations = sorted(monthly["location_name"].unique())

chosen = st.multiselect("Locations", locations, default=locations[:3])
view = monthly[monthly["location_name"].isin(chosen)]

c1, c2, c3 = st.columns(3)
c1.metric("Months loaded", f"{view['year_month'].nunique():,}")
c2.metric("Days ≥ 35 °C", f"{int(view['hot_days'].sum()):,}")
c3.metric("Hot spells (3+ days)", f"{len(spells[spells['location_name'].isin(chosen)]):,}")

st.subheader("Average daily maximum (°C)")
st.line_chart(view.pivot(index="year_month", columns="location_name", values="avg_temp_max_c"))

st.subheader("Monthly rainfall (mm)")
st.bar_chart(view.pivot(index="year_month", columns="location_name", values="total_precip_mm"))

st.subheader("Longest hot spells")
st.dataframe(
    spells[spells["location_name"].isin(chosen)].sort_values("length_days", ascending=False).head(20),
    use_container_width=True,
    hide_index=True,
)

latest = query("SELECT MAX(obs_date) AS latest FROM stg_daily_weather")["latest"][0]
st.caption(f"Source: Open-Meteo historical weather API. Latest observation loaded: {latest}.")
