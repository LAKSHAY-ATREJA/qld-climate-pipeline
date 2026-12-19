-- Hot spells: runs of 3 or more consecutive days at or above 35 °C.
-- Classic gaps-and-islands: consecutive hot days share the same
-- (date - row_number) value, which becomes the spell id.
WITH hot AS (
    SELECT
        location_key,
        location_name,
        obs_date,
        temp_max_c,
        julianday(obs_date)
          - ROW_NUMBER() OVER (PARTITION BY location_key ORDER BY obs_date) AS island
    FROM {{ ref('stg_daily_weather') }}
    WHERE is_hot_day = 1
),
spells AS (
    SELECT
        location_key,
        location_name,
        MIN(obs_date)            AS start_date,
        MAX(obs_date)            AS end_date,
        COUNT(*)                 AS length_days,
        MAX(temp_max_c)          AS peak_temp_c,
        ROUND(AVG(temp_max_c), 1) AS avg_temp_max_c
    FROM hot
    GROUP BY location_key, location_name, island
)
SELECT *
FROM spells
WHERE length_days >= 3
ORDER BY location_key, start_date
