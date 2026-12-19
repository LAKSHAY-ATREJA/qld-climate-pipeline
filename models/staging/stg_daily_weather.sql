-- One clean row per location per day.
-- Physically impossible readings are nulled (not dropped) so gaps stay visible
-- and the data-quality checks can count them.
SELECT
    r.location_key,
    l.name                                   AS location_name,
    l.region,
    DATE(r.obs_date)                         AS obs_date,
    CAST(strftime('%Y', r.obs_date) AS INTEGER) AS obs_year,
    CAST(strftime('%m', r.obs_date) AS INTEGER) AS obs_month,
    CASE WHEN r.temp_max_c BETWEEN -10 AND 55 THEN r.temp_max_c END AS temp_max_c,
    CASE WHEN r.temp_min_c BETWEEN -15 AND 45 THEN r.temp_min_c END AS temp_min_c,
    CASE WHEN r.precip_mm  BETWEEN 0 AND 1000 THEN r.precip_mm END  AS precip_mm,
    CASE WHEN r.wind_max_kmh BETWEEN 0 AND 400 THEN r.wind_max_kmh END AS wind_max_kmh,
    CASE WHEN r.temp_max_c BETWEEN 35 AND 55 THEN 1 ELSE 0 END AS is_hot_day,
    CASE WHEN r.precip_mm BETWEEN 50 AND 1000 THEN 1 ELSE 0 END AS is_heavy_rain_day
FROM {{ ref('raw_daily_weather') }} AS r
JOIN {{ ref('seed_locations') }} AS l USING (location_key)
