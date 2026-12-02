"""
Checks for the planned-day weather inputs and the slip label (MODELING.md §3, 2026-12-01).

Run from the repo root, either way:
    python -m tests.test_planned_weather    (no pytest needed)
    python -m pytest tests/                 (if pytest is installed)
"""

import numpy as np
import pandas as pd

from src.data.fetch_planned_weather import planned_date, thunderstorm_flag
from src.models import train_model as tm


def utc(text):
    return pd.Timestamp(text, tz="UTC")


def with_baselines(targets, fn, launches):
    """Run fn(launches) with baseline_notes() returning the given targets (no data files)."""
    original = tm.baseline_notes
    tm.baseline_notes = lambda _: pd.DataFrame({"target": pd.Series(targets)})
    try:
        return fn(launches)
    finally:
        tm.baseline_notes = original


def test_slip_threshold_is_12_hours_after_target():
    launches = pd.DataFrame({
        "launch_id": ["early", "on_time", "at_12h", "just_over", "no_baseline"],
        "launch_timestamp_utc": [utc("2025-01-01 10:00"), utc("2025-01-01 12:00"),
                                 utc("2025-01-02 00:00"), utc("2025-01-02 00:01"),
                                 utc("2025-01-05 00:00")],
    })
    target = utc("2025-01-01 12:00")
    targets = {"early": target, "on_time": target, "at_12h": target, "just_over": target}
    slipped = with_baselines(targets, tm.slip_labels, launches)
    assert slipped.tolist()[:4] == [0.0, 0.0, 0.0, 1.0]
    assert np.isnan(slipped.iloc[4])


def test_date_only_target_counts_from_end_of_day():
    # parse_note_target stores "Jan 1" as 2025-01-02 00:00: launching late on Jan 1 is on
    # time, launching more than 12 h into Jan 2 is a slip.
    launches = pd.DataFrame({
        "launch_id": ["late_same_day", "next_evening"],
        "launch_timestamp_utc": [utc("2025-01-01 23:30"), utc("2025-01-02 20:00")],
    })
    end_of_day = utc("2025-01-02 00:00")
    targets = {"late_same_day": end_of_day, "next_evening": end_of_day}
    assert with_baselines(targets, tm.slip_labels, launches).tolist() == [0.0, 1.0]


def test_slip_and_delay_share_the_baseline():
    # 2 days late: a slip, but not a 3-day delay.
    launches = pd.DataFrame({"launch_id": ["a"], "launch_timestamp_utc": [utc("2025-01-03 12:00")]})
    targets = {"a": utc("2025-01-01 12:00")}
    assert with_baselines(targets, tm.slip_labels, launches).tolist() == [1.0]
    assert with_baselines(targets, tm.delay_labels, launches).tolist() == [0.0]


def test_planned_date_of_timed_and_date_only_targets():
    assert planned_date(utc("2025-03-10 14:30")) == pd.Timestamp("2025-03-10")
    # Date-only "Mar 10" is stored as the end of that day.
    assert planned_date(utc("2025-03-11 00:00")) == pd.Timestamp("2025-03-10")


def test_thunderstorm_flag():
    assert thunderstorm_flag(95) == 1.0
    assert thunderstorm_flag(99.0) == 1.0
    assert thunderstorm_flag(65) == 0.0
    assert np.isnan(thunderstorm_flag(np.nan))


def test_model_inputs_match_feature_columns():
    row = tm.model_inputs("Falcon 9", 15500, wind_speed_max_kmh=30, wind_gusts_max_kmh=55,
                          precipitation_mm=4, cloud_cover_pct=90, weather_go_pct=40)
    assert list(row.columns) == tm.FEATURE_COLUMNS
    assert row["low_weather_go"].iloc[0] == 1.0
    assert row["planned_wind_gusts_10m_max"].iloc[0] == 55.0


def test_model_inputs_leave_unknowns_missing():
    row = tm.model_inputs("Falcon 9", 15500)
    for column in ["planned_wind_speed_10m_max", "planned_wind_gusts_10m_max",
                   "planned_precipitation_sum", "planned_cloud_cover_mean", "low_weather_go"]:
        assert np.isnan(row[column].iloc[0])


def test_worse_weather_never_lowers_the_score():
    # Noise-only labels: without the monotone constraints the trees could learn anything.
    rng = np.random.default_rng(3)
    n = 300
    df = pd.DataFrame({
        "planned_wind_speed_10m_max": rng.uniform(5, 50, n),
        "planned_wind_gusts_10m_max": rng.uniform(10, 90, n),
        "planned_precipitation_sum": rng.uniform(0, 20, n),
        "planned_cloud_cover_mean": rng.uniform(0, 100, n),
        "payload_mass_kg": rng.uniform(1000, 17000, n),
        "low_weather_go": rng.choice([0.0, 1.0, np.nan], n),
        "rocket_type": "Falcon 9",
        "is_slipped": rng.integers(0, 2, n),
    })
    booster = tm.train(df, "is_slipped", ["Falcon 9"])
    calm = tm.model_inputs("Falcon 9", 15500, 15, 30, 0, 20, weather_go_pct=90)
    storm = tm.model_inputs("Falcon 9", 15500, 45, 85, 18, 100, weather_go_pct=20)
    calm_score = tm.predict_probability(booster, calm, ["Falcon 9"])[0]
    storm_score = tm.predict_probability(booster, storm, ["Falcon 9"])[0]
    assert storm_score >= calm_score


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_")]
    for name, fn in tests:
        fn()
        print(f"PASS  {name}")
    print(f"\nAll {len(tests)} checks passed.")
