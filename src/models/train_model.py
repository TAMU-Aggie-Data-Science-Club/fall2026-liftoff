"""Train the baseline XGBoost launch-delay model (on time vs delayed); save it to models/baseline_model.pkl."""

import pickle
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import xgboost as xgb

REPO_ROOT = Path(__file__).resolve().parents[2]
# Run as a script (python src/models/train_model.py) or imported as src.models.train_model.
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
from src.data.weather_go import latest_weather_go  # noqa: E402

FEATURES_PATH = REPO_ROOT / "data" / "processed" / "ml_features.csv"
UPDATES_PATH = REPO_ROOT / "data" / "raw" / "spacex_launch_updates.csv"
MODEL_PATH = REPO_ROOT / "models" / "baseline_model.pkl"

# Shared by both models (decision 2026-12-01). Weather is the forecast-style daily weather on
# the launch's planned day (fetch_planned_weather.py), not at the actual liftoff: liftoff
# weather is only known once the launch has already gone, and rockets only lift off in good
# weather, so it hid the storms that cause slips. planned_thunderstorm is in the data but
# not used: the ERA5 archive reports no thunderstorm days at these pads.
NUMERIC_FEATURES = [
    "planned_wind_speed_10m_max",
    "planned_wind_gusts_10m_max",
    "planned_precipitation_sum",
    "planned_cloud_cover_mean",
    "payload_mass_kg",
    "low_weather_go",
]
CATEGORICAL_FEATURES = ["rocket_type"]
FEATURE_COLUMNS = NUMERIC_FEATURES + CATEGORICAL_FEATURES
# Numeric inputs that may be blank: launches missing them are kept, not dropped
# (user decision 2026-11-21, DATA.md §2). Both models handle a blank natively.
OPTIONAL_NUMERIC_FEATURES = ["low_weather_go"]

# low_weather_go (DATA.md §7.10): 1 if the latest weather-go forecast posted after the baseline
# note, before the baseline target, and before the target first moved, was under this percentage; 0 if it
# was at or above it; blank if no forecast was posted in time. Forecasts come a day or two
# before the target, so most launches have none a week out.
LOW_WEATHER_GO_PCT = 50
# A later note counts as moving the target if it shifts it by more than this.
TARGET_MOVE_TOLERANCE = pd.Timedelta(hours=1)

# Each model: target column, the label value we care about catching, and its name.
# delay: on time (0) vs delayed 3+ days (1), for schedule planning.
# slip (added 2026-12-01): launched within SLIP_THRESHOLD_HOURS of the plan (0) vs later (1);
# catches the 1-2 day weather scrubs that the delay target counts as on time.
# The old success/failure model was dropped (2026-11-17); in-flight failures are labelled by
# launch timing like any other launch.
MODELS = {
    "delay": {"target": "is_delayed", "event_value": 1, "event_name": "delays"},
    "slip": {"target": "is_slipped", "event_value": 1, "event_name": "slips"},
}
# Slip definition (data subteam decision 2026-12-01): slipped if the launch came more than
# 12 h after the same baseline target the delay label uses. 12 h ignores holds within one
# launch window but still counts 91% of the launches whose LL2 notes blame weather.
SLIP_THRESHOLD_HOURS = 12

# Delay definition (team decision 2026-11-17, open to change):
# baseline = latest target time stated in an LL2 note posted at least
# DELAY_BASELINE_DAYS before the actual launch; delayed if the launch came more
# than the provider's threshold after that baseline. No baseline -> left blank.
# Labels are by timing only: a launch that failed in flight but lifted off on time is on time.
DELAY_BASELINE_DAYS = 7
# Threshold depends on the launch provider: SpaceX 3 days; NASA and every other
# provider 7 days. Launches without a launch_provider column count as SpaceX, since
# fetch_spacex.py only fetches SpaceX launches today.
DELAY_THRESHOLD_HOURS_BY_PROVIDER = {"SpaceX": 72}
DEFAULT_DELAY_THRESHOLD_HOURS = 7 * 24
DEFAULT_PROVIDER = "SpaceX"

# Launches left out of training (they stay in the data files).
EXCLUDED_LAUNCHES = {
    # Amos-6: exploded on the pad during a pre-launch test, so it never launched.
    # Left out as an outlier (PM decision, 2026-11-08).
    "3622669f-6e06-467a-86f3-47b56b1114c1",
}

# Holdout = newest launches. Start with HOLDOUT_FRACTION; if that holds fewer than
# MIN_TEST_EVENTS events, move the cutoff earlier, up to MAX_HOLDOUT_FRACTION.
HOLDOUT_FRACTION = 0.2
MAX_HOLDOUT_FRACTION = 0.4
MIN_TEST_EVENTS = 10
# Worse planned-day weather may only raise the predicted risk, never lower it (2026-12-01).
# Without this, with ~350 launches, the trees learned noise such as "80 km/h gusts -> safer".
MONOTONE_INCREASING = [
    "planned_wind_speed_10m_max",
    "planned_wind_gusts_10m_max",
    "planned_precipitation_sum",
    "planned_cloud_cover_mean",
    "low_weather_go",
]
# Depth 2 / eta 0.05 / 100 rounds is what evaluate.py's tuning picked for both models on the
# 2026-12-01 data. The old depth 3 / eta 0.1 / 200 rounds overfit the planned-day weather:
# holdout ROC-AUC 0.39 (delay) and 0.53 (slip), with near-flat or inverted calibration.
PARAMS = {
    "objective": "binary:logistic",
    "eval_metric": "logloss",
    "max_depth": 2,
    "eta": 0.05,
    "seed": 42,
    "monotone_constraints": {feature: 1 for feature in MONOTONE_INCREASING},
}
NUM_BOOST_ROUND = 100

# Calibration (MODELING.md §5.1): the balanced class weights, and delays falling from ~30%
# (2021-24) to ~10% (2025-26), make the raw scores far too high to read as a probability.
# Platt scaling is fitted on out-of-sample scores for the launches of the last
# CALIBRATION_MONTHS, each scored by a model trained only on earlier launches (retrained
# every CALIBRATION_STEP launches).
CALIBRATION_MONTHS = 12
CALIBRATION_STEP = 20

# Notes that announce a schedule, e.g. "Now targeting Nov 05 at 02:35 UTC",
# "Delayed to NET December 23", "NET October 5, 2023".
SCHEDULE_NOTE = re.compile(
    r"target|\bNET\b|delay|slip|moved|scheduled|recycl|revert", re.IGNORECASE
)
# Notes that name the launch date without those words, e.g. "GO for launch on June 18",
# "Added launch window for February 16", "Next opportunity on April 19".
LAUNCH_DATE_NOTE = re.compile(
    r"\bgo for\b|\bwindow\b|launch(?:ing)? on|\battempt\b|opportunit|launch time|\bT-0\b|confirmed"
    r"|planned for|pushing to|moving to|back on|expected to",
    re.IGNORECASE,
)
# ...but not ones that cancel a date, e.g. "No longer listed for July 15",
# "Standing down from the August 28 launch opportunities".
NOT_A_TARGET = re.compile(
    r"no longer|standing down|stand down|\bno launch\b|not in position", re.IGNORECASE
)
TARGET_DATE = re.compile(
    r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+"
    r"(\d{1,2})(?:st|nd|rd|th)?\b"
    r"(?:,?\s+(\d{4}))?"
    r"(?:\s+at\s+(?:approximately\s+)?(\d{1,2}):(\d{2})(?::(\d{2}))?)?",
    re.IGNORECASE,
)
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def parse_note_target(comment: str, created_on: pd.Timestamp) -> pd.Timestamp | None:
    """Return the launch target a note announces, or None if it gives no exact day."""
    if not isinstance(comment, str):
        return None
    if not SCHEDULE_NOTE.search(comment) and (
        not LAUNCH_DATE_NOTE.search(comment) or NOT_A_TARGET.search(comment)
    ):
        return None
    match = TARGET_DATE.search(comment)
    if not match:
        return None
    month_name, day, year, hour, minute, second = match.groups()
    month = MONTHS.index(month_name[:3].lower()) + 1
    try:
        date = pd.Timestamp(
            year=int(year) if year else created_on.year, month=month, day=int(day), tz="UTC"
        )
    except ValueError:
        return None
    # Notes rarely give a year: a December note saying "Jan 5" means next January.
    if not year and date < created_on - pd.Timedelta(days=60):
        date = date.replace(year=date.year + 1)
    if hour is None:
        # A day with no time: anything on that day counts as on time.
        return date + pd.Timedelta(days=1)
    return date + pd.Timedelta(hours=int(hour), minutes=int(minute), seconds=int(second or 0))


def delay_threshold(launches: pd.DataFrame) -> pd.Series:
    """Per-launch slip allowed before a launch counts as delayed (SpaceX 72 h, others 7 days)."""
    if "launch_provider" in launches:
        provider = launches["launch_provider"].fillna(DEFAULT_PROVIDER)
    else:
        provider = pd.Series(DEFAULT_PROVIDER, index=launches.index)
    hours = provider.map(DELAY_THRESHOLD_HOURS_BY_PROVIDER).fillna(DEFAULT_DELAY_THRESHOLD_HOURS)
    return pd.to_timedelta(hours, unit="h")


def schedule_notes() -> pd.DataFrame:
    """Every LL2 schedule note that names a launch date, with its parsed target time."""
    updates = pd.read_csv(UPDATES_PATH)
    updates["created_on"] = pd.to_datetime(updates["created_on"], utc=True)
    updates["target"] = [
        parse_note_target(comment, created)
        for comment, created in zip(updates["comment"], updates["created_on"])
    ]
    updates = updates.dropna(subset=["target"])
    updates["target"] = pd.to_datetime(updates["target"], utc=True)
    return updates.sort_values("created_on")


def baseline_notes(launches: pd.DataFrame) -> pd.DataFrame:
    """Per launch_id: the baseline target and when it was announced (created_on).

    The baseline is the latest target in a note posted at least DELAY_BASELINE_DAYS
    before the actual launch. Launches without such a note are absent.
    """
    updates = schedule_notes()
    actual = launches.set_index("launch_id")["launch_timestamp_utc"]
    updates["actual"] = updates["launch_id"].map(actual)
    cutoff = updates["actual"] - pd.Timedelta(days=DELAY_BASELINE_DAYS)
    early = updates[updates["created_on"] <= cutoff]
    return early.groupby("launch_id")[["target", "created_on"]].last()


def baseline_gap(launches: pd.DataFrame) -> pd.Series:
    """Actual launch minus baseline target per launch (NaT when there is no baseline)."""
    baseline = baseline_notes(launches)["target"]
    return launches["launch_timestamp_utc"] - launches["launch_id"].map(baseline)


def delay_labels(launches: pd.DataFrame) -> pd.Series:
    """is_delayed per launch (1/0), or NaN when no target was announced early enough."""
    gap = baseline_gap(launches)
    is_delayed = (gap > delay_threshold(launches)).astype(float)
    return is_delayed.where(gap.notna())


def slip_labels(launches: pd.DataFrame) -> pd.Series:
    """is_slipped per launch (1/0): more than SLIP_THRESHOLD_HOURS after the baseline target.

    NaN when no target was announced early enough. A date-only target counts from the end of
    its day (parse_note_target), so a launch any time on the planned day is not slipped.
    """
    gap = baseline_gap(launches)
    is_slipped = (gap > pd.Timedelta(hours=SLIP_THRESHOLD_HOURS)).astype(float)
    return is_slipped.where(gap.notna())


def low_weather_go_flag(go_pct: float | None) -> float:
    """1.0 if a weather-go % is under LOW_WEATHER_GO_PCT, 0.0 if not, NaN if there is none.

    For a live prediction, pass the GO % the dashboard user entered (None if left empty).
    """
    if go_pct is None or pd.isna(go_pct):
        return np.nan
    return float(go_pct < LOW_WEATHER_GO_PCT)


def forecast_cutoff(baseline: pd.DataFrame, schedule: pd.DataFrame) -> pd.Series:
    """Per launch_id: the latest time a weather-go forecast may be posted and still be used.

    That is the baseline target, or the first later note that moves the target by more than
    TARGET_MOVE_TOLERANCE, whichever comes first. A forecast posted after a move already
    knows about the delay, so using it would leak the outcome.

    baseline: baseline_notes() output (index launch_id; target, created_on).
    schedule: schedule_notes() output (launch_id, created_on, target).
    """
    notes = schedule.join(baseline.add_suffix("_base"), on="launch_id", how="inner")
    moved = notes[
        (notes["created_on"] > notes["created_on_base"])
        & ((notes["target"] - notes["target_base"]).abs() > TARGET_MOVE_TOLERANCE)
    ]
    first_move = moved.groupby("launch_id")["created_on"].min()
    return pd.concat([baseline["target"], first_move], axis=1).min(axis=1)


def low_weather_go_by_launch(
    updates: pd.DataFrame, cutoff: pd.Series, since: pd.Series | None = None
) -> pd.Series:
    """Per launch_id in cutoff: low_weather_go from the latest forecast posted by its cutoff.

    since: per launch_id, the baseline note's created_on. Forecasts posted before it were
    for an earlier target date, so they are ignored.
    """
    since = since if since is not None else pd.Series(dtype=object)
    return pd.Series(
        {
            launch_id: low_weather_go_flag(
                latest_weather_go(updates, launch_id, as_of, since.get(launch_id))
            )
            for launch_id, as_of in cutoff.items()
        },
        dtype=float,
    )


def load_launches() -> pd.DataFrame:
    df = pd.read_csv(FEATURES_PATH)
    df = df[~df["launch_id"].isin(EXCLUDED_LAUNCHES)].copy()
    df["mission_success"] = df["mission_success"].map(
        {True: 1, False: 0, "True": 1, "False": 0}
    )
    df["launch_timestamp_utc"] = pd.to_datetime(df["launch_timestamp_utc"], utc=True)
    df["is_delayed"] = delay_labels(df)
    df["is_slipped"] = slip_labels(df)
    baseline = baseline_notes(df)
    cutoff = forecast_cutoff(baseline, schedule_notes())
    df["low_weather_go"] = df["launch_id"].map(
        low_weather_go_by_launch(pd.read_csv(UPDATES_PATH), cutoff, baseline["created_on"])
    )
    return df.sort_values("launch_timestamp_utc").reset_index(drop=True)


def usable_launches(
    launches: pd.DataFrame, target: str, numeric_features: list[str] = NUMERIC_FEATURES
) -> pd.DataFrame:
    """Labelled launches with every numeric model input present, sorted by launch time.

    Missing-data policy (DATA.md §2): a launch missing a numeric value the model uses
    is left out of training and evaluation. Text/category gaps (rocket_type) and the
    OPTIONAL_NUMERIC_FEATURES are kept. The data files themselves keep every launch.
    """
    labelled = launches.dropna(subset=[target])
    required = [c for c in numeric_features if c not in OPTIONAL_NUMERIC_FEATURES]
    missing = labelled[required].isna()
    dropped = {column: int(count) for column, count in missing.sum().items() if count}
    if dropped:
        print(f"  Left out {int(missing.any(axis=1).sum())} of {len(labelled)} labelled "
              f"launches missing a numeric model input: {dropped}")
    complete = labelled[~missing.any(axis=1)]
    return complete.sort_values("launch_timestamp_utc").reset_index(drop=True)


def prepare_features(df: pd.DataFrame, rocket_categories: list[str]) -> pd.DataFrame:
    """Select model inputs; rocket types unseen in training become missing.

    An optional input the caller did not supply (e.g. no weather-go forecast yet) is blank.
    """
    absent = {c: np.nan for c in OPTIONAL_NUMERIC_FEATURES if c not in df}
    features = df.assign(**absent)[FEATURE_COLUMNS].copy()
    for column in NUMERIC_FEATURES:
        features[column] = pd.to_numeric(features[column], errors="coerce")
    features["rocket_type"] = pd.Categorical(
        features["rocket_type"], categories=rocket_categories
    )
    return features


def class_weights(labels: pd.Series) -> np.ndarray:
    # Weight each class so both count equally in total; the rare class gets weighted up.
    counts = labels.value_counts()
    return labels.map(len(labels) / (len(counts) * counts)).to_numpy()


def train(df: pd.DataFrame, target: str, rocket_categories: list[str]) -> xgb.Booster:
    labels = df[target].astype(int)
    dtrain = xgb.DMatrix(
        prepare_features(df, rocket_categories),
        label=labels,
        weight=class_weights(labels),
        enable_categorical=True,
    )
    return xgb.train(PARAMS, dtrain, num_boost_round=NUM_BOOST_ROUND)


def predict_probability(
    booster: xgb.Booster, df: pd.DataFrame, rocket_categories: list[str]
) -> np.ndarray:
    """Probability that the target is 1 (delayed)."""
    dmatrix = xgb.DMatrix(
        prepare_features(df, rocket_categories), enable_categorical=True
    )
    return booster.predict(dmatrix)


def logit(probabilities: np.ndarray) -> np.ndarray:
    p = np.clip(np.asarray(probabilities, dtype=float), 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def platt(scores: np.ndarray, slope: float, intercept: float) -> np.ndarray:
    """Calibrated probability: a logistic curve on the logit of the raw score."""
    return 1 / (1 + np.exp(-(slope * logit(scores) + intercept)))


def fit_platt(scores: np.ndarray, labels: np.ndarray, steps: int = 50) -> tuple[float, float]:
    """Fit Platt's slope and intercept by maximum likelihood (Newton's method)."""
    labels = np.asarray(labels, dtype=float)
    if labels.min() == labels.max():
        raise ValueError("Calibration needs both delayed and on-time launches.")
    X = np.column_stack([logit(scores), np.ones(len(labels))])
    w = np.zeros(2)
    for _ in range(steps):
        p = 1 / (1 + np.exp(-X @ w))
        gradient = X.T @ (labels - p)
        hessian = X.T @ (X * (p * (1 - p))[:, None]) + 1e-9 * np.eye(2)
        step = np.linalg.solve(hessian, gradient)
        w += step
        if np.abs(step).max() < 1e-10:
            break
    return float(w[0]), float(w[1])


def out_of_sample_scores(
    df: pd.DataFrame, target: str, rocket_categories: list[str], start: int
) -> np.ndarray:
    """Raw scores for df.iloc[start:], each from a model trained only on earlier launches."""
    scores = np.full(len(df), np.nan)
    for i in range(start, len(df), CALIBRATION_STEP):
        block = df.iloc[i:i + CALIBRATION_STEP]
        booster = train(df.iloc[:i], target, rocket_categories)
        scores[i:i + len(block)] = predict_probability(booster, block, rocket_categories)
    return scores


def fit_calibration(df: pd.DataFrame, target: str, rocket_categories: list[str]) -> dict:
    """Platt calibration fitted on the last CALIBRATION_MONTHS of the date-sorted df."""
    times = df["launch_timestamp_utc"]
    window_start = times.iloc[-1] - pd.DateOffset(months=CALIBRATION_MONTHS)
    start = int(np.searchsorted(times, window_start))
    scores = out_of_sample_scores(df, target, rocket_categories, start)[start:]
    labels = df[target].astype(int).to_numpy()[start:]
    slope, intercept = fit_platt(scores, labels)
    return {
        "method": "platt",
        "slope": slope,
        "intercept": intercept,
        "fitted_on_launches": len(labels),
        "fitted_on_delays": int(labels.sum()),
        "window_start": times.iloc[start],
        "window_end": times.iloc[-1],
    }


def model_inputs(
    rocket_type: str,
    payload_mass_kg: float,
    wind_speed_max_kmh: float | None = None,
    wind_gusts_max_kmh: float | None = None,
    precipitation_mm: float | None = None,
    cloud_cover_pct: float | None = None,
    weather_go_pct: float | None = None,
) -> pd.DataFrame:
    """One launch as a model input row, shared by the dashboard and src/physics.

    Weather is the forecast for the planned launch day (UTC): max wind and max gust in km/h,
    total precipitation in mm, mean cloud cover in %. weather_go_pct is the 45th Weather
    Squadron "% GO" the user entered (None = no forecast yet). Any None is passed to the
    model as missing, which XGBoost handles, but a prediction is better with all of them.
    """
    def number(value):
        return np.nan if value is None else float(value)

    return pd.DataFrame([{
        "planned_wind_speed_10m_max": number(wind_speed_max_kmh),
        "planned_wind_gusts_10m_max": number(wind_gusts_max_kmh),
        "planned_precipitation_sum": number(precipitation_mm),
        "planned_cloud_cover_mean": number(cloud_cover_pct),
        "payload_mass_kg": number(payload_mass_kg),
        "low_weather_go": low_weather_go_flag(weather_go_pct),
        "rocket_type": rocket_type,
    }])[FEATURE_COLUMNS]


def predict_calibrated(saved: dict, name: str, features: pd.DataFrame) -> np.ndarray:
    """Calibrated probability from one model ("delay" or "slip") in the saved model file.

    Use this when the number is read as a probability or risk. predict_probability()
    gives the raw score, which only ranks launches (it is far too high on average).
    """
    model = saved["models"][name]
    raw = predict_probability(model["booster"], features, saved["rocket_categories"])
    calibration = model["calibration"]
    return platt(raw, calibration["slope"], calibration["intercept"])


def predict_delay_probability(saved: dict, features: pd.DataFrame) -> np.ndarray:
    """Calibrated chance of a 3+ day delay, from models/baseline_model.pkl."""
    return predict_calibrated(saved, "delay", features)


def predict_slip_probability(saved: dict, features: pd.DataFrame) -> np.ndarray:
    """Calibrated chance of launching more than SLIP_THRESHOLD_HOURS late."""
    return predict_calibrated(saved, "slip", features)


def roc_auc(labels: np.ndarray, scores: np.ndarray) -> float | None:
    # Rank-based AUC: chance that a random positive scores above a random negative.
    n_pos = (labels == 1).sum()
    n_neg = (labels == 0).sum()
    if n_pos == 0 or n_neg == 0:
        return None
    ranks = pd.Series(scores).rank().to_numpy()
    return (ranks[labels == 1].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg)


def holdout_split(df: pd.DataFrame, spec: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split date-sorted launches into older train / newer test, keeping time order.

    The newest HOLDOUT_FRACTION is the starting test set. If it has fewer than
    MIN_TEST_EVENTS events, the cutoff moves earlier one launch at a time until it
    does, but the test set never exceeds MAX_HOLDOUT_FRACTION.
    """
    is_event = (df[spec["target"]] == spec["event_value"]).to_numpy()
    events_from = np.cumsum(is_event[::-1])[::-1]  # events in df.iloc[i:]
    split = int(len(df) * (1 - HOLDOUT_FRACTION))
    earliest = int(len(df) * (1 - MAX_HOLDOUT_FRACTION))
    while split > earliest and events_from[split] < MIN_TEST_EVENTS:
        split -= 1
    return df.iloc[:split], df.iloc[split:]


def report_holdout(df: pd.DataFrame, spec: dict, rocket_categories: list[str]) -> None:
    train_df, test_df = holdout_split(df, spec)
    booster = train(train_df, spec["target"], rocket_categories)

    labels = test_df[spec["target"]].astype(int).to_numpy()
    probs = predict_probability(booster, test_df, rocket_categories)
    predicted_event = (probs >= 0.5).astype(int) == spec["event_value"]
    actual_event = labels == spec["event_value"]
    auc = roc_auc(labels, probs)
    name = spec["event_name"]

    print(
        f"  Holdout check: trained on {len(train_df)} launches up to "
        f"{train_df['launch_timestamp_utc'].max():%Y-%m-%d}, "
        f"tested on the newest {len(test_df)} ({len(test_df) / len(df):.0%})"
    )
    if actual_event.sum() < MIN_TEST_EVENTS:
        print(f"    Warning: fewer than {MIN_TEST_EVENTS} {name} even with a "
              f"{MAX_HOLDOUT_FRACTION:.0%} holdout; treat these numbers as rough.")
    print(f"    {name.capitalize()} in test set:".ljust(28) + f"{actual_event.sum()}")
    print(f"    Accuracy:".ljust(28) + f"{(predicted_event == actual_event).mean():.3f}")
    print(f"    {name.capitalize()} caught:".ljust(28)
          + f"{(predicted_event & actual_event).sum()} of {actual_event.sum()}")
    print(f"    False alarms:".ljust(28) + f"{(predicted_event & ~actual_event).sum()}")
    print(f"    ROC-AUC:".ljust(28) + (f"{auc:.3f}" if auc is not None
                                        else "n/a (test set has only one outcome)"))

    # Calibration fitted on the training launches only, then checked on the holdout.
    calibration = fit_calibration(train_df, spec["target"], rocket_categories)
    calibrated = platt(probs, calibration["slope"], calibration["intercept"])
    print(f"    Mean probability:".ljust(28)
          + f"raw {probs.mean():.3f}, calibrated {calibrated.mean():.3f}, "
            f"actual rate {labels.mean():.3f}")
    print(f"    Brier score:".ljust(28)
          + f"raw {np.mean((probs - labels) ** 2):.3f}, "
            f"calibrated {np.mean((calibrated - labels) ** 2):.3f} (lower is better)")


def main() -> None:
    launches = load_launches()
    rocket_categories = sorted(launches["rocket_type"].dropna().unique())
    saved_models = {}

    for name, spec in MODELS.items():
        # Unlabelled launches have nothing to learn from; incomplete ones are left out (DATA.md §2).
        df = usable_launches(launches, spec["target"])
        events = (df[spec["target"]] == spec["event_value"]).sum()
        print(f"{name} model: {len(df)} labelled launches ({events} {spec['event_name']})")
        report_holdout(df, spec, rocket_categories)
        calibration = fit_calibration(df, spec["target"], rocket_categories)
        print(f"  Calibration: Platt slope {calibration['slope']:.3f}, intercept "
              f"{calibration['intercept']:.3f}, fitted on {calibration['fitted_on_launches']} "
              f"launches ({calibration['fitted_on_delays']} {spec['event_name']}) from "
              f"{calibration['window_start']:%Y-%m-%d} to {calibration['window_end']:%Y-%m-%d}")
        saved_models[name] = {
            "booster": train(df, spec["target"], rocket_categories),
            "calibration": calibration,
            "target": spec["target"],
            "trained_on_rows": len(df),
        }

    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(MODEL_PATH, "wb") as file:
        pickle.dump(
            {
                "models": saved_models,
                "feature_columns": FEATURE_COLUMNS,
                "rocket_categories": rocket_categories,
                "params": PARAMS,
                "num_boost_round": NUM_BOOST_ROUND,
                "delay_definition": {
                    "baseline_days_before_launch": DELAY_BASELINE_DAYS,
                    "threshold_hours_by_provider": DELAY_THRESHOLD_HOURS_BY_PROVIDER,
                    "default_threshold_hours": DEFAULT_DELAY_THRESHOLD_HOURS,
                    "slip_threshold_hours": SLIP_THRESHOLD_HOURS,
                },
            },
            file,
        )
    print(f"Saved {', '.join(saved_models)} models to {MODEL_PATH}")


if __name__ == "__main__":
    main()
