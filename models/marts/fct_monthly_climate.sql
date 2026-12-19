-- Monthly climate summary per location.
SELECT
    location_key,
    location_name,
    region,
    obs_year,
    obs_month,
    printf('%04d-%02d', obs_year, obs_month)  AS year_month,
    COUNT(*)                                   AS days_observed,
    ROUND(AVG(temp_max_c), 1)                  AS avg_temp_max_c,
    ROUND(AVG(temp_min_c), 1)                  AS avg_temp_min_c,
    MAX(temp_max_c)                            AS hottest_c,
    ROUND(SUM(precip_mm), 1)                   AS total_precip_mm,
    SUM(CASE WHEN precip_mm >= 1 THEN 1 ELSE 0 END) AS rain_days,
    SUM(is_hot_day)                            AS hot_days,
    SUM(is_heavy_rain_day)                     AS heavy_rain_days
FROM {{ ref('stg_daily_weather') }}
GROUP BY location_key, location_name, region, obs_year, obs_month
