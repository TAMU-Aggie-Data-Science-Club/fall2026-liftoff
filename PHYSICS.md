# Physics Overview

## 1. Coordinate Frame and State Vector

**Frame:** flat-Earth model that doesn't rotate. The plane of motion is the launch azimuth plane.
-  $x$: downrange distance from the pad, horizontal (m)
- $h$: geometric altitude above mean sea level, positive up (m). Initial value is $h_0 =$ site_altitude
- Origin: the launch pad. $x_0 = 0$ and $h_0 = h_{site}$

**State Vector:** 

$$
\mathbf{y} = \begin{bmatrix} x & h & v_x & v_y & m \end{bmatrix}^T

\quad [\text{m},\ \text{m},\ \text{m/s},\ \text{m/s},\ \text{kg}]
$$

---

## 2. Equations of Motion

Newton's second law of motion for a variable-mass point. Thrust is equal to exhaust momentum flux.

$$
\dot x = v_x \\
\dot h = v_y \\
\dot v_x = \frac{T(h)\cos\theta\ - \ D(h, V)\frac{v_x}{V}}{m} \\
\dot v_y = \frac{T(h)\sin\theta \ - \ D(h, V)\frac{v_y}{V}}{m} \ - \ g(h) \\
\dot m = -\dot m_p \quad (\text{while } m > m_{\text{dry}}),\qquad 0 \text{ after burnout}
$$

**Drag Note.** The drag vector is computed as $\mathbf{D} = -\tfrac12 \rho C_D A\, V\,\mathbf{v}$. This form avoids dividing by $V$, which is zero on the pad at $t = 0$.

**Pad Hold.** At $t=0$, if $T(h_0) \le m_0 g$, the vehicle cannot lift off. `simulate_trajectory` raises `ValueError` for $T/W \le 1$ rather than integrating a rocket that sinks into the ground.

---

## 3. Force Models

### 3.1 Gravity

| Model | Equation | Notes |
|---|---|---|
| `constant` (default) | $g = g_0 = 9.80665\ \text{m/s}^2$ | Matches flat-Earth frame |
| `inverse_square` (v2) | $g(h) = g_0 \left(\dfrac{R_E}{R_E + h}\right)^2$ | About 3% lower at 100 km. Only meaningful together with round Earth. |

### 3.2 Thrust (altitude-dependent)

Thrust is altitude dependent because it depends on ambient pressure (which changes with altitude). Exit pressure is fixed.

$$
T(h) = T_{\text{vac}} - p(h)\,A_e, \qquad A_e = \frac{T_{\text{vac}} - T_{\text{SL}}}{p_0}
$$
Equivalently, $T(h) = T_{\text{SL}} + (T_{\text{vac}} - T_{\text{SL}})\left(1 - \dfrac{p(h)}{p_0}\right)$.

| Symbol | Meaning | Units |
|---|---|---|
| $T_{\text{SL}},\ T_{\text{vac}}$ | Sea-level and vacuum thrust | N |
| $A_e$ | Effective nozzle exit area (derived, not input) | m² |
| $p(h)$ | Ambient static pressure (§4.5) | Pa |
| $p_0$ | 101 325 | Pa |
 
After burnout, $T = 0$.

### 3.3 Mass Flow
 
Mass flow is set by the engine and does not depend on altitude. Only thrust and Isp vary with altitude.
 
$$
\dot m_p = \frac{T_{\text{vac}}}{g_0\, I_{sp,\text{vac}}} \;\; [\text{kg/s}], \qquad
t_{\text{burn}} = \frac{m_{\text{prop}}}{\dot m_p} \;\; [\text{s}]
$$
 
**Consistency check (input validation).** $T_{\text{SL}}/(g_0 I_{sp,\text{SL}})$ must equal $\dot m_p$ within 2%. If it does not, the vehicle inputs contradict each other. Warn the user, and use the vacuum pair to compute $\dot m_p$.
 
**Invariant:** $m(t) \ge m_{\text{dry}}$ for all $t$. The burnout event (§7) stops the powered phase exactly at $m = m_{\text{dry}}$.

### 3.4 Aerodynamic Drag
 
$$
D = q\,C_D\,A_{\text{ref}}, \qquad q = \tfrac12 \rho(h)\, V^2, \qquad M = \frac{V}{a(h)}
$$
 
| Symbol | Meaning | Units |
|---|---|---|
| $q$ | Dynamic pressure | Pa |
| $\rho$ | Air density (§4.5) | kg/m³ |
| $C_D$ | Drag coefficient. Either a constant, or $C_D(M)$ by linear interpolation of a table, clamped at the table ends | – |
| $A_{\text{ref}}$ | Reference area $= \pi d^2/4$ | m² |
| $a$ | Speed of sound $= \sqrt{\gamma_{\text{air}} R\, T_{\text{atm}}(h)}$ | m/s |
| $M$ | Mach number | – |
 
Drag acts along $-\hat{\mathbf v}$. There is no lift, because angle of attack is assumed zero. By default there is no wind (air at rest in the flat-Earth frame). `simulate_trajectory` accepts an optional constant horizontal `wind_speed` along the downrange axis, in which case drag uses the velocity relative to the air, $(v_x - w,\ v_y)$.

### 3.5 Atmosphere — US Standard Atmosphere 1976 (default)
 
We use US76 rather than a pure exponential model. The exponential model gives $\rho$ but no temperature. Without temperature there is no speed of sound, so neither Mach nor $C_D(M)$ can be computed.
 
Layers are defined in **geopotential** altitude $z = \dfrac{r_0 h}{r_0 + h}$, with $r_0 = 6\,356\,766$ m:
 
| Base $z$ [km] | $T_b$ [K] | Lapse $L$ [K/m] | $p_b$ [Pa] |
|---|---|---|---|
| 0 | 288.15 | −0.0065 | 101 325 |
| 11 | 216.65 | 0.0 | 22 632.06 |
| 20 | 216.65 | +0.0010 | 5 474.889 |
| 32 | 228.65 | +0.0028 | 868.0187 |
| 47 | 270.65 | 0.0 | 110.9063 |
| 51 | 270.65 | −0.0028 | 66.93887 |
| 71 | 214.65 | −0.0020 | 3.956420 |
| 84.852 (top) | 186.946 | – | – |
 
Within each layer, $T = T_b + L(z - z_b)$, and pressure follows
 
$$
p = \begin{cases}
p_b \left(\dfrac{T}{T_b}\right)^{-g_0/(R L)} & L \ne 0 \\[2ex]
p_b \exp\!\left(-\dfrac{g_0 (z - z_b)}{R\,T_b}\right) & L = 0
\end{cases}
\qquad \rho = \frac{p}{R\,T}
$$
 
Constants: $R = 287.05287\ \text{J/(kg·K)}$ and $\gamma_{\text{air}} = 1.4$.
 
**Above 84.852 km**, temperature is held at 186.946 K and pressure decays isothermally ($L = 0$ formula). The resulting drag is negligible.
 
**Alternative (`atmosphere="exponential"`).** $\rho = \rho_0 e^{-h/H}$ with $\rho_0 = 1.225\ \text{kg/m}^3$ and $H \approx 8\,500$ m. This is kept for hand-calculation checks. In this mode temperature is fixed at 288.15 K for Mach, so $C_D(M)$ results are wrong at altitude. Use it only for teaching or tests.

---

## 4. Guidance (Thrust Direction θ)
 
| Mode | Phase | θ(t) |
|---|---|---|
| `ballistic` | Powered | $\theta = \theta_0$ (launch elevation, constant) |
| `gravity_turn` | Vertical rise, $0 \le t < t_k$ | $\theta = 90°$ |
| | Pitch kick, $t_k \le t < t_k + \Delta t_k$ | $\theta$ ramps linearly from $90°$ to $90° - \delta_k$ |
| | Gravity turn, $t \ge t_k + \Delta t_k$ | $\theta = \gamma = \operatorname{atan2}(v_y, v_x)$ |
| Any | Coast | $T = 0$, θ unused |
 
During the kick, the tilted thrust gives the vehicle a small horizontal velocity, so $\gamma$ drops slightly below 90°. Gravity then turns the velocity vector the rest of the way. The final trajectory is **very sensitive** to $\delta_k$ and $t_k$. These are the main tuning parameters when matching a real launch, and they should be reported as fitted values, not as physics.

---

## 5. Assumptions
 
| #   | Assumption                                        | Realistic for Liftoff?                                  | Effect on predicted vs. real path                                                                                                                                                                  |
| --- | ------------------------------------------------- | ------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A1  | Point mass, no attitude dynamics                  | **Yes** for trajectory shape                            | No angle of attack, lift, or steering losses. Real vehicles fly small α.                                                                                                                           |
| A2  | 2D planar motion                                  | **Yes**                                                 | Crossrange and dogleg maneuvers are ignored. Compare downrange only.                                                                                                                               |
| A3  | Flat Earth                                        | **OK to roughly 100–200 km downrange**                  | Earth's surface falls away by $d^2/2R_E$: about 0.8 km at 100 km downrange, 7 km at 300 km, 28 km at 600 km. Altitude is under-predicted late in the flight, and orbit is impossible to represent. |
| A4  | Constant $g$                                      | **Yes** for first-stage ascent                          | About 3% too strong at 100 km, so apogee is slightly low.                                                                                                                                          |
| A5  | Non-rotating Earth, inertial pad                  | **Oversimplified** for velocity comparisons             | Cape Canaveral at 28.5° N has a free eastward speed of about 408 m/s. Webcast speed readouts are Earth-relative, so compare like with like.                                                        |
| A6  | US76 standard atmosphere, no wind                 | **Reasonable**                                          | Real day-of-launch density is within a few percent. Winds are ignored. Open-Meteo weather feeds the ML model, not the physics.                                                                     |
| A7  | Full thrust for the whole burn, constant $\dot m$ | **Oversimplified**                                      | Falcon 9 and the Shuttle throttle down through max-Q. Our `max_q` will over-predict and burnout velocity may be high.                                                                              |
| A8  | Constant $C_D$ (v1 default)                       | **Oversimplified** in the transonic range               | $C_D$ peaks near Mach 1, where it can be about twice the subsonic value. Use the $C_D(M)$ table when available.                                                                                    |
| A9  | Single stage                                      | **OK** if we validate first-stage-only events (see §8)  | Full-mission values (orbit insertion) are out of scope until multi-stage plus round Earth exist.                                                                                                   |
| A10 | Exponential atmosphere                            | Hand-check mode only                                    | See §3.5.                                                                                                                                                                                          |

---

## 6. Numerical Integration (solve_ivp)

### 6.1 Inputs
```python
sol = solve_ivp(f, (t0, t_end), y0, events=[burnout, apogee, ground_impact],
                rtol=1e-8, max_step=1.0)
```
 
| Input | Meaning |
|---|---|
| `f(t, y) -> dy/dt` | The equations of motion from §3, with `y = [x, h, vx, vy, m]` |
| `(t0, t_end)` | Integration time window [s] |
| `y0` | Initial state, `[0, h_site, 0, 0, m_dry + m_prop]` |
| `events` | Functions `g(t, y)`. The solver stops or records the time where `g` crosses zero. |
 
### 6.2 Outputs
 
| Output | Meaning |
|---|---|
| `sol.t` | Time points, shape `(n,)` |
| `sol.y` | State at each time, shape `(5, n)` |
| `sol.t_events` | Time of each event |
| `sol.y_events` | State at each event |
 
`traj_df` is built from `sol.t` and `sol.y`. `events` is built from `sol.t_events` and `sol.y_events`.

### 6.3 Events
 
| Event           | `g(t, y)`                                 | Stops integration?                                       |
| --------------- | ----------------------------------------- | -------------------------------------------------------- |
| `burnout`       | $m - m_{\text{dry}}$                      | Yes. Restart the integration with $T = 0$ for the coast. |
| `apogee`        | $v_y$ (crossing downward)                 | No, only recorded                                        |
| `ground_impact` | $h - h_{\text{site}}$ (crossing downward) | Yes                                                      |
 
**Implementation note.** Run one `solve_ivp` call for the powered flight and a second for the coast. Thrust switches off at burnout, and the solver handles that jump in the equations more cleanly as two calls than as one.

### 6.4 As Implemented (`src/physics/trajectory.py`)

- **Separate `solve_ivp` calls** for the vertical rise, the pitch kick, the gravity turn, and the coast. Thrust direction jumps at the start and end of the kick, and no solver step is allowed to cross a jump. Stepping across them cost tens of metres of accuracy.
- **Burnout** is not searched for with an event. $\dot m_p$ is constant, so burnout is at exactly $t_{\text{burn}}$ and the powered phase simply ends there.
- **Tolerances:** `rtol=1e-6`, `atol=1e-3`, `max_step=5.0` s. This is within 2 m and 0.03 m/s of a run with `rtol=1e-12`, and takes about 50 ms per flight. The §6.1 values (`rtol=1e-8`, `max_step=1.0`) took about five times longer for no visible gain.
- **Ground impact** is also checked during the burn, so a rocket that pitches into the ground stops there instead of being integrated underground.
- **Safety checks:** non-finite or negative inputs, no propellant to burn, and $T/W \le 1$ raise `ValueError`. The integration stops with `RuntimeError` after 200 000 derivative evaluations so it can never run forever.
- **Benchmark:** `python -m src.physics.solver_benchmark` runs 50 extreme input combinations (payload from 0 to 150 t, wind up to ±600 m/s, zero fuel, extreme kicks) and fails if any run crashes or takes 1 s or longer. All 50 pass, and the slowest takes under 0.1 s.

---

## 7. Constants
 
| Name | Value | Units |
|---|---|---|
| $g_0$ | 9.80665 | m/s² |
| $R$ (air) | 287.05287 | J/(kg·K) |
| $\gamma_{\text{air}}$ | 1.4 | – |
| $p_0$, $T_0$, $\rho_0$ | 101 325, 288.15, 1.225 | Pa, K, kg/m³ |
| $r_0$ (US76 geopotential) | 6 356 766 | m |
| $R_E$ (mean, v2 gravity) | 6 371 000 | m |
| $\omega_E$ (v2 rotation) | 7.2921159e-5 | rad/s |

---

## 8. Benchmark Validation

`src/physics/validation.py` compares `simulate_trajectory()` with real Falcon 9 webcast telemetry stored in `data/reference/telemetry/` (see `data/reference/README.md`).

```sh
python -m src.physics.validation          # error table for the current defaults
python -m src.physics.validation --fit    # also re-fit the tuned parameters
```

### 8.1 Method

- **Flights:** SpaceX CRS-12 (2017), Iridium NEXT 1 (2017), Crew Dragon Demo-1 (2019).
- **Quantities:** altitude [km] and speed [m/s] against time. The telemetry has no downrange position, so downrange distance is not validated.
- **Window:** liftoff to main-engine cutoff (MECO), compared once per second. The model is single-stage on a flat Earth (A3, A9), and the telemetry after MECO follows the second stage, so there is nothing valid to compare past that point.
- **Error measures:** root-mean-square error (RMSE) and largest error over the window, plus the error at the end of the window.
- **TLEs:** the Space-Track TLEs describe the orbit reached after the second-stage burn. They are not used here because the model stops at first-stage burnout.

### 8.2 Parameter Adjustments

With the published vehicle values and no tuning (full throttle, all propellant burned, 2° pitch kick), the simulated rocket reaches cutoff 40–55 km too high and 600–900 m/s too fast. Three parameters were fitted to the telemetry by minimising the altitude, speed, and burn-time error over all three flights (`fit_parameters()`):

| Parameter | Before | Fitted | Why it is needed |
|---|---|---|---|
| `throttle` (average, whole burn) | 1.00 | 0.87 | Falcon 9 throttles down through max-Q and before MECO (A7). A constant average is the simplest stand-in. |
| `landing_reserve_mass` | 0 kg | 50 000 kg | The first stage keeps propellant for its boostback, entry, and landing burns, so it is not burned on the way up. |
| `KICK_ANGLE_DEG` | 2.0° | 0.56° | Sets how quickly the gravity turn pitches over (§4). At the lower thrust-to-weight ratio a 2° kick pitches over too far and the rocket falls back to the ground about 50 s after burnout. |

These are fitted values, not published ones. They are now the defaults in `trajectory.py`.

### 8.3 Results

Error of the simulation against telemetry from liftoff to 147 s:

| | CRS-12 | Demo-1 | Iridium NEXT 1 |
|---|---|---|---|
| **Before tuning** | | | |
| Altitude RMSE [km] | 20.2 | 15.2 | 17.3 |
| Speed RMSE [m/s] | 407 | 355 | 256 |
| Altitude error at cutoff [km] | +54.0 | +41.4 | +48.8 |
| Speed error at cutoff [m/s] | +905 | +880 | +602 |
| **After tuning (current defaults)** | | | |
| Altitude RMSE [km] | 3.0 | 2.5 | 1.0 |
| Largest altitude error [km] | 7.7 | 6.0 | 2.4 |
| Speed RMSE [m/s] | 55 | 25 | 104 |
| Largest speed error [m/s] | 102 | 66 | 251 |
| Altitude error at cutoff [km] | +7.7 (+13%) | −6.0 (−8%) | +2.4 (+4%) |
| Speed error at cutoff [m/s] | +64 (+4%) | +66 (+4%) | −221 (−11%) |
| Real MECO / simulated burnout [s] | 147 / 147.3 | 158 / 147.3 | 147 / 147.3 |
| Real max-Q / simulated max-Q [s] | 64 / 72 | 59 / 73 | 70 / 73 |

Positive errors mean the simulation is higher or faster than the real flight.

### 8.4 Findings

- **Accuracy after tuning:** altitude RMSE is 1–3 km and speed RMSE is 25–104 m/s over the first-stage burn. At cutoff the simulation is within 13% in altitude and 11% in speed for all three flights.
- **One vehicle for three rockets.** The flights used three Falcon 9 versions (Block 3, 4, and 5) with different thrust, propellant load, and landing profile, but the model uses a single set of values. This is the main remaining error: Demo-1 really burned 11 s longer, and Iridium NEXT 1 was 221 m/s faster at cutoff than the shared values predict.
- **Max-Q is 3–14 s late.** A constant throttle cannot reproduce the real throttle-down around max-Q, so the simulated speed is too low early and catches up later.
- **Telemetry limits.** Webcast speed is Earth-relative, which matches the non-rotating frame (A5). Speed and altitude are read off the on-screen display, so they carry some read-out error of their own.
- **After MECO** the simulated first stage coasts to an apogee of about 140–155 km and falls back with no landing burn. This part is not validated.

---

## 9. ML Risk and Weather Adjustments

`simulate_trajectory_with_risk()` in `src/physics/trajectory.py` connects the launch-delay model (`models/baseline_model.pkl`, see [`MODELING.md`](MODELING.md)) to the solver. "Success" here means the launch went up on time: $p_{\text{success}} = 1 - p_{\text{delay}}$. It returns the same DataFrame as `simulate_trajectory()`, with the adjustments it used in `df.attrs["risk"]`.

```python
from src.physics.trajectory import simulate_trajectory_with_risk

df = simulate_trajectory_with_risk(payload_mass=10_000, wind_speed=5.0, temperature_c=28.0)
df.attrs["risk"]   # {"risk_level": ..., "failure_probability": ..., "drag_scale": ..., "density_scale": ...}
```

### 9.1 Where the Prediction Comes From

- If the caller passes `success_probability` (the dashboard may already have it), that value is used.
- Otherwise `predict_success_probability()` loads the pickle, runs the `delay` model through `predict_delay_probability()` (the calibrated probability, [`MODELING.md`](MODELING.md) §5.1), and returns $1 - p_{\text{delay}}$. Since 2026-12-01 it builds the model row with `model_inputs()` ([`MODELING.md`](MODELING.md) §3), because the model's weather is now the planned launch day's: `wind_speed` (m/s, converted to km/h) is used as the day's max surface wind, `precipitation` as the day's total, `cloud_cover` as the day's mean. The day's max gust is not an argument here, so the model sees it as missing. Payload mass, rocket type and `weather_go_pct` (the "% GO" forecast the user entered, 0–100; `None` means no forecast yet) are passed as before. `temperature_c` and `upper_wind_max` are still accepted, and `temperature_c` still sets the density multiplier, but neither is a model input.
- The pickle must exist (it is not committed; `python src/models/train_model.py` creates it). If it is missing, `FileNotFoundError` is raised.

### 9.2 What Gets Adjusted

| Input | Solver parameter | Rule |
|---|---|---|
| Failure probability $1 - p_{\text{success}}$ (= chance of a delay) | `drag_scale`, a multiplier on $C_D$ | below 0.05 → low risk, × 1.00. 0.05 to 0.20 → medium, × 1.10. 0.20 and above → high, × 1.25 |
| Surface temperature $T_s$ | `density_scale`, a multiplier on $\rho$ at every altitude | $T_0 / T_s$ with $T_0 = 288.15$ K, clamped to 0.85–1.15. Cold air is denser. |
| Surface wind | `wind_speed` | Passed straight through (§3.4) |

Both multipliers are also plain arguments of `simulate_trajectory()`, so they can be set without the model.

### 9.3 Limits

- **The drag multipliers are scenario margins, not physics.** A higher predicted failure risk does not physically increase drag. The thresholds and multipliers in `RISK_LEVELS` are placeholders for the team to tune.
- **The calibrated probability barely moves without a GO %.** With no weather forecast entered it stays near the recent delay rate (about 0.05 to 0.08), so most runs land in the medium band. Re-check the 0.05 and 0.20 thresholds against the calibrated output ([`MODELING.md`](MODELING.md) §5.1).
- **The effect on the path is small**, because drag is a small force next to thrust and gravity. For a 10 t payload, high risk (× 1.25 drag) lowers the cutoff altitude by about 0.35 km and the apogee by about 1.4 km. Going from 35 °C to −5 °C raises max-Q by about 15% and changes the cutoff altitude by about 0.2 km.
- **The density multiplier is applied at every altitude**, although real surface temperature mostly affects the lowest few kilometres. Ambient pressure, and so thrust, is left unchanged.
