"""RideCast - feature engineering shared by training and scoring."""
import pandas as pd

HEAVY_RAIN_MM = 2.5  # same threshold as J2 (HeavyRainMm)

WEATHER_FEATURES = ["rain_light", "rain_heavy", "rain_prev",
                    "temperature_c", "wind_speed_kmh", "cloud_cover_pct"]


def add_features(df: pd.DataFrame) -> pd.DataFrame:
    """One row per consecutive hour. Required columns: obs_time, is_offday,
    precipitation_mm, temperature_c, wind_speed_kmh, cloud_cover_pct."""
    df = df.sort_values("obs_time").reset_index(drop=True).copy()
    p = df["precipitation_mm"].fillna(0)
    df["hour"] = df["obs_time"].dt.hour
    df["day_of_week"] = df["obs_time"].dt.day_of_week + 1          # 1 = Monday, as DimDate
    df["slot"] = df["hour"].astype(str) + "_" + df["is_offday"].astype(str)
    df["rain_light"] = ((p > 0) & (p < HEAVY_RAIN_MM)).astype(int)
    df["rain_heavy"] = (p >= HEAVY_RAIN_MM).astype(int)
    df["rain_prev"] = (p.shift(1, fill_value=0) > 0).astype(int)  # wet roads after rain
    return df