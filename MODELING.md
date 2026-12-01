# Modeling Overview

How the launch-delay model is built, trained, and evaluated. This file describes the code on `main` unless a section says otherwise.

**Status (2026-11-17):**
- **Reframed: the model predicts on time vs delayed.** The success/failure model was dropped; there is no failure class (§1, §2).
- Baseline training: `src/models/train_model.py` (PR #48).
- Evaluation and tuning: `src/models/evaluate.py` (PR #49), **not yet run end to end**.
- RandomForest comparison model: `src/models/train_random_forest.py` on `data/random-forest` (§5.1).
- Results (§7) and feature importance (§8): **placeholders** until the model techniques are implemented and compared on the same data.
- Upper-level winds: in the feature table; used by the RandomForest, not yet by XGBoost on `main`. See §9.1.
- **Weather-go forecast input (2026-11-21, branch `data/weather-go-feature`):** `low_weather_go`, an optional input that is blank until a forecast is posted a day or two before launch (§3).
- **Planned-day weather and a second model (2026-12-01, branch `data/planned-day-weather`, data subteam decision):** a storm scored the same as a calm day because the weather inputs were measured at the actual liftoff, and most weather scrubs slip 1-2 days, which the 3-day `delay` label counts as on time. Changes: a new `slip` model (launched more than 12 h after the plan, §2.2); both models now use the daily weather on the **planned** launch day instead of liftoff weather (§3); worse weather may only raise the risk (monotone constraints, §5); and the tuned settings from `evaluate.py` (§5). One shared `model_inputs()` builds a prediction row for the dashboard and `src/physics/trajectory.py`.

---

## 1. Model

Two binary XGBoost classifiers with the same inputs (§3), saved together in `models/baseline_model.pkl`. Both are measured from the same baseline target (§2).

| Model | Target column | Label = 1 means | Use |
|---|---|---|---|
| `delay` | `is_delayed` | Launch lifted off more than its provider's threshold after its baseline target: 72 h for SpaceX, 7 days for others (§2.1) | Schedule planning: will it slip by days? |
| `slip` (added 2026-12-01) | `is_slipped` | Launch lifted off more than 12 h after its baseline target (§2.2) | Weather and scrub risk: will it miss the planned day? |

Each model outputs the probability of its event; the on-time probability is `1 − p`. Read it through `predict_delay_probability()` / `predict_slip_probability()` (or `predict_calibrated(saved, name, features)`), which apply the calibration in §5.1. Build the `features` row with `model_inputs()` (§3). The raw XGBoost score from `predict_probability()` only ranks launches; it is not a usable probability.

**Why no failure class (2026-11-17):** the old `success` model predicted `mission_success`, which had 15 failures in 743 launches. The project now asks whether a launch happens on schedule, not whether it blows up. Amos-6, the only vehicle that exploded before launching, stays excluded. The 14 in-flight failures all lifted off, so they are labelled by timing like any other launch. They can be dropped later if the team decides to.

The pickle holds a dict with `models` (`{"delay": {...}, "slip": {...}}`, each an XGBoost `Booster` plus its `calibration`: method, slope, intercept, and the launches it was fitted on), `feature_columns`, `rocket_categories`, `params`, `num_boost_round`, and `delay_definition` (which also holds `slip_threshold_hours`). Use the saved `rocket_categories` when preparing features for prediction so the categorical encoding matches training.

---

## 2. Labels

### 2.1 Launch delay

There is no delay field in the API, so `train_model.py` derives one from LL2 schedule notes saved in `data/raw/spacex_launch_updates.csv` (written by `fetch_spacex.py`).

1. Keep notes that announce a schedule and contain a full date (month and day), for example "Now targeting Nov 05 at 02:35 UTC". A note qualifies if it has a schedule keyword (*target, NET, delay, slip, moved, scheduled, recycle, revert*), or a launch-date phrase (*GO for, window, launch on, attempt, opportunity, launch time, T-0, confirmed, planned for, pushing to, moving to, back on, expected to*) as long as it does not cancel a date (*no longer, standing down, no launch, not in position*). Month-only notes such as "NET April" are not used, because they give no exact day.
2. Parse the target date and time. If a note gives a day but no time, the whole day counts as on time. If it gives no year, the year is inferred from when the note was posted.
3. **Baseline:** the latest target announced in a note posted **at least 7 days** before the actual launch.
4. **Delayed:** the actual launch came more than the provider's threshold after the baseline: **72 hours (3 days) for SpaceX, 7 days for NASA and every other provider**. Otherwise it is **on time**, whatever happened after liftoff.
5. Launches with no qualifying note have a missing label and are excluded from the delay model. On the 2026-11-17 fetch, 367 of 745 launches have a label (80 delayed, 22%), all from 2020-12-19 onward. After the missing-data policy (§3), 327 (72 delayed) are usable once `upper_wind_max_kmh` is an input (20 lack a payload mass, 20 lack the upper wind). Most unlabelled launches since 2021 have only early notes with no date in the text ("Added launch.", "GO for launch."), which no parser can recover; a shorter baseline window would add launches but lose most of the delays, so it stays at 7 days.

| Constant | Value | Meaning |
|---|---|---|
| `DELAY_BASELINE_DAYS` | 7 | How far before launch the baseline note must be posted |
| `DELAY_THRESHOLD_HOURS_BY_PROVIDER` | `{"SpaceX": 72}` | Slip beyond the baseline that counts as delayed, per provider |
| `DEFAULT_DELAY_THRESHOLD_HOURS` | 168 (7 days) | Threshold for NASA and any provider not listed above |

**The delay window depends on the launch provider** (PM decision, 2026-11-17):

| Provider | Baseline | Delay threshold | Status |
|---|---|---|---|
| SpaceX | Latest target announced ≥ 7 days before launch | > 72 h (3 days) | In use (was 24 h, set 2026-11-08) |
| NASA and all other providers | Same rule | > 7 days | Defined, but no such launches are fetched yet |

`delay_threshold()` reads a `launch_provider` column when the feature table has one. Launches without one count as SpaceX, because `fetch_spacex.py` only fetches SpaceX. A fetcher that adds other providers must also fill `launch_provider`.

The 3-day and 7-day figures are **team definitions**. We found no published SpaceX rule that defines a delay. The 7-day threshold is separate from the 7-day baseline rule (`DELAY_BASELINE_DAYS`); they just happen to match.

Amos-6 (exploded on the pad in 2016, never launched) is excluded from training.

### 2.2 Launch slip (added 2026-12-01)

`slip_labels()`: **slipped** if the launch came more than `SLIP_THRESHOLD_HOURS` (**12 h**) after the same baseline target as §2.1; otherwise not slipped. No baseline → missing label, exactly as for `is_delayed`. A date-only target counts from the end of its day, so for those launches "slipped" means launched more than 12 h after the planned day ended.

**Why a second label (data subteam decision, 2026-12-01):** weather scrubs are usually 1-2 day recycles, which the 3-day `delay` label counts as on time. Of the 367 launches with a baseline, 193 went up between 1 h and 3 days late. Of the 34 whose LL2 notes blame weather, only 44% count as delayed, against 91% as slipped. The threshold was chosen from this table (2026-12-01 data):

| Threshold | Launches counted as slipped | Weather-blamed launches counted |
|---|---|---|
| 1 h | 74% | 97% |
| 6 h | 64% | 94% |
| **12 h (chosen)** | **60%** | **91%** |
| 24 h | 52% | 85% |
| 72 h (= `delay`) | 22% | 44% |

12 h ignores holds within one launch window (1 h would count 81% of the launches with a timed target as slipped) but still counts nearly every weather scrub. 24 h would put a standard "24 h recycle" right on the line. The `delay` label is unchanged and stays for schedule planning.

---

## 3. Features

| Feature | Type | Units | Source |
|---|---|---|---|
| `planned_wind_speed_10m_max` | numeric | km/h | Open-Meteo daily max surface wind on the **planned launch day** (UTC day of the baseline target), at the pad ([`DATA.md`](DATA.md) §4.8) |
| `planned_wind_gusts_10m_max` | numeric | km/h | Same day, max gust |
| `planned_precipitation_sum` | numeric | mm | Same day, total precipitation |
| `planned_cloud_cover_mean` | numeric | % | Same day, mean cloud cover |
| `payload_mass_kg` | numeric | kg | GCAT `OrbPay` (tonnes × 1000), matched to each LL2 launch by time. Missing when GCAT has no real value (see [`DATA.md`](DATA.md) §8) |
| `low_weather_go` | numeric, optional | 1 / 0 / blank | LL2 schedule notes: 1 if the latest weather-go forecast posted after the baseline note, before the baseline target and before the target moved was under 50% GO, 0 if 50% or more, blank if none ([`DATA.md`](DATA.md) §7.10) |
| `rocket_type` | categorical | — | LL2 rocket configuration name |

Both models use this one list (`NUMERIC_FEATURES` + `CATEGORICAL_FEATURES` in `train_model.py`; data subteam decision 2026-12-01). The RandomForest on `data/random-forest` still uses the old inputs; it would need the same change if merged.

- **Why planned-day weather replaced liftoff weather (2026-12-01).** The old inputs (`temperature_2m`, `wind_speed_10m`, `precipitation`, `cloud_cover`) were the conditions at the actual liftoff. They are only known once the launch has gone, and rockets only lift off in acceptable weather, so a launch a storm pushed back was recorded with the clear weather of the day it flew: only 7 of 746 rows had more than 2 mm of rain. A full storm scored about the same delay risk as a calm day. The planned-day weather is what a user can know in advance (as a forecast). Launches whose notes blame weather had clearly worse planned-day weather (median gust 49 vs 41 km/h, rain 1.9 vs 0.1 mm, cloud 82% vs 54%). The liftoff columns stay in the data for the physics team.
- **Daily, not hourly:** 286 of the 367 baseline targets are a date with no time, so there is no hour to look up.
- **`planned_thunderstorm` is in the data but not an input:** the ERA5 archive reports no thunderstorm weather codes (95-99) at these pads; its highest code is 65 (heavy rain).
- **Training uses observed weather, a live prediction uses a forecast.** Fine for "what if" use in the dashboard; a forecast archive (DATA.md §10, option C) would match live use better.
- **`model_inputs()`** builds one prediction row from plain arguments (rocket, payload, planned-day max wind, max gust, rain, cloud, GO %). The dashboard and `src/physics/trajectory.py` should both use it, so the input list lives in one place. Any argument left as `None` is passed as missing.
- Weather units are Open-Meteo's defaults (km/h, mm, %), since the fetchers don't request other units. The m/s conversion in `clean_data.py` only affects `data/interim/cleaned_launches.csv`, which the model does not read.
- **Missing-data policy ([`DATA.md`](DATA.md) §2):** a launch missing any numeric model input is left out of training and evaluation (`usable_launches()`, which keys on `NUMERIC_FEATURES`). Missing `rocket_type` is kept, and so is a missing `low_weather_go` (`OPTIONAL_NUMERIC_FEATURES`). No imputation is done. At prediction time a missing number is still passed to the model as `NaN`; whether predictions should refuse instead is an open question.
- **`low_weather_go` makes the model partly short-range.** A week before launch it is almost always blank, and the model works from the other inputs. Once the 45th Weather Squadron forecast is out (a median of 1.4 days before the target), the input fills in and sharpens the prediction. On the 2026-11-17 data, adding it raised the `train_model.py` holdout ROC-AUC from 0.52 to 0.60, and the calibration slope rose from 0.05 to 0.25, so predictions now spread out instead of sitting near the base rate. With tuning, `evaluate.py` gives a holdout ROC-AUC of 0.68 and ranks it first by gain. **For a live prediction, the user enters the GO %** (decided 2026-11-21): the dashboard passes `low_weather_go_flag(go_pct)`, which gives 1 under 50, 0 at 50 or more, and blank when the field is empty. Leaving the column out also counts as blank. Only the side of 50 matters, so 10% and 49% give the same prediction. No automatic fetch is planned. If the dashboard later adds an upcoming-launches view or live tracking of predictions, `low_weather_go_flag(latest_weather_go(updates, launch_id, as_of=now))` can fill it from LL2's upcoming-launch notes (15 calls/hour, so it would need a cache).
- **The models depend heavily on `low_weather_go` (checked 2026-12-01).** Removing it drops holdout ROC-AUC from 0.61 to 0.54 (`delay`) and from 0.62 to 0.51 (`slip`). Without it the `slip` calibration slope turns negative (−0.17), which inverts the scores, so a storm comes out *lower* than a calm day. The planned-day weather alone relates to slips in older launches, but not in the last 12 months the calibration is fitted on. In practice the models are a "once the forecast is out" tool: a week before launch, with no GO % yet, predictions stay close to the average rate.
- `rocket_type` uses XGBoost's native categorical support. Rocket types not seen in training become missing at prediction time.

---

## 4. Feature engineering pipeline

```
fetch_spacex.py           → data/raw/spacex_launches.csv, data/raw/spacex_launch_updates.csv
fetch_weather.py          → data/raw/historical_weather.csv     (liftoff-time weather)
fetch_planned_weather.py  → data/raw/planned_day_weather.csv    (planned-day weather)
build_features.py         → data/processed/ml_features.csv      (left joins on launch_id)
train_model.py            → models/baseline_model.pkl
```

`fetch_planned_weather.py` imports `baseline_notes()` from `train_model.py` to find each launch's planned day (data subteam decision 2026-12-01), so it reads the raw LL2 files and must run after `fetch_spacex.py`. It makes one Open-Meteo request per launch pad for the whole date range.

`build_features.py` checks that each weather row matches its launch's time and pad coordinates. It used to add two derived columns, `wind_speed_ratio` (always 1, built from the placeholder copy of surface wind `high_altitude_wind_assumed`) and `payload_ratio` (always empty, no capacity column). All three were removed on 2026-11-18 because they carried no information; [`DATA.md`](DATA.md) §7.2 explains why neither ratio was rebuilt from real data.

---

## 5. Training and hyperparameters

| Setting | Value |
|---|---|
| Objective | `binary:logistic` |
| Eval metric | `logloss` |
| `max_depth` | 2 (was 3) |
| `eta` (learning rate) | 0.05 (was 0.1) |
| Boosting rounds | 100 (was 200) |
| Monotone constraints | Risk can only rise with `planned_wind_speed_10m_max`, `planned_wind_gusts_10m_max`, `planned_precipitation_sum`, `planned_cloud_cover_mean` and `low_weather_go` (`MONOTONE_INCREASING`) |
| Seed | 42 |
| Class weighting | Each class weighted so both contribute equally in total, which upweights the rare class |
| Decision threshold | 0.5 |

**Why the settings changed (2026-12-01):** with the planned-day inputs, the old depth 3 / eta 0.1 / 200 rounds overfit: holdout ROC-AUC 0.39 (`delay`) and 0.53 (`slip`), with a negative or near-zero calibration slope, so a storm scored no higher than a calm day. `evaluate.py`'s tuning picked depth 2 / eta 0.05 for both models. With roughly 350 launches the trees could also learn noise such as "80 km/h gusts → safer"; the monotone constraints rule that out. Together they gave a holdout ROC-AUC of 0.61 (`delay`) and 0.62 (`slip`). `evaluate.py` copies `PARAMS`, so its tuning keeps the constraints. `tests/test_planned_weather.py` checks that worse weather never lowers the score.

The script prints a quick check before saving: it trains on older launches and reports accuracy, events caught, false alarms, ROC-AUC, and the mean probability and Brier score before and after calibration on the newest ones (holdout rule in §6). The **saved** model is then retrained on all labelled launches.

### 5.1 Probability calibration

**Why:** the raw scores are far too high. On the 2025-26 launches they averaged 0.34 while 11% were actually delayed. Two causes add up: the class weighting trains the model as if delays and on-time launches were equally common, and delays fell from about 30% (2021-24) to about 10% (2025-26), so the model learned from years with more delays. `trajectory.py` (on `physics/ml-solver-fusion`) maps the probability to a risk level at 0.05 and 0.20, so with raw scores nearly every simulation came out "high".

**How (decided 2026-11-18):** Platt scaling, a logistic curve on the logit of the raw score, `p = 1 / (1 + exp(-(slope · logit(raw) + intercept)))`. It is fitted on the launches of the last 12 months (`CALIBRATION_MONTHS`). Each of those launches is scored by a model trained only on earlier launches (retrained every 20 launches, `CALIBRATION_STEP`), so the curve sees honest out-of-sample scores. The slope and intercept are stored in the pickle. A positive slope keeps the order of the raw scores, so ROC-AUC is unchanged. The fit uses numpy only (no new dependency); `tests/test_calibration.py` checks it.

**Methods compared** (2026-11-18, on 2025-26 launches: 148 launches, 16 delays, actual rate 0.108; each method fitted only on earlier launches):

| Method | Mean predicted | Brier | Log loss |
|---|---|---|---|
| Raw score (before) | 0.336 | 0.189 | 0.560 |
| Undo the class weights | 0.192 | 0.128 | 0.405 |
| Undo the weights, then shift to the last-12-month rate | 0.161 | 0.119 | 0.392 |
| **Platt, last 12 months (chosen)** | 0.185 | **0.104** | **0.362** |
| Platt, last 24 months | 0.233 | 0.114 | 0.397 |
| No model: quote the last-12-month delay rate | 0.199 | 0.106 | 0.369 |

**Cautions:**

- **The calibrated output used to be nearly constant.** On the 2026-11-17 data the slope was about 0.05, so every launch got 0.05 to 0.08 whatever the weather. On the 2026-12-01 data, with the §3 and §5 changes, the slopes are 0.51 (`delay`, fitted on 92 launches with 6 delays) and 0.35 (`slip`, 92 launches with 39 slips). For a Falcon 9 with a 15.5 t payload: `slip` 48% calm, 60% in a storm (45 km/h wind, 80 km/h gusts, 20 mm rain, full cloud), 61% in a storm with GO 20%, 35% when calm with GO 95%; `delay` 8%, 12%, 12% and 5%.
- **A negative slope inverts the model.** If the raw scores run opposite to the outcomes in the last 12 months, the fit returns a negative slope and riskier launches get *lower* probabilities. It happened with the old settings (§5) and without `low_weather_go` (§3). Check the sign `train_model.py` prints after every retrain.
- **It is only barely better than quoting the recent delay rate** (Brier 0.104 vs 0.106).
- **It lags a falling delay rate.** Fitted on the past, it still overshoots when delays keep falling (0.185 vs 0.108 above).
- **With so few delays the fit can move a lot** from one data refresh to the next. Check the slope that `train_model.py` prints.

---

## 6. Validation method

`src/models/evaluate.py` (PR #49):

1. Sort labelled launches by date and hold out the **newest launches**. They are not used for tuning. The holdout starts at the newest 20%. If that contains fewer than `MIN_TEST_EVENTS` (10) delays, the cutoff moves earlier until it does, up to `MAX_HOLDOUT_FRACTION` (40%). Time order is kept, so the model never trains on launches newer than the ones it is tested on. If 40% still has too few delays, the script prints a warning. Both constants are in `train_model.py`, and both scripts use the same `holdout_split()`.
2. **Grid search** on the training split (every launch older than the holdout) using **5-fold `TimeSeriesSplit`**. Each fold trains on the past and tests on the future.

   | Parameter | Values |
   |---|---|
   | `max_depth` | 2, 3, 4 |
   | `eta` | 0.05, 0.1 |
   | Boosting rounds | 100, 200 |

   Selection rule: highest mean ROC-AUC across folds where it is defined (both classes present). If no fold has a defined ROC-AUC, it falls back to the §5 settings.
3. Re-run cross-validation with the chosen settings.
4. Score the holdout once.
5. Compute feature importance by **gain** on the training split.

Metrics, reported per fold and on the holdout: **accuracy, precision, recall, F1, ROC-AUC and PR-AUC** (average precision). Precision, recall, F1 and PR-AUC treat a **delay** as the positive class. Delays are the minority class, so accuracy alone is misleading: a model that always says "on time" scores high. Read accuracy alongside precision and recall. Output goes to `reports/model_evaluation.json`.

---

## 7. Results

> **Placeholder.** Filled in once the model techniques (XGBoost, RandomForest, and any third) are implemented and run on the same labels and holdout, so their metrics can be compared side by side.

XGBoost rows: `evaluate.py` on the 2026-12-01 data (planned-day weather, §3; monotone constraints, §5). 347 usable labelled launches each (20 lack a payload mass). The RandomForest row is still to come.

| Model | Labelled launches | Events | Best settings | CV mean ROC-AUC | Holdout accuracy | Holdout precision | Holdout recall | Holdout F1 | Holdout ROC-AUC | Holdout PR-AUC |
|---|---|---|---|---|---|---|---|---|---|---|
| XGBoost `delay` | 347 | 75 delays | depth 2, eta 0.05, 200 rounds | 0.570 (5 folds) | 0.602 | 0.156 | 0.700 | 0.255 | 0.617 | 0.193 |
| XGBoost `slip` | 347 | 205 slips | depth 2, eta 0.05, 100 rounds | 0.690 (5 folds) | 0.571 | 0.488 | 0.724 | 0.583 | 0.616 | 0.503 |
| RandomForest | TBD | TBD | TBD | n/a (not in `evaluate.py` yet) | TBD | TBD | TBD | TBD | TBD | TBD |

The `delay` holdout has only 10 delays (103 launches), so its numbers are rough. **Same evaluation with the old liftoff-weather inputs, on the same data:** `delay` CV 0.597 / holdout 0.701, `slip` CV 0.697 / holdout 0.582. The planned-day inputs score about the same for `slip` and lower for `delay`. They were kept because the liftoff values can't be known before launch and gave no storm response (§3).

Things to note once results arrive:
- Delays may be rare in some time folds. ROC-AUC and PR-AUC are undefined for folds with no delays, and those folds are skipped. Report how many folds were valid.
- The delay model only covers launches with schedule notes, mostly from 2020 onward. It should not be read as covering earlier launches.

---

## 8. Feature importance

> **Placeholder.** Filled in alongside §7. XGBoost importance comes from `feature_importance` in `reports/model_evaluation.json` (gain); the RandomForest prints impurity-based importance, which is on a different scale.

From `evaluate.py` on the 2026-12-01 data:

| Rank | `delay` feature | Gain | `slip` feature | Gain |
|---|---|---|---|---|
| 1 | `low_weather_go` | 2.44 | `low_weather_go` | 9.28 |
| 2 | `planned_cloud_cover_mean` | 2.28 | `planned_precipitation_sum` | 3.95 |
| 3 | `planned_wind_speed_10m_max` | 1.64 | `planned_wind_gusts_10m_max` | 3.34 |
| 4 | `payload_mass_kg` | 1.52 | `planned_cloud_cover_mean` | 1.98 |
| 5 | `planned_wind_gusts_10m_max` | 1.14 | `planned_wind_speed_10m_max` | 1.82 |
| 6 | `planned_precipitation_sum` | 0.97 | `payload_mass_kg` | 1.44 |
| 7 | `rocket_type` | 0.00 | `rocket_type` | 0.87 |

A gain of 0 means the feature was never used in a split. Gain shows how much a feature helps the trees. It does not show which direction it pushes predictions.

---

## 9. Known gaps

### 9.1 Upper-level winds

The project's issue #36 asks how upper-level wind shear affects predictions. Where things stand:

| Piece | Where | Status |
|---|---|---|
| Upper-air data | `fetch_weather.py` on `main` (PR #38, via `data/integration`) | Measured NOAA IGRA2 radiosonde winds: `upper_wind_max_kmh`, `upper_wind_max_alt_km`, and `upper_wind_speed_{2..30}km_kmh` / `upper_wind_dir_{2..30}km_deg`, all in km/h ([`DATA.md`](DATA.md) §9). On the 2026-11-17 fetch, 708 of 745 launches have `upper_wind_max_kmh` |
| XGBoost | `train_model.py` | **Not used on `main`.** `feature/add-windspeed` adds `upper_wind_max_kmh` to `NUMERIC_FEATURES` (not merged yet) |
| RandomForest | `train_random_forest.py` on `data/random-forest` | Uses `upper_wind_max_kmh` (§5.1) |
| Trajectory risk link | `src/physics/trajectory.py` | Accepts an optional `upper_wind_max`, but it is not a model input; since 2026-12-01 it builds the model row with `model_inputs()` |
| Placeholder | `high_altitude_wind_assumed`, `wind_speed_ratio` | Removed 2026-11-18 (they were copies of the surface wind, and the ratio was always 1) |

Cautions:
- Two corrupted Vandenberg soundings (2024-10-30 and 2024-12-05) are still in the `upper_wind_*` values. See [`DATA.md`](DATA.md) §9.2; the fix is waiting on a PM decision.
- Only the peak wind is used so far. Fixed-height winds or a derived shear (speed difference between height bands, not computed anywhere yet) are still options for issue #36.

### 9.2 Other open items
- `payload_mass_kg` stays an input: the XGBoost model does worse without it, though it leaves Starship out of training ([`DATA.md`](DATA.md) §7.8).

---

## 10. Reproducing

```bash
python src/data/fetch_spacex.py
python src/data/fetch_weather.py
python src/data/fetch_planned_weather.py
python src/data/build_features.py
python src/models/train_model.py   # writes models/baseline_model.pkl
python src/models/evaluate.py      # writes reports/model_evaluation.json
```

All data outputs stay under the git-ignored `data/` folder (see [`DATA.md`](DATA.md)).

**`models/baseline_model.pkl` is committed** (exception approved by the data subteam lead, 2026-12-01). The Streamlit Cloud app can't fetch the data and train when it starts (LL2 allows 15 requests per hour), so it loads this file. After retraining, commit the new file in the same PR as the code change that caused it. The file holds only model weights and settings, no data rows; `random_forest_model.pkl` and `reports/` stay ignored.

`requirements.txt` pins `xgboost==3.4.1` and `pandas==3.1.1`, the versions that wrote the file, because a pickle only reliably loads with the same versions. To upgrade either one, bump the pin, retrain, and commit the new file together. xgboost 3.4.1 needs **Python 3.12 or newer**, so set the Streamlit Cloud app's Python version to 3.12+.
