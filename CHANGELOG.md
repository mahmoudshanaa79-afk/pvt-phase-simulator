# Changelog

Newest first. Each version links to its full notes: the GitHub release for
v1.0–v1.5, and `docs/release_notes/` from v1.6 on. Every version uses the
Peng–Robinson equation with classical mixing. kij = 0 is the default between
hydrocarbons; from 1.9.0, pairs with CO2, N2 or H2S use a fitted or predicted kij.
Engine changes are made only with the owner's approval and are named below.

## Unreleased

- **Near-critical bubble points are found** (engine change P15). When the pressure
  search fails, the solver follows the bubble-point curve from the pure components to
  the mixture. Of 1521 measured two-component gas states,
  16 now have no answer (160 before); of 234 three-component states, none (16 before).
  15 of the 16 lie beyond the model's own critical point, and the app now says so;
  the other has several roots.
  Every answer from before is unchanged
  ([design](docs/SATURATION_PRESSURE_DESIGN.md)).
- The averages now include these harder states. Each paper left out of the fit when
  it is tested: 4.5 % for two components (4.6 % before) and 4.0 % for three (3.6 %
  before).
- 11 rows of one published table (`ahmad2014`) had CO2 and methane exchanged; this is
  corrected and recorded. No kij changed.
- **Thirteen more published oils test the Reservoir Oil page** (Jaubert et al.,
  2002), calculated without changing the method. The untuned bubble point has an
  average error of 6.0 %, usually too low. They also show that the number matched to
  one oil's bubble point does not carry over to other oils
  ([results](docs/investigations/thirteen_oils_study.md)). No calculation changed.
- App: result cards no longer cut off digits and units in a small window. The Overview
  and the report no longer say that C7+ and laboratory tests are missing, and the
  Validation page says that kij = 0 holds for its own predictions.

## 1.9.0 (25 December 2026)

Full notes: [`docs/release_notes/v1.9.0.md`](docs/release_notes/v1.9.0.md).

**Reservoir oil (23 December 2026)**
- **A new page, Reservoir Oil, for a real oil with C7+.** It splits C7+ into
  groups with a published method (Pedersen et al., 2024), corrects the liquid
  density, and calculates the bubble point, a constant composition expansion, a
  differential liberation and a separator test.
- It is compared with three published laboratory reports, every typed value
  included. The untuned bubble point is 8 to 10 % too low; with the bubble point
  matched, volumes are within 0.3 % and densities within 2 % on average, but the
  gas of the differential test is 13 to 29 % too high
  ([details](docs/RESERVOIR_OIL.md)).
- The calculations are in a new package, `pvt_phase_simulator_oil`. The engine is
  unchanged; the tests let it confirm the new package's bubble points.

**App and documentation (23 December 2026)**
- **The phase envelope shows its curve first.** The fast extended trace now runs
  before the slow standard trace, and its curve is shown while the rest is still
  running. The calculations and every stored result and export are unchanged.
- The README has pictures and a short summary. It and the faculty summary no longer
  say that only one laboratory's data was used, or that propane + butane mixtures
  were never compared with data.

**New components (21 and 22 December 2026, owner-approved)**
- **CO2, N2 and H2S** in the engine and, as optional inputs, in the app. Eight of the
  18 gas pairs use a kij fitted to published measurements
  (`eos/fitted_kij.py`); the others use the predicted PPR78 kij
  (`eos/predictive_kij.py`). On 1521 measured bubble pressures, each paper left out
  of the fit when it is tested, the average error is 4.6 %
  ([study](docs/investigations/fitted_kij_study.md)). Mixtures with CO2 are refused
  below 216.6 K, where solid CO2 can form.
- **Isobutane and n-butane** in the validation record and, as optional inputs, in the
  app. Their bubble pressures with methane are less accurate: 3.42 % and 3.55 % at
  kij = 0.
- **kij can follow temperature** in every solver. A fixed kij gives the same results
  as before, byte for byte.
- Cases with a butane or a gas are saved as case schema 1.2.0 or 1.3.0. Older case
  files still load.

**Second model (22 December 2026)**
- **A new page, Second Model**, shows bubble and dew pressures from Peng–Robinson and
  from GERG-2008 (CoolProp 6.6.0) side by side. Neither is always closer to the
  measurements ([comparison](docs/investigations/reference_model_study.md)).

**Critical point and bug fixes (21 and 22 December 2026)**
- **RUN CRITICAL SOLVER starts from the phase envelope.** In a check of 52 mixtures
  this start found 45 critical points; the Kay's-rule start found 7.
- Fixed in the app: CO2 mixtures were refused because a search started too cold; an
  envelope with no points showed an application error; an old envelope still marked
  the new operating point; long chart titles were cut off.

**Engine (P13, owner-approved 22 December 2026)**
- **A flash that finds no two-phase root starts again from the stability
  result.** The restart runs only after that failure. Its split must pass every
  convergence test and a check for a more stable third phase; otherwise the
  failure is still reported. New codes: `STABILITY_RESTART_USED` and
  `FLASH_SPLIT_NOT_STABLE`. Results that converged before are byte-identical.

**Engine (owner-approved 15 November 2026: P12, part (b) only)**
- **A stable verdict that rests only on trivial trials is labelled.** When the
  stability verdict is *stable* and both production trials returned the
  trivial solution, the stability result carries the diagnostic
  `STABILITY_TRIVIAL_TRIALS_ONLY` in a new field, `verdict_diagnostics`. The
  verdict is unchanged. Every pre-existing field of every result is
  byte-identical: the engine fingerprint (801 cases, new field left out of the
  comparison), the golden master and the Module 17 validation record all match.
  Part (a) of P12, extra trial starts near the feed, is not approved.

**App and teaching**
- When the diagnostic is present, the Overview shows one short note under the
  single-phase message, and the Diagnostics page lists the code with its
  glossary meaning. Labs 6 and 7 say what the note means.

**Investigations (no engine or app setting changed)**
- **P10 survey** (`docs/investigations/p10_survey.md`): the app's envelope with
  and without the global fallback on 16 cases gives identical points and
  termination reasons on all 32 branches; the fallback never rescued a step;
  20.7 % less time without it. Waiting for the owner's decision.
- **Independent program:** wherever CoolProp's own Peng–Robinson solver and the
  engine both give an answer on the 364 shared cases, the two agree to within one
  part in a million ([check](docs/investigations/coolprop_verification.md)).
- **Other laboratories:** three more hydrocarbon data sets
  ([check](docs/investigations/independent_vle_check.md)), a second set for methane +
  isobutane ([check](docs/investigations/kandil_2010_check.md)), and measured critical
  points and a dew curve ([check](docs/investigations/phase_boundary_check.md)).
- **Mutation testing of `adapters.py`** covers all 884 mutants: 75.9 % →
  95.0 % killed, excluding annotation-only mutants. New tests cover the
  envelope-location, error and kij helpers
  (`docs/investigations/health_check_2026_11.md`).

## 1.8.0 (15 November 2026)

Full notes: [`docs/release_notes/v1.8.0.md`](docs/release_notes/v1.8.0.md).

**App and teaching**
- **Lab 5: liquid density and volume translation**
  (`docs/teaching/LAB_05_LIQUID_DENSITY.md`).
- **Lab 6: phase stability and the flash** and **Lab 7: the critical point,
  the envelope and retrograde condensation**, with instructor keys. Both teach
  honestly where the near-critical stability test misses a two-phase state.
  One new Learn-mode exercise each for Labs 5–7. Every number is recomputed
  by a test.
- **Plain-language glossary of every engine diagnostic code** on the
  Diagnostics page, and a "Meaning" column in the flash diagnostics table. A
  test reads the codes from the engine, so a new code cannot go unexplained.
- **Clearer error messages.** A refused case file says how to get a valid
  one, and an all-zero composition says what to enter.
- **Visible keyboard focus.** A solid focus ring on sidebar page links and
  input fields.

**Engine findings (proposals only; the engine is unchanged)**
- **P12: near-critical false "stable" verdicts**, with a reproducer
  (`tools/reproduce_near_critical_false_stable.py`).

**Evidence and robustness**
- **Health check** (`docs/investigations/health_check_2026_11.md`), with a
  rerunnable real-browser walk of every page (`tools/browser_walk.py`).
- **Tests:**
  - property-based tests of the app layer;
  - independent engine-invariant checks (flash, stability, bubble and dew);
  - tests from mutation testing of `units.py`, `case_files.py` and
    `adapters.py`;
  - claims tests for the status page, the guides and the faculty summary.
- **Offline data tools for a second experimental source**, ready for the
  desktop: `tools/compare_thermoml_vle.py` and
  `tools/compare_liquid_density.py`, the plan `docs/SECOND_SOURCE_PLAN.md`
  (every candidate not yet verified) and a framework design note.

**Documentation**
- `docs/MAINTAINER_GUIDE.md` and `docs/STATE_OF_OPENPHASE.md`.

## 1.7.0 (9 November 2026; tagged and published 15 November 2026)

Full notes: [`docs/release_notes/v1.7.0.md`](docs/release_notes/v1.7.0.md).


- **Engine speed-up, P9 (owner approval A).** Repeated validation of the same
  immutable inputs is skipped. Every result is byte-identical: 801 of 801
  fingerprinted results match, and the full suite passes. The first phase
  envelope of the shipped examples became about 2.1–2.4 times faster on the
  same machine (`docs/investigations/app_performance.md`). P10 records the
  ideas that would change results; none is applied.
- **Optional volume translation, P11 (owner approval C).** A new Péneloux
  module (`eos/volume_translation.py`), off by default and called by no
  solver; all 801 fingerprinted results are unchanged. An app switch adds
  translated phase volumes and densities to Overview. The shifts are fitted
  at T_r = 0.7 to the pure-component reference file; there is no
  mixture-density validation (`docs/VOLUME_TRANSLATION.md`).
- **Polish.** The operating point is marked on the envelope plot. Every
  download is named `openphase-…`. The Validation direction labels are
  capitalised. A test checks that every file the docs mention exists.
- **CO2 and N2 plan (owner approval D).** Documentation only
  (`docs/CO2_N2_ADMISSION_PLAN.md`); every candidate dataset is marked not
  verified.
- **Docs.** A new README, a user guide (`docs/USER_GUIDE.md`), a documentation
  index that separates current from historical documents, and this changelog.

## 1.6.0 (9 November 2026)

Full notes: [`docs/release_notes/v1.6.0.md`](docs/release_notes/v1.6.0.md).

- **Engine (P7, P8, owner-approved).** The saturation solver refines the
  boundary when its scan finds no root, and checks past a failed walk step.
  The validation record was regenerated.
- **kij study (P6) and the optional kij input (Option 2).** kij = 0 stays the
  default and the Validation page always shows the kij = 0 record.
- **App.** Plain-language solver codes, a robustness suite with fixes, cached
  engine results, usability fixes and deployment health checks.
- **Teaching.** Lab 4 (what kij does).

## 1.5.0 (31 October 2026)

[Release notes](https://github.com/mahmoudshanaa79-afk/pvt-phase-simulator/releases/tag/v1.5.0).

- **Engine (P2, owner-approved).** Hidden second dew roots are reported as
  ambiguous (`HIDDEN_SATURATION_ROOT`) instead of as a unique answer.
- **Evidence.** The conditioning-aware dew metric (P3), the pure-component
  check against reference equations of state, and a *Further evidence*
  section on the Validation page.
- **Teaching.** Labs 2 and 3.

## 1.4.0 (30 October 2026)

[Release notes](https://github.com/mahmoudshanaa79-afk/pvt-phase-simulator/releases/tag/v1.4.0).

- **Engine (P1, owner-approved).** Pseudo-arclength continuation tolerates a
  change in the number of cubic roots when the selected root moves smoothly,
  so more extended envelopes close.
- **App.** An honest dew-stop marker (P5) and Learn mode.
- **Teaching and evidence.** Lab 1, the Newton comparison (P4), the dew
  investigation, the engine change proposals and the project status page.

## 1.3.0 (18 October 2026)

[Release notes](https://github.com/mahmoudshanaa79-afk/pvt-phase-simulator/releases/tag/v1.3.0).

- The Phase Envelope page overlays the extended pseudo-arclength trace towards
  the critical region.
- Fixed a crash when re-selecting the sweep variable.
- Real-browser tests in CI.
- The validation framework (typed records, provenance, metrics, evidence
  report).
- The OpenPhase name.

## 1.2.0 (8 September 2026)

[Release notes](https://github.com/mahmoudshanaa79-afk/pvt-phase-simulator/releases/tag/v1.2.0).

- Engineering pressure and temperature sweeps.
- A visible model-scope panel.
- Field units (Pa, MPa, bar, psi; K, °C, °F).
- Save and load cases.
- Downloadable engineering reports.
- An envelope branch that ended in `minimum_step_reached` is now reported as
  incomplete.

## 1.1.0 (1 September 2026)

[Release notes](https://github.com/mahmoudshanaa79-afk/pvt-phase-simulator/releases/tag/v1.1.0).

- The public Streamlit app (Overview, Phase Envelope, Critical Point,
  Validation, Diagnostics), with stale-result handling, CSV/JSON export, a
  localhost smoke check and CI.
- The engine is unchanged.

## 1.0.0 (24 August 2026)

[Release notes](https://github.com/mahmoudshanaa79-afk/pvt-phase-simulator/releases/tag/v1.0.0).

- The Peng–Robinson engine:
  - mixture fugacity and stable-root selection;
  - stability analysis, flash, and bubble and dew pressures;
  - phase-envelope tracing with pseudo-arclength continuation;
  - criticality analysis and a mixture critical-point solver;
  - Plotly figures.
- Validation against methane + ethane and methane + propane VLE data at
  kij = 0.
- Verified property provenance for methane, ethane and propane.
