"""RideCast - train the demand models (spec: gradient boosting, last month as test).

City model:    rides per hour for the whole city.
Station model: departures and arrivals per hour for the 50 busiest stations.
Train: July-September 2026, test: October 2026.
Baseline: historical average for the same hour and day type (and station).
Poisson regression is kept as a comparison: it gives interpretable weather effects.
"""
from datetime import datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import PoissonRegressor
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from ridecast_db import get_engine
from ridecast_features import WEATHER_FEATURES, add_features

ML_DIR = Path(r"C:\RideCast\ml")
PERIOD_START, TEST_START, PERIOD_END = "2026-07-01", "2026-10-01", "2026-11-01"
TOP_N = 50

GB_COLS = ["hour", "day_of_week", "is_offday"] + WEATHER_FEATURES
POISSON_COLS = ["slot"] + WEATHER_FEATURES
ST_COLS = ["station_code"] + GB_COLS

CITY_SQL = f"""
SELECT w.obs_time,
       CAST(CASE WHEN d.is_weekend = 1 OR d.is_holiday = 1 THEN 1 ELSE 0 END AS INT) AS is_offday,
       w.temperature_c, w.precipitation_mm, w.wind_speed_kmh, w.cloud_cover_pct,
       COUNT(f.ride_id) AS rides
FROM dwh.DimWeather w
JOIN dwh.DimDate d       ON d.full_date = CAST(w.obs_time AS DATE)
LEFT JOIN dwh.FactTrip f ON f.weather_key = w.weather_key
WHERE w.obs_time >= '{PERIOD_START}' AND w.obs_time < '{PERIOD_END}'
GROUP BY w.obs_time, d.is_weekend, d.is_holiday,
         w.temperature_c, w.precipitation_mm, w.wind_speed_kmh, w.cloud_cover_pct;
"""

# Top stations by departures in the TRAIN period; full station x hour grid (zeros included)
STATION_SQL = f"""
WITH top_st AS (
    SELECT TOP ({TOP_N}) f.station_key
    FROM dwh.FactStationHour f
    JOIN dwh.DimWeather w ON w.weather_key = f.weather_key
    WHERE w.obs_time >= '{PERIOD_START}' AND w.obs_time < '{TEST_START}'
    GROUP BY f.station_key
    ORDER BY SUM(f.departures) DESC
)
SELECT s.station_key, w.obs_time,
       ISNULL(f.departures, 0) AS departures,
       ISNULL(f.arrivals, 0)   AS arrivals
FROM top_st s
CROSS JOIN dwh.DimWeather w
LEFT JOIN dwh.FactStationHour f
       ON f.station_key = s.station_key AND f.weather_key = w.weather_key
WHERE w.obs_time >= '{PERIOD_START}' AND w.obs_time < '{PERIOD_END}';
"""


def gb_model(categorical=None):
    return HistGradientBoostingRegressor(loss="poisson", max_iter=300, learning_rate=0.05,
                                         min_samples_leaf=20, categorical_features=categorical,
                                         random_state=42)


def poisson_model():
    prep = ColumnTransformer([
        ("slot", OneHotEncoder(handle_unknown="ignore"), ["slot"]),
        ("weather", StandardScaler(), WEATHER_FEATURES),
    ])
    return Pipeline([("prep", prep), ("reg", PoissonRegressor(alpha=1e-4, max_iter=3000))])


def score(scope, target, model, y_true, y_pred):
    mae = mean_absolute_error(y_true, y_pred)
    r2 = r2_score(y_true, y_pred)
    print(f"  {scope:<8} {target:<11} {model:<9} MAE = {mae:9.2f}   R2 = {r2:6.3f}")
    return {"scope": scope, "target": target, "model": model,
            "mae": round(mae, 3), "r2": round(r2, 3), "n_test": len(y_true)}


def weather_effects(pipe):
    """% change in rides per unit of each weather feature (Poisson)."""
    prep = pipe.named_steps["prep"]
    n_slot = len(prep.named_transformers_["slot"].categories_[0])
    scaler = prep.named_transformers_["weather"]
    coefs = pipe.named_steps["reg"].coef_[n_slot:]
    units = {"temperature_c": (1, "+1 C"), "wind_speed_kmh": (10, "+10 km/h"),
             "cloud_cover_pct": (10, "+10% cloud")}
    for feat, c, s in zip(WEATHER_FEATURES, coefs, scaler.scale_):
        step, label = units.get(feat, (1, "yes vs no"))
        print(f"  {feat:<16} {label:<11} {(np.exp(c / s * step) - 1) * 100:+6.1f}% rides")


def main():
    engine = get_engine()
    ts = datetime.now().replace(microsecond=0)
    test_start = pd.Timestamp(TEST_START)
    metrics = []

    # ---------------- City model ----------------
    city = add_features(pd.read_sql(CITY_SQL, engine, parse_dates=["obs_time"]))
    train, test = city[city["obs_time"] < test_start].copy(), city[city["obs_time"] >= test_start].copy()
    print(f"City hours: train {len(train)}  test {len(test)}  "
          f"rainy test hours {int((test['precipitation_mm'] > 0).sum())}")

    test["baseline"] = test["slot"].map(train.groupby("slot")["rides"].mean())
    test["gb"] = gb_model().fit(train[GB_COLS], train["rides"]).predict(test[GB_COLS])
    test["poisson"] = poisson_model().fit(train[POISSON_COLS], train["rides"]).predict(test[POISSON_COLS])

    print("\nTEST = October 2026")
    for col in ["baseline", "gb", "poisson"]:
        metrics.append(score("city", "rides", col, test["rides"], test[col]))
    wet = test["precipitation_mm"] > 0
    print("  -- rainy hours only --")
    for col in ["baseline", "gb", "poisson"]:
        score("city", "rides_rain", col, test.loc[wet, "rides"], test.loc[wet, col])

    city_mae = {m["model"]: m["mae"] for m in metrics if m["scope"] == "city"}
    best = min(["gb", "poisson"], key=city_mae.get)

    # ---------------- Station model ----------------
    st = pd.read_sql(STATION_SQL, engine, parse_dates=["obs_time"])
    top_keys = sorted(st["station_key"].unique().tolist())
    st["station_code"] = st["station_key"].map({k: i for i, k in enumerate(top_keys)})
    st = st.merge(city[["obs_time"] + GB_COLS], on="obs_time", how="inner")
    st_train, st_test = st[st["obs_time"] < test_start].copy(), st[st["obs_time"] >= test_start].copy()
    print(f"\nStation rows: train {len(st_train)}  test {len(st_test)}  stations {len(top_keys)}")

    keys = ["station_code", "hour", "is_offday"]
    base = st_train.groupby(keys)[["departures", "arrivals"]].mean().add_suffix("_base")
    st_test = st_test.join(base, on=keys)

    for target in ["departures", "arrivals"]:
        model = gb_model(["station_code"]).fit(st_train[ST_COLS], st_train[target])
        st_test[f"{target}_gb"] = model.predict(st_test[ST_COLS])
        metrics.append(score("station", target, "baseline", st_test[target], st_test[f"{target}_base"]))
        metrics.append(score("station", target, "gb", st_test[target], st_test[f"{target}_gb"]))

    net = st_test["arrivals"] - st_test["departures"]
    metrics.append(score("station", "net_flow", "baseline", net,
                         st_test["arrivals_base"] - st_test["departures_base"]))
    metrics.append(score("station", "net_flow", "gb", net,
                         st_test["arrivals_gb"] - st_test["departures_gb"]))

    # ---------------- Save results to the database ----------------
    mdf = pd.DataFrame(metrics)
    mdf["trained_at"] = ts
    mdf.to_sql("model_metrics", engine, schema="ml", if_exists="replace", index=False)
    test[["obs_time", "rides", "baseline", "gb", "poisson"]].to_sql(
        "city_backtest", engine, schema="ml", if_exists="replace", index=False)
    st_test[["station_key", "obs_time", "departures", "arrivals", "departures_base",
             "arrivals_base", "departures_gb", "arrivals_gb"]].to_sql(
        "station_backtest", engine, schema="ml", if_exists="replace", index=False, chunksize=10000)

    # ---------------- Final models: retrain on July-October ----------------
    poisson_full = poisson_model().fit(city[POISSON_COLS], city["rides"])
    print("\nWeather effects (Poisson, July-October):")
    weather_effects(poisson_full)

    city_final, city_cols = ((gb_model().fit(city[GB_COLS], city["rides"]), GB_COLS) if best == "gb"
                             else (poisson_full, POISSON_COLS))
    joblib.dump({"model": city_final, "kind": best, "features": city_cols,
                 "trained_at": ts.isoformat()}, ML_DIR / "city_model.joblib")

    joblib.dump({"departures": gb_model(["station_code"]).fit(st[ST_COLS], st["departures"]),
                 "arrivals": gb_model(["station_code"]).fit(st[ST_COLS], st["arrivals"]),
                 "features": ST_COLS, "station_keys": top_keys, "trained_at": ts.isoformat()},
                ML_DIR / "station_model.joblib")
    print(f"\nSaved city_model.joblib ({best}), station_model.joblib, tables ml.model_metrics, "
          f"ml.city_backtest, ml.station_backtest")


if __name__ == "__main__":
    main()