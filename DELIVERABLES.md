# Liftoff - Deliverables & Timeline

> **How to read this file.** This is the PMs' best current estimate of what Liftoff needs to ship and roughly when. It is a **living plan, not a contract**. The authoritative picture lives in **GitHub Issues and the Project board**.

## Project goal

Liftoff builds a mission-control-style dashboard that predicts whether a rocket launch goes up on time or is delayed, from historical launch data, weather, rocket type, and site information. It also visualizes rocket trajectories using physics-based equations, comparing expected flight paths against real launch behavior.

A prediction model for launch outcome (on time / delayed) given pre-launch features.

A trajectory visualizer grounded in real physics (ballistic → simple gravity turn), so predictions and paths sit side-by-side in one dashboard.

## Subteams and responsibilities

We will have three subteams of 2-3 members. Members can express preferences, suggest approaches, and discuss changing roles with the PMs.

| Subteam | Semester responsibilities |
| --- | --- |
| Data Engineering & ML | Ingestion pipelines for Launch Library 2 and NASA APIs, feature engineering, XGBoost training for on time vs delayed classification, cross-validation, and error analysis. |
| Physics & Trajectory Modeling | Differential equations setup using scipy.integrate.solve_ivp, 2D ballistic and gravity-turn flight simulation, trajectory coordinate exports, and numerical sanity checks against telemetry |
| Dashboard & Integration | Streamlit application layout, Plotly visual components, mission-control styling, user parameter controls, and end-to-end integration of ML model predictions with physics plots. |

Each subteam will divide work into individual or paired tasks and choose a working coordinator to communicate progress and blockers.

Coordinators also contribute to the work. They are not expected to complete the entire team's assignment.

### PM responsibilities

Amulya and a second PM will:
- Assign and clarify deliverables.
- Coordinate dependencies between subteams.
- Help members resolve blockers.
- Review integration pull requests before merging into main.
- Track attendance and individual contributions.
- Maintain the project plan and submit weekly PM reports.

## Meetings and communication

Regular project syncs are TBD after the first team meeting (Tuesday, October 13th at 5:15)

They will take place virtually in the Project Sync voice channel on the Liftoff Discord

## Initial datasets

We will begin with:

Launch Library 2 API - provides structured data on launches from all providers (modern and historical), allowing us to train a model to predict launch delays

NASA Space Shuttle Mission Data (NASA Open Data) - expands the dataset to predict launches outside of SpaceX flights, allows the user to benchmark modern flights against historical data

Open-Meteo Historical Weather API - forms the key feature pipeline for the XGBoost ML models, allowing the risk readout to update dynamically when a user adjusts weather variables

LLNL / CelesTrak Satellite Catalog (Space-Track TLEs) - provides actual positional coordinates recorded from real flights, acts as the baseline benchmark for the trajectory visualizer

## Week 1 — Quick assignment

**Due Sunday, October 11, 2026, at noon Central.**

Read through the responsibilities of each subteam and DM a.bisaria on Discord with your resume and a brief paragraph explaining why you would be fit for the role and why you are interested in it. This will allow us to finalize subteams and begin working on the project on Tuesday when we have the first meeting.

## Milestones (suggested)

| # | Deliverable | Description | Owner (role) | Target |
|---|-------------|-------------|--------------|--------|
| 1 | Project scoping | Pick programs to cover (SpaceX + one historical). Define "success" canonically. Define what a "delay" means. Redefined 2026-11-17: "success" now means launched on time; a launch is delayed if it lifts off more than 3 days after its target for SpaceX, or more than 7 days for NASA and other providers (see MODELING.md §2). Added 2026-12-01 (data subteam): a second definition, "slipped" = launched more than 12 h after the planned target, because weather scrubs are usually 1-2 day slips that the 3-day rule counts as on time. | PM | Week 1 |
| 2 | Data ingestion | Reproducible fetchers for Launch Library 2 API + NASA Open Data + weather. LL2 replaced the SpaceX community API, which was archived and unreachable. Documented in [`DATA.md`](DATA.md). | Members | Weeks 1–2 |
| 3 | EDA | Distribution of outcomes, delays, launch cadence over time, payload mass distributions. | Members | Week 2 |
| 4 | Feature engineering | Rocket family, payload mass, site, weather at launch time, days since previous launch of the same core. Changed 2026-12-01: the models use the weather on the planned launch day instead of at liftoff, because liftoff weather is only known after the fact and hid the storms that cause slips (MODELING.md §3). | Members | Weeks 3–4 |
| 5 | Outcome + delay models | One XGBoost classifier for on time vs delayed. Time-based CV. Changed 2026-11-17: the failure class and the delay-hours regressor were dropped, because failures were too rare (15 of 743) and the team chose to predict schedule slips. Changed 2026-12-01: a second XGBoost classifier, `slip` (more than 12 h late), alongside `delay`, so the dashboard can show weather risk; both share one input list (MODELING.md §1). | Members | Weeks 4–5 |
| 6 | Trajectory physics module | 2D ballistic → simple gravity turn, ODE-integrated. Compare against reported apogee/downrange for at least three real launches. | Members | Weeks 5–6 |
| 7 | Streamlit dashboard | Launch explorer, per-launch prediction breakdown, trajectory plot with predicted vs. actual overlays. Update 2026-12-01: the mission-presets dashboard's risk card now shows the real ML slip risk (12+ h late), and the status banner the 3+ day delay risk, from the sidebar inputs. The Weather Condition dropdown fills in the planned-day weather fields, so a storm raises the risk (wired up while the dashboard team was unavailable; see ARCHITECTURE.md §4). GO/NO-GO, Max Q and the trajectory are still placeholders. | Members + PM | Weeks 6–7 |
| 8 | Handoff & retro | Reproducibility check, short writeup, lessons learned. | PM | Week 8 |

## Timeline (rough)

```
Week:   1     2     3     4     5     6     7     8
        |-----|-----|-----|-----|-----|-----|-----|
Scope   ██
Ingest        ████
EDA                 ██
Features                  ████
Models                          ████
Physics                              ████
Dashboard                                  ████
Retro                                              ██
```

## Working agreements

- **Each deliverable maps to one or more GitHub Issues.** The board is the source of truth; this file is the summary.
- **Dates are estimates.** When reality diverges, update the issue and this file if the shift is material.
- **"Done" is defined per issue** via acceptance criteria — not by a date passing.
- **Reprioritize openly.** If a deliverable changes, a PM notes why in the issue so the decision is auditable.
