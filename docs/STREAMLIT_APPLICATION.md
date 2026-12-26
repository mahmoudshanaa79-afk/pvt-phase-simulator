# Streamlit application

## Purpose and launch

The optional Streamlit frontend is an interactive presentation layer over the
completed v1.0 Hydrocarbon Phase-Behavior & PVT Simulator. It supports
educational exploration and review of production scientific result objects. It
is not a commercial PVT package or a substitute for engineering review.

Launch it from the repository root:

```powershell
uv run streamlit run streamlit_app.py
```

This reproducibly installs the project and requires no manual `PYTHONPATH`.
`uv run streamlit run app/streamlit_app.py` remains a tested compatibility
entrypoint.

Prerequisites are Python 3.12 or newer and [uv](https://docs.astral.sh/uv/).
`uv sync --locked` installs the exact dependency graph recorded in `uv.lock`. No
service, account, or credential is required.

For a bounded final-QA startup and HTTP health check using localhost only, run:

```powershell
uv run python tools/streamlit_smoke.py
```

`.venv/Scripts/python.exe tools/streamlit_smoke.py` is the equivalent direct
Windows invocation. The helper selects an available loopback port, waits at most
20 seconds by default, checks Streamlit's health endpoint, and always terminates
its child server process. Pass `--timeout` to allow more time on a cold machine;
continuous integration uses `--timeout 60`.

## Architecture

The application layer is installed separately from the frozen scientific
package:

- `streamlit_app.py` is the thin, stable root entrypoint.
- `src/pvt_phase_simulator_ui/app.py` owns navigation and submitted inputs.
- `src/pvt_phase_simulator_ui/case_files.py` owns the versioned, deterministic
  JSON case-file boundary and restores validated inputs only.
- `src/pvt_phase_simulator_ui/pages/` contains the eight page scripts.
- `src/pvt_phase_simulator_ui/reservoir_oil_view.py` is the Reservoir Oil page. It
  has its own inputs, calls only `src/pvt_phase_simulator_oil/` (a package
  separate from the engine) and feeds no other page, report or export.
- `src/pvt_phase_simulator_ui/reference_model.py` calculates bubble and dew
  pressures with GERG-2008-type equations from CoolProp, and `reference_view.py`
  shows them beside the engine's on the Second Model page. They feed no other
  page, report or export. CoolProp has ready-made packages for Python 3.12 only;
  without it the page says so and everything else works.
- `src/pvt_phase_simulator_ui/adapters.py` validates inputs, converts boundary
  units to K and Pa, and selects public result fields without changing them.
- `src/pvt_phase_simulator_ui/units.py` is the single application-boundary
  implementation for pressure and temperature unit conversion.
- `src/pvt_phase_simulator_ui/state.py` associates each result with a scientific
  input signature.
- `src/pvt_phase_simulator_ui/reports.py` renders printable HTML solely from the
  existing result-export documents and repository-backed model scope. It has no
  scientific API entry point.
- `src/pvt_phase_simulator_ui/sweeps.py` chooses swept abscissae and calls the
  existing verified flash API once per point. It implements no thermodynamics.
- `.streamlit/config.toml` supplies the light engineering theme. Narrow custom
  styling is limited to the phase-split visualization.
- `src/pvt_phase_simulator/plotting.py` remains the source of scientific Plotly
  figures.

No EOS, fugacity, stability, flash, saturation, continuation, or criticality
equation is implemented in the UI package.

## Inputs and views

The default Overview includes an always-visible **Model and limitations** panel.
It names the Peng–Robinson EOS and its default-zero binary-interaction policy,
lists the property-verified components, distinguishes supported calculations
from unsupported commercial-PVT workflows, and states the critical-point and
unavailable-value safeguards. It explicitly says that the application is not a
commercial PVT package or a substitute for engineering review.

The panel does not maintain a second copy of repository facts. Component names,
property verification states, and property citations come from the packaged
component database; the validation state count, systems, and observed domain
come from the protected Module 17 artifact; and the experimental citation comes
from the checked source manifest. The recorded citations and exact artifact path
are available in the panel's **Recorded provenance** expander. Opening the panel
does not run a scientific calculation.

The persistent Fluid inputs form supports Methane, Ethane and Propane, and
optionally Isobutane and n-Butane under **More components: butanes**. A case
without a butane is calculated, saved and exported as a three-component case. A
case with one shows a note on its lower accuracy, and is saved with case schema
`1.2.0`. Every butane kij pair is 0, and volume translation is unavailable
because no butane shift has been fitted. CO2, N2 and H2S are optional under
**More components: CO2, N2, H2S** in the same way: a case with one shows a note
on accuracy and is saved with case schema `1.3.0` (all eight components). Pairs
with a gas use a kij fitted to measurements where that was better on data left
out of the fit, and the predicted PPR78 kij(T) otherwise, evaluated at every
temperature a solver visits; hydrocarbon pairs keep kij = 0 or the user's value. A CO2
mixture is refused below 216.6 K, and the envelope, its extension, the critical
search and the criticality scan never start below that limit. In a case with a
gas only the components with an amount are sent to the engine: an absent one
changes no result and makes every solve slower. Composition is entered in mol %. Temperature can be
entered and displayed in K, °C, or °F; pressure can be entered and displayed in
Pa, MPa, bar, or psi. Changing a unit converts the editable value and preserves
the physical state; it does not run a calculation or make a current scientific
result stale. On submission, the panel shows the composition total and rejects
nonfinite, negative, above-100, zero-total, and materially non-100% composition.
It rejects pressure at or below zero and temperature at or below absolute zero
in every supported unit, and rejects finite field values whose conversion would
fall outside the supported floating-point range. It does not silently normalize
invalid composition.

The form also enforces the application's supported input range, **50–1000 K**
and **1 Pa–1 GPa**, and states it in the selected unit when a value falls
outside. This is an input limit, not a validated applicability range (that is
the Module 17 record on the Validation page): outside it the engine raises
instead of returning a status (below about 1 K and above about 1e12 Pa), and
the phase-envelope action, which cold-starts 30 K below the operating
temperature, needs more than 30 K. Sweeps and loaded case files are checked
against the same range. If an engine call still raises, the page shows the
engine's own reason after the safe message.

The native example selector can fill the form with the default
two-phase-oriented case, the known 50/50 methane/propane single-phase case at
300 K and 20 MPa, or the audited 50/50 methane/propane critical-solver seed near
321.5829183194 K and 8.53444323606381 MPa. Examples are stored as documented SI
states and shown in the currently selected field units. Selection changes input
values only; it never submits the form or starts a scientific calculation. Every
populated value remains editable and passes through the same validation and
conversion boundary when the user explicitly submits it.

The sidebar **Save or load case** panel persists a complete reproducible input
case as `openphase-case.json`. A case records the explicit `openphase.case`
schema identifier and schema version `1.0.0`; the named component mol
percentages; canonical temperature in K and pressure in Pa; selected
temperature and pressure presentation units; the active engineering sweep; and
the canonical bounds and point counts for both pressure and temperature sweeps.
JSON output is UTF-8 with sorted object keys and compact separators, so an
unchanged case serializes to the same bytes.

Loading uses only the standard JSON parser. The complete document is checked
before session input state changes: object shape, required and unknown fields,
duplicate keys, schema identifier, exact supported version, component names,
units, scientific inputs, composition total, and both sweep definitions. A
malformed document, invalid schema, unsupported or future version, or invalid
composition produces a specific application error. Invalid composition is
never normalized or repaired. A successful load restores inputs without
running flash, envelope, critical-point, criticality, or sweep calculations;
the user must still explicitly submit or run the desired calculation.

Valid composition is divided by 100 exactly for mole fractions. The selected
temperature and pressure units are converted once to K and Pa at submission.
Only the canonical K/Pa state is passed to the scientific APIs and stored in a
result signature. Public K/Pa result values are converted once at presentation
to the selected units. Unit-only changes therefore redraw existing results
without recomputing or changing their scientific identity. The pressure factors
are 1 Pa/Pa, 1,000,000 Pa/MPa, 100,000 Pa/bar, and 6,894.757293168 Pa/psi;
temperature uses the standard 273.15 and 459.67 offsets.

- **Overview:** entered state, phase and convergence statuses, available phase
  fractions and Z factors, source-provided compositions, envelope location, and
  a downloadable printable engineering case report.
- **Phase Envelope:** independent bubble and dew traces using Module 21,
  status-aware unavailable points, terminations, critical overlay, and phase
  compositions when available. The same action also solves the bubble and dew
  pressure at the operating temperature (production defaults) and shows each
  result with its status, reason and diagnostic codes.
- **Critical Point:** Module 20 certification evidence and optional Module 19
  maps, including Tc, Pc, lambda_min, C, direction, convergence, and conditioning.
  The unchanged solver is started from the near-critical end of a traced dew or
  bubble branch (`critical_start.py`; at most six traces, none started below the
  216.6 K limit of a CO2 mixture), then from the submitted
  state. Every attempt is listed. The settings are those measured in
  `docs/investigations/coolprop_verification.md`.
- **Engineering Sweeps:** bounded pressure or temperature sweeps at the other
  submitted variable, with vapor-fraction and Z-factor curves, a phase-state
  table, a progress indicator, and CSV/JSON export in the selected units. Each point is one call into
  the existing verified flash and stability API; nothing is re-derived. A point
  that fails is reported as **FAILED** and breaks the plotted line rather than
  being interpolated across: the abscissa is kept and its value left empty, so
  the curve shows a real gap. A quantity a point never supplied, such as a vapor
  fraction at a single-phase state, breaks the line the same way. Failed
  abscissae are additionally marked on both charts. Displayed values are rounded
  for reading; exports carry full precision. Each exported state includes both
  selected-unit values with explicit unit fields and canonical `temperature_k`
  and `pressure_pa` values. The default is 21 points, bounded to 60.
- **Validation:** Module 17 artifacts rendered through Module 21 parity, error,
  composition, status, and retrospective figures.
- **Diagnostics:** public status, termination, iteration, residual, stability,
  continuation, Jacobian, and root evidence.

## API separation, state, and failure handling

The UI calls existing flash, envelope, critical-point, and criticality APIs
unchanged. Invalid input is rejected before a production call. Every expensive
calculation requires an explicit button action. Validation and advanced solver
figures are guarded too; navigation and cosmetic reruns do not start them.

Results persist in Streamlit session state. Each stores the exact composition,
temperature, and internal-pressure signature used to produce it. Changed or
invalid current input marks the prior result stale until explicitly recalculated.
Stale results remain visible with a warning, but downloads are unavailable until
the changed inputs have a current calculated result. Starting an explicit retry
removes the prior result for that calculation. If an unexpected exception stops
the retry before a new result exists, the application keeps a plain-language
failure notice instead of redisplaying the old result or exposing a raw traceback;
technical details remain in server logs. Structured scientific failure results
remain visible with their public status and termination evidence.

Case files are distinct from result exports: they contain reproducible inputs
only and do not serialize cached scientific result objects.

Current-case and sweep JSON exports use schema version 1.1.0. Their metadata
states the engine units (K and Pa) and selected presentation units. CSV headers
use explicit temperature and pressure unit columns and retain canonical
`temperature_k` and `pressure_pa` columns for unambiguous downstream use.

The Overview also offers `openphase-engineering-report.html`, a self-contained
printable report with no added reporting framework or runtime dependency. It is
assembled only from the current non-stale export documents already held in the
session; creating or downloading it never starts or repeats a calculation. The
report identifies the submitted case and generation time, states the application
and report-format versions, and includes the calculation inputs, model and kij
assumption, verified scope, flash and stability outcome, phase fractions,
source-provided compositions, Z factors, available bubble/dew points, a certified
critical point when present, an engineering-sweep summary, statuses, limitations,
and repository-backed validation provenance.

Every missing report quantity is labelled **UNAVAILABLE** or **NOT APPLICABLE**.
Failed flash quantities and uncertified critical values are labelled **FAILED**
and are not displayed as usable results. Envelope tables render values only for
points whose stored status is `converged`; structured branch terminations remain
visible. A sweep report gives the recorded requested, calculated, and failed
counts without filling failed point values. CSV and JSON exports are independent
and retain their existing schemas and serialization.

Structured statuses such as `LINE_SEARCH_FAILED`, `JACOBIAN_FAILED`,
`NOT_FOUND`, and `BRANCH_LOST` remain failures or information.

The saturation codes added by proposals P2, P7, P8 and P15 get one plain-language
sentence each (`src/pvt_phase_simulator_ui/solver_codes.py`), always next to the
engine's own code: `BOUNDARY_SATURATION_ROOT` (a converged, bracketed root found
next to a failed grid point), `HIDDEN_SATURATION_ROOT` with
`MULTIPLE_SATURATION_ROOTS` (two possible answers, so no pressure),
`SATURATION_ROOT_UNBRACKETED` (a root that could not be bracketed, so no
number), `SATURATION_BUBBLE_CURVE_FOLLOWED` (a bubble point found by following
its curve) and `SATURATION_BEYOND_CRITICAL_POINT` (that curve ends at a critical
point first, so no number). They appear on the Phase Envelope and Diagnostics pages, in the
Validation page's table of record states that carry them, in the JSON/CSV
export (`diagnostic_codes`, `diagnostic_explanations`; export schema 1.2.0) and
in the HTML report. Overview, Critical Point and Engineering Sweeps show no
saturation result, so they have nothing to explain. Only
`CriticalPointStatus.CONVERGED` is a certified critical point. `lambda_min=0`
alone is a spinodal condition, and turning points are continuation geometry.
Neither is labelled a critical point.

Single-phase results do not fabricate liquid or vapor fractions, compositions,
or phase-specific Z factors. A public single-phase root is labelled only as a
single-phase root.

Module 17 data is consumed from its protected artifact through the Module 21
adapter. Validation remains `kij=0` with no fitted binary interaction
parameters.

**Optional kij (Option 2 of proposal P6, approved by the owner on 2 November
2026).** The sidebar form has a collapsed *Advanced: binary interaction (kij)*
expander with one field per pair (C1–C2, C1–C3, C2–C3): default 0.000, range
−0.10 to +0.20, step 0.001. A pair whose component is absent from the mixture
is disabled and never reaches the engine. The help text quotes the fitted
values of `docs/investigations/kij_study.md` and says they are fits to one
source. The submitted kij is passed as `binary_interactions` to every engine
call the app makes: flash, the operating-temperature saturation solves, the
phase envelope and its extended overlay, the critical point, the criticality
map and the sweeps. With every kij = 0 no `binary_interactions` is passed, so
results, exports and reports are byte-identical to the app without the input.
When a kij is non-zero the header shows a *user-supplied kij* badge and names
the values, each result page says the result used them, exports carry
`binary_interaction_assumption` and `binary_interaction_parameters`, and the
HTML report states them. Case files round-trip kij (schema 1.1.0, written only
when a kij is non-zero); a file without kij loads as kij = 0. The Validation
page always shows the kij = 0 record and notes when the submitted kij differs.
Learn mode and the teaching labs stay at kij = 0. Signed pressure error remains `100*(P_pred-P_exp)/P_exp`.
Retrospective nearest-root diagnostics are separate and explicitly labelled
**not production prediction**.

## Limitations and relationship to v1.0

The frontend inherits all v1.0 applicability limits. Supported property scope
is Methane, Ethane, Propane, Isobutane, n-Butane, Carbon dioxide, Nitrogen and
Hydrogen sulfide, with the default-zero interaction assumption for hydrocarbon
pairs and a fitted or predicted (PPR78) kij for gas pairs. The bounded UI envelope trace cold-starts 30 K below the entered
temperature and continues both branches through the operating temperature; it
may legitimately return unavailable branches or structured termination.

This extension adds no reservoir depletion, CCE/CVD, separator trains,
pseudocomponents or C7+, EOS tuning, kij fitting, new components, experimental
datasets, arbitrary reservoir-fluid validation, or commercial-PVT readiness.
Scientific source, validation evidence, golden masters, tolerances, and public
APIs remain unchanged. Since v1.9.0 the Reservoir Oil page describes black oils
with C7+ and calculates their laboratory tests (`docs/RESERVOIR_OIL.md`).

## Continuous verification

`.github/workflows/quality.yml` reproduces the authoritative gates on a clean
Ubuntu runner with Python 3.12 installed from the locked dependency graph:
`uv lock --check`, Ruff, Ruff formatting, mypy over `src` and `app`,
`compileall`, the application import smoke, a Playwright Chromium smoke, the
full test suite (in parallel over the runner's cores with pytest-xdist), and
the localhost Streamlit health smoke. The real-browser
gate exercises every primary page with the shipped examples, including case
save/load, the default flash, phase envelope, critical solver and map,
engineering sweep, validation figures, and diagnostics. It fails on raw
Streamlit exception blocks, browser page errors, failed requests, or blocking
console errors, and uploads its screenshots and server log as CI evidence.
The workflow holds read-only repository permissions and uses no secret.

Unexpected application exceptions are logged server-side and replaced in the
UI with plain-language action or page errors. Structured scientific outcomes
such as `NOT_FOUND`, `INCONCLUSIVE`, and non-convergence remain visible as
scientific results and are not converted into generic application errors.

For a local real-browser run after installing the locked development group and
Playwright Chromium:

```text
uv run playwright install chromium
uv run pytest -q tests/test_app_browser.py
```

## Public deployment

The application is published as the **public deployment** (v1.9 once Streamlit
Community Cloud has picked up `master`). It is the released application rather
than a candidate, and it inherits every
applicability limit recorded above.

| | |
| --- | --- |
| Public application | <https://pvt-phase-simulator-wpykmumyxwefbv3prht7gv.streamlit.app/> |
| Deployment | Streamlit Community Cloud |
| Repository | `mahmoudshanaa79-afk/pvt-phase-simulator` |
| Branch | `master` |
| Entrypoint | `streamlit_app.py` |
| Python | 3.12 |
| Secrets | none |

The v1.1 release candidate was previously served from `app-v1.1-autonomous` at
`pvt-phase-simulator.streamlit.app`. Republishing from `master` for v1.2
recreated the app, which released that original subdomain, so the public URL
changed to the one above.

Dependencies are installed by Streamlit Community Cloud from `uv.lock` using
`uv sync`, so the hosted environment resolves from the same locked graph the
gates use. The deployment stores and requires no credential, and no release
automation publishes it: it was created as a deliberate, separately authorized
step and is not wired to the default branch.

Deployment remains outside `.github/workflows/quality.yml`, which verifies only
and holds read-only repository permissions.

### Rebooting the public app and what to check afterwards

The app follows `master`, but a running app keeps the code it started with.
It picks up `master` when it wakes from sleep; otherwise the owner reboots it:

1. Sign in at <https://share.streamlit.io> with the account that owns the app.
2. In the app list, open the **⋮** menu next to the app and choose **Reboot**,
   or open the app and use **Manage app → ⋮ → Reboot app**.
3. Wait for the logs in **Manage app** to show the dependency install
   (`uv sync`) and "You can now view your Streamlit app". The first load after
   a reboot also installs the dependencies, so it can take a few minutes.

Then check, in this order (about five minutes):

- The page loads with no error box, and Overview shows the **Start here** box.
- **Model and limitations** names the eight components, kij = 0, the fitted and
  PPR78 kij of gas pairs, the input range and the validation source (May et al. (2015), via NIST ThermoML).
- Choose the example **Default two-phase-oriented case** and press **RUN
  FLASH**: Overview shows "Two phase" and "Solver status: Converged".
- **Phase Envelope → RUN PHASE ENVELOPE** finishes (the first run takes about
  one to three minutes, longer with CO2, N2 or H2S; the curve appears first) and lists the bubble and dew pressure at the operating temperature.
  Pressing it again answers at once.
- **Reservoir Oil → RUN LAB TESTS** shows a bubble point of 18.17 MPa, four charts
  with measured circles and a separator table.
- **Second Model → COMPARE BOTH MODELS** shows two bubble and two dew pressures.
- **Validation → GENERATE VALIDATION FIGURES** shows the figures.
- On a phone, the sidebar starts closed and the page does not scroll sideways.
- **Manage app → logs** show no traceback.

Before a reboot, the same checks can be run locally against the deployed
dependencies only (no dev packages):

```bash
UV_PROJECT_ENVIRONMENT=/tmp/openphase-deploy uv sync --no-dev --locked
/tmp/openphase-deploy/bin/python tools/streamlit_smoke.py --timeout 90
/tmp/openphase-deploy/bin/python tools/deploy_check.py
```

`tests/test_app_deployment.py` checks in CI that every import is a runtime
dependency, that the lock file pins the project and its dependencies, that
`.python-version` and CI use Python 3.12, that every `.streamlit/config.toml`
option is a real Streamlit option, and that the app's known-limits text is
complete.

One hosting observation is recorded for completeness. During initial deployment
testing, one hosted session became unresponsive after several computationally
heavy calculations were run sequentially. Two subsequent fresh-session
reliability runs completed successfully without reproducing the failure, and no
host log recorded any memory, resource, or process-termination message. No
application or scientific defect has been identified. The event is therefore
recorded as a non-reproducible hosting observation and will be revisited only
if it recurs with diagnostic log evidence.

## Extended phase-envelope branches

The standard envelope steps in temperature, so it stops where a branch turns in
pressure (the bubble side of the cricondenbar) or in temperature (the dew side of
the cricondentherm). The Phase Envelope page also calls the engine's existing
opt-in pseudo-arclength continuation and overlays the result as dotted curves,
with the engine's turning-point flags marked. It is much faster than the standard
trace, so it runs first: its curve is shown as a "first view" while the standard
trace is still running, and the full results then replace it.

This is application-layer selection among existing engine methods; no numerical
method was added and no engine result is altered. The overlay is bounded (one
bubble attempt, at most four dew attempts, 60 accepted points each) and display
only: exports, the engineering report and the operating-point classification still
use the standard envelope. If the extension itself fails unexpectedly, the standard
envelope is kept and a plain-language error says the extended branches were not
drawn.

The dew starts are at the operating temperature and 10 K to either side. With CO2
the first dew start is instead just above the 216.6 K limit, because a warmer
start often lies between the critical temperature and the cricondentherm, where
there are two dew pressures. Without CO2 a cold start, 30 K below the operating
temperature, is used only when no other start gave a point.

If the standard trace accepts no point on either branch, the page shows no chart,
says so, and lists the solver's reason for each branch.

A branch is described as reaching the critical region only when the engine stopped
it with its own near-critical guard. That is not a certified critical point, and a
branch stopped for any other reason (for example `phase_role_lost`) is reported with
the engine's reason and the envelope is not shown as closed. For the default 50/50
methane/propane case both branches end within about 2 K and 0.1 MPa of the certified
critical point (321.58 K, 8.534 MPa). A 16-case survey (the three shipped
examples plus binaries and ternaries, listed in `tools/run_envelope_survey.py`)
now closes both branches in 14 cases and stops early in 2, both binaries with a
trivial-state bubble stop. Before root-count-tolerant continuity (proposal P1)
the same list closed 10 and stopped early in 6. Both counts are on the current
saturation solver: before proposal P7 (1 November 2026) the warm-start
methane/propane case at 330 K also stopped, with a bubble initialization
failure, and the counts were 13 and 9. The older wording (10 closed, 6 early) came from a case list
that was not kept, so it is not directly comparable. "Closed" means the engine's
near-critical guard stopped both branches, not a certified critical point; the
per-case results are in `docs/investigations/envelope_survey.md`.

## First use and small screens

Before any result, Overview opens with a short **Start here** box (choose an
example or enter a case, press RUN FLASH, then use the other pages). After a
flash the result comes first and the model-and-limitations panel follows it.
Each empty state names the button to press. The sidebar starts expanded on a
desktop and collapsed on a phone, where it would cover the page. The usability
review behind these choices is `docs/investigations/usability_review.md`.

## Learn mode

A **Learn mode** switch at the top of the sidebar adds a short teaching panel to
each page:

- a plain-language explanation of what the page calculates (flash and
  stability, reading a P-T envelope, the two critical-point conditions, sweeps,
  verification versus validation, diagnostics);
- "Try this" exercises on the shipped default case;
- links to the seven teaching labs in `docs/teaching/`.

Learn mode is off by default. It never runs a calculation, changes an input or
alters a result. Every number an exercise quotes was produced with the unchanged
engine for the stated case:

- the vapour fraction at 300 K and 5 MPa;
- the dew points at 300 K and 325 K;
- the retrograde behaviour at 325 K, including where the flash becomes
  inconclusive;
- the cricondenbar, cricondentherm and certified critical point;
- the default flash's iteration count and residual.

`tests/test_app_learn.py` recomputes each one, so the text cannot drift from the
model without a failing test. The real-browser smoke test turns Learn mode on
and off.

## Validation page: accuracy per system

After **GENERATE VALIDATION FIGURES**, a table gives the states, converged
states, average error (AARD), bias and worst error for each binary, so the
larger butane errors are visible and not averaged into the others. Errors cover
converged states only. A system with none shows an empty error, never zero.

## Validation page: further evidence

Below the Module 17 figures, the Validation page shows three evidence tabs. Each
is read from committed results under `docs/investigations`, so opening the page
runs no calculation:

- **Dew conditioning (P3):** per binary, how many dew states agree in
  composition within one and two stated uncertainties at the measured
  pressure, how many are ill-posed (more than 1 MPa of dew pressure from the
  composition uncertainty alone), and the per-state table.
- **Newton refinement (P4):** converged counts and accuracy results with and
  without the engine's Newton refinement. A converged dew pressure at a
  multi-root state is not counted as an accuracy result.
- **Pure components (V2-01-E):** Peng–Robinson against reference equations of
  state for vapour pressure and saturated densities, with a warning that liquid
  densities are not quantitative without volume translation.
