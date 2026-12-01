"""Fetch the weather at each launch pad on the launch's *planned* day (MODELING.md §3).

fetch_weather.py records conditions at the actual liftoff. Rockets only lift off in
acceptable weather, so those rows almost never show the storms that caused a slip. This
script records the day the launch was planned for instead: the baseline target from the
LL2 schedule notes (train_model.baseline_notes(), DELAY_BASELINE_DAYS before liftoff).

Most baseline targets are a date with no time, so the values are daily (UTC day):
max wind, max gust, total precipitation, mean cloud cover and a thunderstorm flag.
Launches without a baseline target get no row.

Run after fetch_spacex.py and before build_features.py:
    python src/data/fetch_planned_weather.py
"""

import sys
from pathlib import Path

import pandas as pd
import requests

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from src.models.train_model import baseline_notes  # noqa: E402

INPUT_FILE = PROJECT_ROOT / "data" / "raw" / "spacex_launches.csv"
OUTPUT_FILE = PROJECT_ROOT / "data" / "raw" / "planned_day_weather.csv"

# Same Open-Meteo endpoints as fetch_weather.py (DATA.md §4). The ERA5 archive lags about
# 5 days, so days it has no values for yet are filled from the historical-forecast API.
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
RECENT_URL = "https://historical-forecast-api.open-meteo.com/v1/forecast"

# Open-Meteo daily variable -> our column. Units: km/h, km/h, mm, %, WMO code.
DAILY_COLUMNS = {
    "wind_speed_10m_max": "planned_wind_speed_10m_max",
    "wind_gusts_10m_max": "planned_wind_gusts_10m_max",
    "precipitation_sum": "planned_precipitation_sum",
    "cloud_cover_mean": "planned_cloud_cover_mean",
    "weather_code": "planned_weather_code",
}
# WMO weather codes 95-99: thunderstorm (with or without hail).
THUNDERSTORM_CODES = range(95, 100)

OUTPUT_COLUMNS = [
    "launch_id",
    "planned_target_utc",
    "planned_date",
    "latitude",
    "longitude",
    *DAILY_COLUMNS.values(),
    "planned_thunderstorm",
    "planned_weather_source",
]


def planned_date(target: pd.Timestamp) -> pd.Timestamp:
    """The UTC calendar day a baseline target falls on.

    parse_note_target() stores a date-only target as the end of that day (00:00 the next
    day), so step back a microsecond before taking the date.
    """
    return (target - pd.Timedelta(microseconds=1)).normalize().tz_localize(None)


def thunderstorm_flag(weather_code: float) -> float:
    """1.0 for a thunderstorm WMO code, 0.0 for any other code, NaN if unknown."""
    if pd.isna(weather_code):
        return float("nan")
    return float(int(weather_code) in THUNDERSTORM_CODES)


def request_daily(url: str, latitude: float, longitude: float,
                  start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """Daily values for one location over [start, end], indexed by date."""
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "start_date": start.strftime("%Y-%m-%d"),
        "end_date": end.strftime("%Y-%m-%d"),
        "daily": ",".join(DAILY_COLUMNS),
        "timezone": "GMT",
    }
    response = requests.get(url, params=params, timeout=60)
    response.raise_for_status()
    daily = pd.DataFrame(response.json()["daily"])
    daily.index = pd.to_datetime(daily.pop("time"))
    return daily.rename(columns=DAILY_COLUMNS)


def fetch_pad(latitude: float, longitude: float, dates: pd.Series) -> pd.DataFrame:
    """Daily weather for one pad on the given dates, archive first, then recent forecasts."""
    start, end = dates.min(), dates.max()
    daily = request_daily(ARCHIVE_URL, latitude, longitude, start, end)
    daily["planned_weather_source"] = "era5_archive"

    values = list(DAILY_COLUMNS.values())
    gaps = daily.index[daily[values].isna().all(axis=1)]
    gaps = gaps[gaps.isin(dates)]
    if len(gaps):
        recent = request_daily(RECENT_URL, latitude, longitude, gaps.min(), gaps.max())
        recent = recent.reindex(gaps)
        daily.loc[gaps, values] = recent[values]
        daily.loc[gaps, "planned_weather_source"] = "historical_forecast"
    return daily


def main():
    launches = pd.read_csv(INPUT_FILE)
    launches["launch_timestamp_utc"] = pd.to_datetime(launches["launch_timestamp_utc"], utc=True)

    targets = baseline_notes(launches)["target"].rename("planned_target_utc")
    rows = launches.join(targets, on="launch_id", how="inner")
    rows["planned_date"] = rows["planned_target_utc"].map(planned_date)
    rows = rows.rename(columns={"launchpad_latitude": "latitude",
                                "launchpad_longitude": "longitude"})
    print(f"Launches: {len(launches)}; with a planned (baseline) target: {len(rows)}")

    pieces = []
    for (latitude, longitude), pad in rows.groupby(["latitude", "longitude"]):
        try:
            daily = fetch_pad(latitude, longitude, pad["planned_date"])
        except (requests.RequestException, KeyError, ValueError) as error:
            print(f"Failed for pad ({latitude}, {longitude}): {error}")
            continue
        pieces.append(pad.join(daily, on="planned_date"))
        print(f"Pad ({latitude:.4f}, {longitude:.4f}): {len(pad)} launches")

    if not pieces:
        print("No planned-day weather collected.")
        return

    result = pd.concat(pieces)
    result["planned_thunderstorm"] = result["planned_weather_code"].map(thunderstorm_flag)
    result["planned_date"] = result["planned_date"].dt.strftime("%Y-%m-%d")

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    result[OUTPUT_COLUMNS].sort_values("planned_target_utc").to_csv(OUTPUT_FILE, index=False)
    missing = result[list(DAILY_COLUMNS.values())].isna().any(axis=1).sum()
    print(f"Saved {len(result)} records to {OUTPUT_FILE} ({missing} with a missing value)")


if __name__ == "__main__":
    main()
