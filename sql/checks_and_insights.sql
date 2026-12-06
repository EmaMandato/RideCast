/* RideCast - data quality tests and key figures.
   Run in SSMS with "Results to Text" (Ctrl+T). Takes about 1-2 minutes. */
USE RideCast;
SET NOCOUNT ON;

PRINT '=== T1 Reconciliation: raw = stage + rejected, stage = FactTrip ===';
SELECT (SELECT COUNT(*) FROM raw.trips)             AS raw_rows,
       (SELECT COUNT(*) FROM stage.trips)           AS stage_rows,
       (SELECT COUNT(*) FROM stage.trips_rejected)  AS rejected_rows,
       (SELECT COUNT(*) FROM dwh.FactTrip)          AS fact_rows;

PRINT '=== T2 Rejected rows by reason ===';
SELECT reject_reason, COUNT(*) AS n
FROM stage.trips_rejected GROUP BY reject_reason ORDER BY n DESC;

PRINT '=== T3 Fact-to-dimension integrity (all must be 0) ===';
SELECT SUM(CASE WHEN d.date_key      IS NULL THEN 1 ELSE 0 END) AS no_date,
       SUM(CASE WHEN h.hour_key      IS NULL THEN 1 ELSE 0 END) AS no_hour,
       SUM(CASE WHEN s1.station_key  IS NULL THEN 1 ELSE 0 END) AS no_start_station,
       SUM(CASE WHEN s2.station_key  IS NULL THEN 1 ELSE 0 END) AS no_end_station,
       SUM(CASE WHEN w.weather_key   IS NULL THEN 1 ELSE 0 END) AS no_weather,
       SUM(CASE WHEN u.user_type_key IS NULL THEN 1 ELSE 0 END) AS no_user_type,
       SUM(CASE WHEN b.bike_type_key IS NULL THEN 1 ELSE 0 END) AS no_bike_type
FROM dwh.FactTrip f
LEFT JOIN dwh.DimDate d      ON d.date_key = f.date_key
LEFT JOIN dwh.DimHour h      ON h.hour_key = f.hour_key
LEFT JOIN dwh.DimStation s1  ON s1.station_key = f.start_station_key
LEFT JOIN dwh.DimStation s2  ON s2.station_key = f.end_station_key
LEFT JOIN dwh.DimWeather w   ON w.weather_key = f.weather_key
LEFT JOIN dwh.DimUserType u  ON u.user_type_key = f.user_type_key
LEFT JOIN dwh.DimBikeType b  ON b.bike_type_key = f.bike_type_key;

PRINT '=== T4 Duplicate ride_id in FactTrip (must be 0) ===';
SELECT COUNT(*) - COUNT(DISTINCT ride_id) AS duplicate_rides FROM dwh.FactTrip;

PRINT '=== T5 FactStationHour: departures = arrivals = trips, net flow = 0 ===';
SELECT SUM(CAST(departures AS BIGINT)) AS departures,
       SUM(CAST(arrivals AS BIGINT))   AS arrivals,
       SUM(CAST(net_flow AS BIGINT))   AS net_flow,
       (SELECT COUNT(*) FROM dwh.FactTrip) AS trips
FROM dwh.FactStationHour;

PRINT '=== T6 Weather gaps: hours without weather in the loaded period (must be 0) ===';
SELECT COUNT(*) AS missing_hours
FROM GENERATE_SERIES(0, DATEDIFF(HOUR, '2026-06-30', '2026-11-01 23:00')) AS g
LEFT JOIN dwh.DimWeather w ON w.obs_time = DATEADD(HOUR, g.value, CAST('2026-06-30' AS DATETIME2(0)))
WHERE w.weather_key IS NULL;

PRINT '=== T7 Range checks on clean trips ===';
SELECT MIN(duration_min) AS min_dur, MAX(duration_min) AS max_dur,
       MIN(distance_km)  AS min_km,  MAX(distance_km)  AS max_km,
       MIN(start_lat) AS min_lat, MAX(start_lat) AS max_lat,
       MIN(start_lng) AS min_lng, MAX(start_lng) AS max_lng,
       SUM(CASE WHEN member_casual NOT IN ('member', 'casual') THEN 1 ELSE 0 END) AS bad_user_type
FROM stage.trips;

PRINT '=== T8 Stations: in GBFS feed vs historical (rebuilt from trips), by borough ===';
SELECT borough,
       SUM(CASE WHEN is_in_feed = 1 THEN 1 ELSE 0 END) AS in_feed,
       SUM(CASE WHEN is_in_feed = 0 THEN 1 ELSE 0 END) AS historical
FROM dwh.DimStation GROUP BY borough ORDER BY in_feed DESC;

PRINT '=== T9 Live snapshots collected by J5 ===';
SELECT COUNT(DISTINCT snapshot_utc) AS snapshots,
       MIN(snapshot_local) AS first_ny, MAX(snapshot_local) AS last_ny
FROM dwh.FactStationStatus;

PRINT '=== T10 ETL log: last run of each package ===';
SELECT l.package_name, l.status, l.rows_read, l.rows_loaded, l.rows_rejected,
       DATEDIFF(SECOND, l.started_at, l.finished_at) AS seconds, l.started_at
FROM etl.load_log l
WHERE l.log_id IN (SELECT MAX(log_id) FROM etl.load_log GROUP BY package_name)
ORDER BY l.package_name;

PRINT '=== I1 Rides per month ===';
SELECT d.year_num, d.month_num, COUNT(*) AS rides,
       CAST(AVG(f.duration_min) AS DECIMAL(6,2)) AS avg_min,
       CAST(100.0 * AVG(CASE WHEN u.user_type = 'casual' THEN 1.0 ELSE 0 END) AS DECIMAL(5,1)) AS pct_casual,
       CAST(100.0 * AVG(CASE WHEN b.bike_type = 'electric_bike' THEN 1.0 ELSE 0 END) AS DECIMAL(5,1)) AS pct_ebike
FROM dwh.FactTrip f
JOIN dwh.DimDate d     ON d.date_key = f.date_key
JOIN dwh.DimUserType u ON u.user_type_key = f.user_type_key
JOIN dwh.DimBikeType b ON b.bike_type_key = f.bike_type_key
GROUP BY d.year_num, d.month_num ORDER BY d.year_num, d.month_num;

PRINT '=== I2 Rain effect: rides per hour vs dry hours at the same hour of day and day type ===';
WITH h AS (
    SELECT w.obs_time, w.rain_class, DATEPART(HOUR, w.obs_time) AS hr,
           CASE WHEN d.is_weekend = 1 OR d.is_holiday = 1 THEN 1 ELSE 0 END AS offday,
           COUNT(f.ride_id) AS rides
    FROM dwh.DimWeather w
    JOIN dwh.DimDate d       ON d.full_date = CAST(w.obs_time AS DATE)
    LEFT JOIN dwh.FactTrip f ON f.weather_key = w.weather_key
    WHERE w.obs_time >= '2026-07-01' AND w.obs_time < '2026-11-01'
    GROUP BY w.obs_time, w.rain_class, d.is_weekend, d.is_holiday
), dry AS (
    SELECT hr, offday, AVG(CAST(rides AS FLOAT)) AS dry_avg FROM h WHERE rain_class = 'dry' GROUP BY hr, offday
)
SELECT h.rain_class, COUNT(*) AS hours,
       CAST(100 * (AVG(h.rides / dry.dry_avg) - 1) AS DECIMAL(5,1)) AS pct_vs_dry_same_hour
FROM h JOIN dry ON dry.hr = h.hr AND dry.offday = h.offday
GROUP BY h.rain_class ORDER BY h.rain_class;

PRINT '=== I3 Rides by borough (start station) ===';
SELECT s.borough, COUNT(*) AS rides,
       CAST(100.0 * COUNT(*) / SUM(COUNT(*)) OVER () AS DECIMAL(5,1)) AS pct
FROM dwh.FactTrip f JOIN dwh.DimStation s ON s.station_key = f.start_station_key
GROUP BY s.borough ORDER BY rides DESC;

PRINT '=== I4 Members vs casual riders ===';
SELECT u.user_type, COUNT(*) AS rides,
       CAST(AVG(f.duration_min) AS DECIMAL(6,2)) AS avg_min,
       CAST(100.0 * AVG(CAST(f.is_round_trip AS FLOAT)) AS DECIMAL(5,1)) AS pct_round_trip,
       CAST(100.0 * AVG(CASE WHEN d.is_weekend = 1 THEN 1.0 ELSE 0 END) AS DECIMAL(5,1)) AS pct_weekend
FROM dwh.FactTrip f
JOIN dwh.DimUserType u ON u.user_type_key = f.user_type_key
JOIN dwh.DimDate d     ON d.date_key = f.date_key
GROUP BY u.user_type;

PRINT '=== I5 Weekday morning peak (6-9): stations that lose / gain most bikes per day ===';
DECLARE @weekdays INT = (SELECT COUNT(*) FROM dwh.DimDate
                         WHERE is_weekend = 0 AND is_holiday = 0
                           AND full_date BETWEEN '2026-07-01' AND '2026-10-31');
WITH m AS (
    SELECT s.station_name, s.borough, SUM(f.net_flow) * 1.0 / @weekdays AS avg_net_per_morning
    FROM dwh.FactStationHour f
    JOIN dwh.DimStation s ON s.station_key = f.station_key
    JOIN dwh.DimDate d    ON d.date_key = f.date_key
    WHERE f.hour_key BETWEEN 6 AND 9 AND d.is_weekend = 0 AND d.is_holiday = 0
      AND d.full_date BETWEEN '2026-07-01' AND '2026-10-31'
    GROUP BY s.station_name, s.borough
)
SELECT * FROM (SELECT TOP 5 'loses' AS kind, station_name, borough,
                      CAST(avg_net_per_morning AS DECIMAL(6,1)) AS avg_net
               FROM m ORDER BY avg_net_per_morning ASC) a
UNION ALL
SELECT * FROM (SELECT TOP 5 'gains' AS kind, station_name, borough,
                      CAST(avg_net_per_morning AS DECIMAL(6,1)) AS avg_net
               FROM m ORDER BY avg_net_per_morning DESC) b;

PRINT '=== I6 Latest live snapshot: empty and full stations ===';
SELECT MAX(snapshot_local) AS snapshot_ny,
       SUM(CASE WHEN is_empty = 1 THEN 1 ELSE 0 END) AS empty_stations,
       SUM(CASE WHEN is_full = 1 THEN 1 ELSE 0 END)  AS full_stations,
       COUNT(*) AS stations
FROM dwh.FactStationStatus
WHERE snapshot_utc = (SELECT MAX(snapshot_utc) FROM dwh.FactStationStatus);
