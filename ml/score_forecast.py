"""RideCast - score the next 48 hours with the Open-Meteo forecast.

Writes ml.city_forecast and ml.station_forecast (latest run only) and saves the raw JSON.
Called daily by SSIS package J6 (Execute Process Task).
"""
import json
import sys
from datetime import datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import requests

from ridecast_db import get_engine
from ridecast_features import add_features

ML_DIR = Path(r"C:\RideCast\ml")
RAW_DIR = Path(r"C:\RideCast\data\raw_json")
URL = "https://api.open-meteo.com/v1/forecast"
LAT, LON = 40.7128, -74.0060
HORIZON_H = 48
# US federal holidays in the forecast season (Thanksgiving, Christmas, New Year, MLK Day)
US_HOLIDAYS = {"2026-11-26", "2026-12-25", "2027-01-01", "2027-01-18"}


def get_forecast() -> pd.DataFrame:
    params = {"latitude": LAT, "longitude": LON,
              "hourly": "temperature_2m,precipitation,wind_speed_10m,cloud_cover",
              "timezone": "America/New_York", "forecast_days": 4}
    resp = requests.get(URL, params=params, timeout=60)
    resp.raise_for_status()
    data = resp.json()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    (RAW_DIR / f"forecast_{stamp}.json").write_text(json.dumps(data), encoding="utf-8")
    h = data["hourly"]
    return pd.DataFrame({
        "obs_time": pd.to_datetime(h["time"]),
        "temperature_c": h["temperature_2m"],
        "precipitation_mm": h["precipitation"],
        "wind_speed_kmh": h["wind_speed_10m"],
        "cloud_cover_pct": h["cloud_cover"],
    })


def main():
    run_at = datetime.now().replace(microsecond=0)
    df = get_forecast()
    day = df["obs_time"].dt.strftime("%Y-%m-%d")
    df["is_offday"] = ((df["obs_time"].dt.day_of_week >= 5) | day.isin(US_HOLIDAYS)).astype(int)
    df = add_features(df)  # computed on the full series, so rain_prev sees the previous hour

    now_ny = pd.Timestamp.now(tz="America/New_York").floor("h").tz_localize(None)
    df = df[(df["obs_time"] >= now_ny) &
            (df["obs_time"] < now_ny + pd.Timedelta(hours=HORIZON_H))].copy()
    if df.empty:
        sys.exit("No forecast hours in the horizon")

    df["rain_class"] = np.where(df["rain_heavy"] == 1, "heavy rain",
                                np.where(df["rain_light"] == 1, "light rain", "dry"))
    df["run_at"] = run_at

    # City model
    city = joblib.load(ML_DIR / "city_model.joblib")
    df["predicted_rides"] = city["model"].predict(df[city["features"]]).clip(min=0).round(0)

    # Station model: every forecast hour x every top station
    st = joblib.load(ML_DIR / "station_model.joblib")
    stations = pd.DataFrame({"station_code": range(len(st["station_keys"])),
                             "station_key": st["station_keys"]})
    grid = df.merge(stations, how="cross")
    grid["pred_departures"] = st["departures"].predict(grid[st["features"]]).clip(min=0)
    grid["pred_arrivals"] = st["arrivals"].predict(grid[st["features"]]).clip(min=0)
    grid["pred_net_flow"] = grid["pred_arrivals"] - grid["pred_departures"]

    engine = get_engine()
    df[["run_at", "obs_time", "temperature_c", "precipitation_mm", "wind_speed_kmh",
        "rain_class", "is_offday", "predicted_rides"]].to_sql(
        "city_forecast", engine, schema="ml", if_exists="replace", index=False)
    grid[["run_at", "obs_time", "station_key", "pred_departures", "pred_arrivals",
          "pred_net_flow"]].round({"pred_departures": 2, "pred_arrivals": 2, "pred_net_flow": 2}).to_sql(
        "station_forecast", engine, schema="ml", if_exists="replace", index=False, chunksize=10000)

    print(f"Run {run_at}: {len(df)} hours ({df['obs_time'].min()} -> {df['obs_time'].max()}), "
          f"{len(grid)} station-hours")
    print(df.groupby(df["obs_time"].dt.date)["predicted_rides"].sum().astype(int).to_string())


if __name__ == "__main__":
    main()