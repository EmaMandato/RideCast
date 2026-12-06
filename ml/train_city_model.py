"""RideCast - train the city-level hourly demand model.

Train: 1-24 July, test: 25-31 July. Two candidates chosen a priori:
  - Poisson: hour x day-type profile + multiplicative weather effects
  - Tree:    gradient boosting on the same inputs
Both are compared with a baseline (mean rides by hour and day type).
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
TEST_START = pd.Timestamp("2026-07-25")

POISSON_COLS = ["slot"] + WEATHER_FEATURES
TREE_COLS = ["hour", "is_offday"] + WEATHER_FEATURES

QUERY = """
SELECT w.obs_time,
       CAST(CASE WHEN d.is_weekend = 1 OR d.is_holiday = 1 THEN 1 ELSE 0 END AS INT) AS is_offday,
       w.temperature_c, w.precipitation_mm, w.wind_speed_kmh, w.cloud_cover_pct,
       COUNT(f.ride_id) AS rides
FROM dwh.DimWeather w
JOIN dwh.DimDate d       ON d.full_date = CAST(w.obs_time AS DATE)
LEFT JOIN dwh.FactTrip f ON f.weather_key = w.weather_key
WHERE w.obs_time >= '2026-07-01' AND w.obs_time < '2026-08-01'
GROUP BY w.obs_time, d.is_weekend, d.is_holiday,
         w.temperature_c, w.precipitation_mm, w.wind_speed_kmh, w.cloud_cover_pct
ORDER BY w.obs_time;
"""


def poisson_model():
    prep = ColumnTransformer([
        ("slot", OneHotEncoder(handle_unknown="ignore"), ["slot"]),
        ("weather", StandardScaler(), WEATHER_FEATURES),
    ])
    return Pipeline([("prep", prep),
                     ("reg", PoissonRegressor(alpha=1e-4, max_iter=3000))])


def tree_model():
    return HistGradientBoostingRegressor(max_iter=200, learning_rate=0.05,
                                         min_samples_leaf=20, random_state=42)


CANDIDATES = {"poisson": (poisson_model, POISSON_COLS),
              "tree": (tree_model, TREE_COLS)}


def report(name, y_true, y_pred):
    mae = mean_absolute_error(y_true, y_pred)
    r2 = r2_score(y_true, y_pred)
    print(f"  {name:<10} MAE = {mae:8.1f}   R2 = {r2:6.3f}")
    return {"mae": round(mae, 1), "r2": round(r2, 3)}


def weather_effects(pipe):
    """% change in rides per unit of each weather feature (Poisson only)."""
    prep = pipe.named_steps["prep"]
    n_slot = len(prep.named_transformers_["slot"].categories_[0])
    scaler = prep.named_transformers_["weather"]
    coefs = pipe.named_steps["reg"].coef_[n_slot:]
    units = {"temperature_c": (1, "+1 C"), "wind_speed_kmh": (10, "+10 km/h"),
             "cloud_cover_pct": (10, "+10% cloud")}
    out = {}
    for feat, c, s in zip(WEATHER_FEATURES, coefs, scaler.scale_):
        step, label = units.get(feat, (1, "yes vs no"))
        out[feat] = (label, (np.exp(c / s * step) - 1) * 100)
    return out


def main():
    df = add_features(pd.read_sql(QUERY, get_engine(), parse_dates=["obs_time"]))
    train = df[df["obs_time"] < TEST_START].copy()
    test = df[df["obs_time"] >= TEST_START].copy()
    print(f"Hours: {len(df)}  train {len(train)}  test {len(test)}  "
          f"rainy test hours {int((test['precipitation_mm'] > 0).sum())}\n")

    base = train.groupby("slot")["rides"].mean().rename("baseline")
    test = test.join(base, on="slot")

    for name, (make, cols) in CANDIDATES.items():
        test[name] = make().fit(train[cols], train["rides"]).predict(test[cols]).clip(min=0)

    wet = test["precipitation_mm"] > 0
    metrics = {}
    for subset, mask in [("All test hours", slice(None)), ("Rainy test hours", wet)]:
        print(subset)
        for col in ["baseline", "poisson", "tree"]:
            m = report(col, test.loc[mask, "rides"], test.loc[mask, col])
            if subset == "All test hours":
                metrics[col] = m

    best = min(CANDIDATES, key=lambda k: metrics[k]["mae"])
    gain = (1 - metrics[best]["mae"] / metrics["baseline"]["mae"]) * 100
    print(f"\nBest model: {best}  ({gain:+.1f}% MAE vs baseline)")

    test[["obs_time", "rides", "baseline", "poisson", "tree"]].to_csv(
        ML_DIR / "city_test_predictions.csv", index=False)

    # Retrain on all of July
    make, cols = CANDIDATES[best]
    final = make().fit(df[cols], df["rides"])

    poisson_full = poisson_model().fit(df[POISSON_COLS], df["rides"])
    print("\nWeather effects (Poisson, all July):")
    for feat, (label, pct) in weather_effects(poisson_full).items():
        print(f"  {feat:<16} {label:<11} {pct:+6.1f}% rides")

    joblib.dump({"model": final, "kind": best, "features": cols,
                 "trained_at": datetime.now().isoformat(timespec="seconds"),
                 "test_metrics": metrics},
                ML_DIR / "city_model.joblib")
    print(f"\nSaved city_model.joblib ({best})")


if __name__ == "__main__":
    main()