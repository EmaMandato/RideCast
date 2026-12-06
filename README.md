# RideCast

**Weather-aware analytics and demand forecasting for New York's Citi Bike** — Business Intelligence project, Fall 2026 semester.

RideCast integrates **20.3 million Citi Bike trips (July–October 2026)** with hourly weather, live station status and New York neighbourhood boundaries. Six SSIS jobs load the data into a SQL Server star schema; a five-page Power BI report answers the business questions; a gradient-boosting model forecasts demand for the next 48 hours.

- **Documentation (PDF):** [`docs/RideCast_documentation.pdf`](docs/RideCast_documentation.pdf)
- **Power BI report:** `RideCast.pbix` in [Release v1.0](../../releases) (larger than GitHub's 100 MB file limit)
- **Video presentation:** [Google Drive folder](https://drive.google.com/drive/folders/1rYZFNlVSFUsTjxKXl9Eb4c3AZCQJSHum?usp=sharing)

## Business questions

1. **Weather impact** — how do rain, temperature and wind change ridership, trip duration, e-bike use and the member/casual mix?
2. **Rebalancing** — which stations empty or fill up, and when?
3. **Membership campaigns** — when and where do casual riders ride?
4. **Live operations** — which stations are empty or full right now?
5. **Demand forecast** — how many rides in each of the next 48 hours, and which busy stations will lose or gain bikes?

## Architecture

```
Trips CSV ─┐  Open-Meteo history ─┐  GBFS stations + NTA polygons ─┐  GBFS live status ─┐  Open-Meteo forecast ─┐
           J1                     J2                               J3                  J5 (every 15 min)      J6 (daily, Python)
           └──────────── raw → stage (typed, cleaned, rejects) ──── J4 ──→ dwh (star schema) ──→ ml ──→ Power BI
```

| Layer | Content |
| --- | --- |
| `raw` | Data exactly as received (all text) |
| `stage` | Typed, cleaned data; rejected rows with their reason |
| `dwh` | 3 facts (FactTrip, FactStationHour, FactStationStatus), 6 dimensions (Date, Hour, Station, Weather, User type, Bike type) |
| `ml` | Model metrics, October backtest, 48-hour forecasts |
| `etl` | Run log of every package |

## Key results

| | Value |
| --- | --- |
| Trips loaded / rejected | 20,241,647 / 68,946 (all tests pass: reconciliation, integrity, duplicates, weather gaps) |
| Light rain / heavy rain vs dry, same hour | −26.9% / −55.9% rides per hour |
| Casual riders | 19.6% of trips, 18.6 min average vs 11.8 for members, 35% at weekends |
| Forecast model (test = October 2026) | R² 0.95, 32% lower error than the historical baseline (71% lower in rainy hours) |

## Repository

| Path | Content |
| --- | --- |
| `ssis/RideCast/` | SSIS project: packages J1–J6 |
| `sql/RideCast_schema.sql` | Database schema (schemas, tables, cleansing function and view) |
| `sql/checks_and_insights.sql` | Data quality tests and key figures |
| `ml/` | Training (`train_models.py`), daily scoring (`score_forecast.py`, `run_forecast.py`), shared modules |
| `docs/` | Documentation and report screenshots |

## Stack

SQL Server 2025 Developer (SQL Agent, SSIS Catalog) · SSIS in Visual Studio with C# Script Components · Python 3.14 (pandas, scikit-learn) · Power BI Desktop.

Source data is not stored in the repository: trips from [Citi Bike System Data](https://s3.amazonaws.com/tripdata/index.html), weather from [Open-Meteo](https://open-meteo.com/), stations from the Citi Bike GBFS feed, neighbourhoods from [NYC Open Data](https://data.cityofnewyork.us/d/9nt8-h7nd). Setup steps are in section 12 of the documentation.

**Author:** Emanuele Mandato
