# Project status

Last updated: 26 December 2026. v1.9.0 is released, at `8b78fdc`. PRs 92, 93 and 94 came
after it and are on `master`, not in a release.
v1.8.0 is at `5ed8aeb` and v1.7.0 at `923d492`. For a short overview see [STATE_OF_OPENPHASE.md](STATE_OF_OPENPHASE.md);
for how to work on the project see [MAINTAINER_GUIDE.md](MAINTAINER_GUIDE.md).

This page brings together what OpenPhase does today, what supports it, and what
waits on a decision. Details live in the linked documents.

## What exists

**Scientific engine (frozen; changed only with the owner's approval).**

- Peng–Robinson EOS with classical mixing for verified methane, ethane and
  propane; kij = 0 by default, with optional user-supplied kij.
- Tangent-plane-distance stability and two-phase flash. A "stable" verdict
  that rests only on trivial trials is labelled (P12 (b)).
- Bubble and dew pressures with an optional Newton refinement, and honest
  reporting of hidden, multiple and unbracketed roots (P2, P7, P8).
- P–T envelope tracing with natural and pseudo-arclength continuation.
- Mixture criticality derivatives and a critical-point solver that requires
  both Gibbs conditions.
- Scientific plotting.

**Validation framework (V2-01-A to E).**

- Typed records, provenance and serialization.
- Generalized metrics that keep model accuracy separate from software
  correctness.
- A reproducible evidence report over the protected Module 17 data (May et al.,
  2015; CH4+C2 and CH4+C3), and pure-component saturation references.

**Application (public on Streamlit Community Cloud).**

- Flash, phase envelope with the extended display overlay and the operating
  point, critical point, engineering sweeps, validation and diagnostics pages.
- A Reservoir Oil page: C7+ by a published method, corrected densities, and three
  laboratory tests beside published reports ([details](RESERVOIR_OIL.md)). It uses
  its own package, `pvt_phase_simulator_oil`, not the engine.
- Field units, save and load of cases, an engineering report, and exports.
- An optional, clearly labelled kij input (Option 2 of P6).
- Plain-language explanations next to the solver's diagnostic codes.
- Learn mode, with explanations and exercises that are checked against the
  engine, and links to the teaching labs.
- A supported input range of 50–1000 K and 1 Pa–1 GPa, checked before any
  engine call.

**Teaching.** Seven labs in [docs/teaching](teaching/) (methane–propane,
methane–ethane, composition and the envelope, what kij does, liquid density
and volume translation, phase stability and the flash, the critical point and
retrograde condensation), each with an instructor key whose numbers are
recomputed from the engine by the tests.

## Evidence

- A large automated test suite. CI runs lint, types, the full suite in parallel, a
  real-browser test, a localhost health check and a run with only the deployed
  dependencies on every push.
- Experimental bubble pressures (record regenerated after P7 and P8):
  - CH4+C2: 1.02 % AARD, 17 of 17 states;
  - CH4+C3: 1.01 % AARD, 23 of 23 states;
  - CH4+iC4: 3.42 % AARD, 17 of 17 states (validation only);
  - CH4+nC4: 3.55 % AARD, 19 of 19 states (validation only).
- Certified critical point of 50/50 methane/propane: 321.58 K, 8.534 MPa.
- [Dew investigation](DEW_INVESTIGATION.md): the large CH4+C3 dew-pressure
  error comes mostly from an ill-posed question and from hidden second roots,
  not from model error.
- App robustness, performance and usability checks:
  `docs/investigations/app_performance.md`,
  `docs/investigations/usability_review.md` and the robustness tests.

## Decided

| Item | Outcome |
|---|---|
| P1: root-count-tolerant continuation | Done, PR #15. The extended-envelope survey now closes 14 of 16 cases (10 with the pre-P1 rule, both on the P7 solver; 13 and 9 before P7). The 2 that still stop early are trivial-state bubble stops. |
| P5: neutral dew stop marker label | Done, PR #16, in the app layer. The engine's own label is unchanged. |
| P2: refine grid boundaries in the saturation scan | Done, owner-approved. Nine dew results that looked unique are now reported as ambiguous (`HIDDEN_SATURATION_ROOT`); each second root is confirmed. The Module 17 artifacts were regenerated: CH4+C3 dew 7 → 1 unique results, CH4+C2 dew 15 → 12. Bubble results unchanged. |
| Pure-component reference data (V2-01-E) | Accepted, PR #10 (`docs/PURE_COMPONENT_SATURATION.md`). |
| P3: conditioning-aware dew metric | Done for both binaries (`docs/investigations/dew_conditioning.csv`). PR's vapour composition at the measured pressure is within the stated uncertainty at 22 of 23 CH4+C3 states and 16 of 16 assessable CH4+C2 states (15 of 15 before P7). Shown on the Validation page. |
| P4: Newton refinement in validation | Option B, done in PR #18: both runs are reported side by side in `docs/investigations/validation_newton_comparison.md`. The frozen artifacts are unchanged. Newton's extra dew results at multi-root states are labelled one root of several, not accuracy. |
| P6: non-zero kij | Option 2, owner-approved (2 Nov 2026): kij = 0 stays the default and the validation reference; the app offers an optional, labelled kij input (PR #32). Study: `docs/investigations/kij_study.md` (CH4+C3 fitted kij +0.0021). |
| P7: refine boundaries when the scan finds no root | Done, owner-approved (1 Nov 2026). All nine `not_found` bubble states of the record now converge (CH4+C2 bubble 11 → 17, CH4+C3 20 → 23); 7 agree with the Newton option to 1e-8 and 250 K agrees with the independent envelope reference to 5e-14. |
| P8: check past a failed walk step | Done, owner-approved (1 Nov 2026). CH4+C2 dew 008, 009, 013 and 017 have an upper root the solver missed and are now ambiguous; CH4+C2 dew 12 states at 5.34 % → 8 states at 2.07 %. Lab 2 updated. |
| P12: near-critical false "stable" verdicts | Owner decision of 15 Nov 2026: (b) implemented, (a) not approved. A stable verdict that rests only on trivial trials now carries `STABILITY_TRIVIAL_TRIALS_ONLY` in a new field; the verdict and every pre-existing result field are byte-identical. The Overview shows a short note. |
| P9: skip repeated validation of the same inputs | Owner-approved (8 Nov 2026) on the condition that every result stays byte-identical; see PR #43 and `tools/engine_fingerprint.py`. |
| P13: restart a failed flash from the stability result | Done, owner-approved (22 Dec 2026), PR 88. 126 of the 147 flashes that failed for want of a two-phase root in 4000 random states now give a split; results that converged before are byte-identical. |
| P15: follow the bubble-point curve when the search fails | Done, owner-approved (26 Dec 2026), PR 93. Measured gas states without a bubble point: 160 -> 16 of 1521 and 16 -> 0 of 234. Every earlier answer is unchanged. |
| Parallel CI | Accepted default: the full suite runs with pytest-xdist (`-n auto --dist loadfile`); every test still runs once. |
| Supported input range | Accepted default: 50–1000 K and 1 Pa–1 GPa, checked by the form, sweeps and case files (`adapters.py`). |

## Waiting on an owner decision

| Item | Where | Effect |
|---|---|---|
| P10 (b): turn off the app envelope's global fallback | `docs/ENGINE_CHANGE_PROPOSALS.md`, `docs/investigations/p10_survey.md` | Survey of 16 cases (15 Nov): identical envelope points and termination reasons on all 32 branches; the fallback never rescued a step; 20.7 % less envelope time. Recommended: approve as a one-line app setting change. |
| P14: check component names once per evaluation | `docs/ENGINE_CHANGE_PROPOSALS.md` | Gas cases 3 to 5 times faster in a prototype, with identical results. |
| Faculty review | review brief (private artifact) | Six scientific questions for a reviewer |

## Not implemented (by design, for now)

- Three-phase or multiphase flash.
- Volume translation in the solvers or in exports. The optional Péneloux table
  on Overview is display-only and fitted to pure saturated liquids, so liquid
  densities of mixtures are still not quantitative.
- Hydrocarbons heavier than n-butane in the engine (the Reservoir Oil page has its
  own C7+ description), and a kij input for the butane pairs.
- A non-zero kij between hydrocarbons by default: there it is optional and
  user-supplied. Gas pairs (CO2, N2, H2S) use a fitted or a predicted kij, and the
  app says so beside every result.
- A second source inside the protected validation record. Other sources are
  compared in studies outside it.

## Suggested next steps, in order

1. **Owner:** decide P14 and P10 (b). Both make the slow part of the phase
   envelope faster; both have been measured without a changed envelope point.
2. **Owner:** refuse H2S mixtures below the freezing point of H2S, as the app
   already does for CO2, or not.
3. **Owner:** review the Reservoir Oil page. It is now compared with sixteen oils;
   none of them is a heavy oil.
4. **Owner:** ask a faculty member to review the evidence.

## Session log

Newest first. One short entry per task, written by whichever account did the
work and added in that task's PR. Sessions read only the latest few entries.

- **2026-12-26, desktop (overall check of the app; PR 94, merged with the owner's yes):**
  - PRs 92 and 93 were merged with the owner's yes. Then every page and main button was
    run with 12 mixtures (one to eight components, near and beyond critical, sour gas,
    the input limits) and in a real browser. No page failed, and no error was hidden.
  - Out-of-date texts, corrected: the Overview and the HTML report denied C7+ and
    laboratory tests, which the Reservoir Oil page has had since v1.9.0; the Validation
    page said that production predictions use kij = 0, true only for that page.
  - Result cards cut off digits and units in a small window ("8.6715 ..."). They now
    continue on a second line. `tests/test_app_overall_check.py` fails without the fixes.
  - `tools/browser_walk.py` failed at the example list: its click scrolled the sidebar,
    and scrolling closes an open list. It now scrolls first. The app is not at fault: a
    list that is already in view opens at the first click.
  - No calculation changed.

- **2026-12-26, desktop (P15, near-critical bubble points; PR 93, merged with the owner's yes):**
  - When the bubble-pressure search fails, the engine now follows the bubble-point
    curve from the pure components to the mixture (`eos/bubble_curve.py`). Its answer
    must still pass the Newton solve, every existing final gate and a stability check.
  - Measured gas states without an answer, shipped kij: 160 -> 16 of 1521 and 16 -> 0
    of 234. Of the 16, 15 lie beyond the model's own critical point, and the result
    says so; the other has several roots.
  - The first CI run failed on one state that this Windows computer had solved: close
    to a critical point the curve's stopping rule sat below the rounding error. It now
    stops when a tiny correction no longer shrinks. With nine roundings of each of the
    299 states that the curve decides, none changes its outcome (six did before).
  - `ahmad2014`: CO2 and methane were exchanged in 11 rows of the published record.
    Corrected and recorded; no kij changed.
  - On papers left out of the fit, average bubble-pressure error 5.12 -> 4.45 % (two
    components) and 6.20 -> 4.00 % (three components, never fitted). The last number
    was 3.61 %: it rises because the 16 hardest states are now counted.
  - Engine fingerprint: 34 of 801 cases differ, and all 34 were failures before.

- **2026-12-26, desktop (thirteen more oils; PR 92, merged with the owner's yes):**
  - Jaubert et al. (2002), read through the AUB Libraries: 13 oils, 19 bubble points,
    12 expansions and 6 differential tests, calculated with the method as it was.
    `tools/run_thirteen_oils_study.py` writes every value.
  - Untuned bubble point: 6.0 % average error, 5.7 % too low on average, 13.5 % at
    worst. With the average kij of the three earlier reports: 5.0 %, so the earlier
    "within 2 %" does not carry over to new oils. The guide now says so.
  - Three compositions are misprinted in the paper (two add up to 70 and 90 %, one
    has methane and ethane exchanged). The paper's own separator tables prove the
    right values; the data file keeps the printed ones beside them.
  - No calculation changed.

- **2026-12-25, desktop (v1.9.0 released, owner-approved):**
  - The owner approved merging and publishing v1.9.0. PR 72 was merged at `8b78fdc`;
    `master` CI passed there before the tag was made and the release published.
  - Public app: it was asleep, and waking it loaded the new version, so no reboot was
    needed. The Reservoir Oil page is there; its first oil gives a bubble point of
    18.17 MPa, with its charts and no error. Nothing else was checked there today.
  - Next, for the owner: P14 and P10 (b); then the faculty review.

- **2026-12-24, desktop (release v1.9.0 brought up to date; PR 72):**
  - PRs 89 and 90 were merged with the owner's yes; `master` CI passed at `40c3832`.
  - The draft covered 5 of the 23 merges since v1.8.0. `master` is merged in, and
    `docs/release_notes/v1.9.0.md` now covers all of them, with their limits.
    `tests/test_release_notes_v1_9.py` recomputes the numbers it quotes.
  - New check for this release: v1.8.0 and this branch were run side by side on the
    801 cases of `tools/engine_fingerprint.py` (`verdict_diagnostics` left out):
    795 are byte-identical. The other six are the app's critical-point button, which
    starts from the phase envelope since PR 81; from the same start the engine's
    solver gives identical results for all six.
  - The changelog no longer says that kij = 0 is the default for every pair: gas
    pairs use a fitted or predicted kij since PR 83.
  - Next: the owner approves or declines the release. After the merge: tag, publish,
    reboot the public app.

- **2026-12-23, desktop (reservoir oil; PR 90, merge approved by the owner):**
  - New package `pvt_phase_simulator_oil` and page: C7+ split and grouped by the
    method of Pedersen et al. (2024), density correction, bubble point, constant
    composition expansion, differential liberation and separator test. No engine
    file changed.
  - Compared with three published reports read through the AUB Libraries. Untuned
    bubble points are 8 to 10 % too low on all three. The gas of the differential
    test stays 13 to 29 % too high after matching: this is the weak point.
  - The default of 12 heavy groups follows the book. Three groups fit the
    differential test better; that was seen before choosing, and both are reported.
  - Found on the way: for a heavy oil the engine's bubble search finds no answer,
    because it takes the phase with the smaller Z as the liquid. Here the liquid can
    have the larger Z. Not changed, and not yet a proposal.
  - The first push failed CI, rightly: the new header line read the page's title,
    which Streamlit sets only inside its own server, so a plain start of the app
    crashed. The page is now compared as an object. The author's name in
    `pyproject.toml` was also misspelled and is corrected.

- **2026-12-23, desktop (first impression; PR 89, merged 23 Dec):**
  - PR 88 (P13) was merged with the owner's yes; `master` CI passed at `b154c3a`.
    The public app needs a reboot to load it.
  - The Phase Envelope page shows its curve first: the extended trace takes 1.6 s
    and the standard trace 28 s for the default case on one desktop, so the
    extended trace now runs first. In a real browser the curve was on screen after
    4 s and everything after 32 s. No engine file, result or export changed.
  - README: pictures, a short summary, and two outdated limits corrected (other
    laboratories have been compared; propane + butanes have been compared).
  - Still for the owner: P14 and P10 (b), which would make the slow part faster.

- **2026-12-22, desktop (P13, flash restart; PR 88, merged 22 Dec):**
  - PRs 84 to 87 were merged with the owner's yes and checked on the public app.
  - Engine change, approved by the owner as a draft: a flash that stops with
    `FLASH_NO_RR_ROOT` starts again from the stability result. 126 of the 147
    flashes that failed this way in 4000 random states now give a split.
  - The earlier survey had left out cold H2S. There a third phase can be more
    stable, so a restarted split is also checked for one. 15 are refused; a
    second program finds that 2 are still missed.
  - The engine fingerprint (801 cases) is byte-identical. Two test changes: the
    test that recorded the old failure was replaced, as its text said, and
    `test_no_physical_rr_root_after_unstable_gate_is_failed_not_stable` now
    covers the flash with and without a usable restart. No tolerance or
    reference number changed.
  - Not changed, for the owner: 19 of 949 ordinary splits have the same
    weakness, all with H2S at 191.3 K or colder (it freezes at 187.7 K). The app
    refuses CO2 below its freezing point, but not H2S.

- **2026-12-22, desktop (second model, GERG-2008; PR 87, merged 22 Dec):**
  - New app page "Second Model": bubble and dew pressure from Peng-Robinson and
    from GERG-2008 (CoolProp 6.6.0, a new dependency, Python 3.12 only) side by
    side. No engine, `data/` or validation file changed.
  - CoolProp's own mixture search failed on ordinary mixtures and sometimes
    returned a false boundary, so the search is our own
    (`reference_model.py`). An answer needs equal pressure and fugacities, a
    stability test and the model's normal range (90-450 K, up to 35 MPa).
  - Scored on 3204 measured pressures (`tools/run_reference_model_study.py`). The
    page was planned as "High Accuracy" and renamed, because GERG-2008 is not
    always better: closer for two-component gas bubble pressures (2.94 against
    4.54 %), further off for three-component mixtures (4.81 against 3.61 %), dew
    pressures and methane + n-butane (9.03 against 3.55 %).
  - Page lists in tests and tools now include the page; no tolerance or reference
    number changed.

- **2026-12-22, desktop (fitted kij for gas pairs; PR 86, merged 22 Dec):**
  - Added 720 two-component and 234 three-component states typed from 14 papers;
    all 18 gas pairs now have measurements.
  - New file `eos/fitted_kij.py`: 8 pairs take a constant kij fitted to those
    data, the other 10 keep PPR78, with a smooth hand-over to PPR78 between 200 K
    and 170 K. No existing engine file, `data/` file or validation record changed.
  - On papers left out of the fit, average bubble-pressure error 5.37 -> 4.58 %
    (two components) and 6.41 -> 3.61 % (three components, never fitted). States
    not solved: 152 -> 161 of 1521. Below 200 K there is no gain.
  - The app uses it for gas pairs, so gas cases give slightly different numbers
    than before; cases without a gas are unchanged. Tests that named PPR78 as the
    app's gas kij, or quoted the old 801-state figures, were changed for that
    reason; no tolerance or reference number changed.
  - Tested in scratch, not added: a second parameter (lij) helps the nitrogen
    pairs but not the average on unseen papers, and needs a change to the frozen
    mixing rule.

- **2026-12-22, desktop (application bug check):**
  - Checked every page and action with 14 difficult cases, and 3995 random
    flashes against an independent tangent-plane test. No engine file changed.
  - Fixed in the app, each with a test in `tests/test_app_bug_hunt.py`: the
    critical search and the extended envelope started CO2 mixtures below
    216.6 K, so they were refused; an envelope with no points showed an
    application error instead of the solver's reasons; a stale envelope still
    located the new operating point; absent components were sent to the engine
    in gas cases (a two-component solve took about ten times longer);
    `run_validated_flash` ignored the gas kij; the message for a missing branch
    covered the operating point and was cut off, so it now stands above the
    chart; long chart titles were cut off; two texts were out of date.
  - A gas case now lists only the components present in results and exports. Two
    PR 84 tests that expected all eight, and one test of the moved message, were
    changed for those reasons; no tolerance or reference number changed.
  - Proposed, awaiting the owner: P13 (restart a failed flash from the stability
    result; 69 of 70 failures converge in a prototype) and P14 (check names once
    per evaluation; eight-component envelope 1123 s to 198 s).
  - Not fixed: 8 of 3065 "stable" verdicts were wrong near critical or
    liquid-liquid states (P12); there is no three-phase flash.

- **2026-12-21, desktop (kij follows temperature; gases in the app):**
  - PR 83 (gases in the engine) merged after CI passed, with the owner's yes.
  - Owner approved making kij follow temperature. Every solver accepts a
    temperature-dependent kij; the envelope checks each point at its own
    temperature, arclength tracing adds the exact -(dkij/dT) sqrt(ai aj) term,
    and the critical solver uses kij at each trial temperature. Fixed mappings
    take the old code paths: engine fingerprint 801 of 801 identical.
  - App: optional CO2, N2 and H2S (case schema 1.3.0), PPR78 kij(T) for gas
    pairs, the user's hydrocarbon kij kept, CO2 refused below 216.6 K at input,
    envelope and scan starts kept above it, an accuracy note from the study.
  - Not done: data for seven gas pairs and for multicomponent gas mixtures.

- **2026-12-21, desktop (CO2, N2 and H2S in the engine; draft PR):**
  - Owner approved step 1: the three gases in the frozen `data/` and engine,
    PPR78 kij for their pairs, and a block on CO2 mixtures below 216.6 K.
    Hydrocarbon pairs keep kij = 0, so the golden master and validation
    records are byte-identical; only the `component_properties.csv` pin moved.
  - Constants: Yang & Richter (2025) Table 5, read on 2026-12-21, methane read
    as a control. PPR78 group constants: Privat's thesis (2008) Table II.4, all
    28 used checked against a second copy.
  - Evidence: `tools/run_gas_study.py` scores 801 bubble pressures (14 NIST
    ThermoML records, 11 pairs): average error 15.7 % at kij = 0, 3.8 % with
    PPR78, on the 722 states both solve. Seven pairs have no data.
  - Not done: app support (kij depends on temperature, so the envelope pages
    need a decision), mixtures of three or more gases against data, dew points.

- **2026-12-21, desktop (merged PRs 75 to 81; two wording corrections):**
  - The owner approved the merges; PRs 75, 76, 77, 79, 78, 80 and 81 are in
    `master` with CI green. The app now has the butanes and the envelope start.
  - Done, on `docs-after-butanes`: the out-of-date sentence in the frozen
    `docs/EXPERIMENTAL_VALIDATION.md` now says the app accepts the butanes (the
    owner approved this one change; no number changed). The independent VLE
    report now says that Seong (2008) and Lim (2004) share an author, so its
    three data sets are two further research groups, not three.
  - Next, for the owner: CO2, N2 and H2S; the v1.9.0 release (PR 72).

- **2026-12-21, desktop (automatic start for the critical solver in the app):**
  - The owner approved merging PRs 75 to 80 and making the envelope start the
    app's automatic way of finding critical points.
  - Done, on `envelope-start-in-app`: RUN CRITICAL SOLVER follows the dew curve,
    then the bubble curve, to its near-critical end and starts the unchanged
    engine solver there (`critical_start.py`). The submitted state is tried last.
    Every start is listed with the engine's reasons.
  - The settings equal those of `tools/run_coolprop_verification.py` (45 of 52
    critical points found, against 7 from Kay's rule); a test keeps them equal.
    Mixtures of very similar components may still find none, and say so.
  - Needs the owner: the sentence in the frozen `docs/EXPERIMENTAL_VALIDATION.md`
    ("The app still calculates with methane, ethane and propane only") is out of
    date once PR 75 merges. It was not edited.
  - Not changed: engine, `data/`, validation artifacts, kij = 0 default.

- **2026-12-21, desktop (critical points and a retrograde dew curve):**
  - Done, on `phase-boundary-check`: `tools/run_phase_boundary_check.py`
    compares Peng-Robinson (kij = 0) with three measured methane + propane
    critical points (Seneviratne et al. 2017) and seven phase-boundary points of
    a lean natural gas (Cristancho et al. 2011). GERG-2008 values are generated
    offline with CoolProp 6.6.0.
  - Critical points: the envelope start finds 3/3, Kay's rule 1/3. PR is within
    6.2 K of GERG-2008; both miss the methane-rich measurement by about 27 K.
  - Dew curve: at 4 of 7 temperatures PR has two dew pressures and the solver
    returns `MULTIPLE_SATURATION_ROOTS`; the measurements lie on both branches.
    PR's cricondentherm is at least 0.98 K too cold (GERG-2008: 1.31 K).
  - Not changed: engine, `data/`, validation artifacts, defaults.

- **2026-12-21, desktop (verification against an independent program):**
  - Done, on `coolprop-verification`: the engine solved the same 364 PR cases
    as CoolProp 6.6.0 (its own cubic backend and algorithms, loaded with the
    engine's constants, kij = 0): all 10 pairs of the five components plus two
    multicomponent feeds (`docs/investigations/coolprop_verification.md`).
  - Every converged engine answer is CoolProp's answer: 155/155 bubble and
    147/147 dew pressures, and every converged critical point, agree within
    1e-6 relative. The 9 dew cases the engine does not solve all lie below its
    1 kPa search floor.
  - Found: the critical solver's basin is narrow (about 0.5-1 % for ethane +
    propane). It converges in 13/52 cases from a start 3-5 % off and 7/52 from
    Kay's rule. A candidate start built only from public functions (trace the
    dew branch with the pseudo-arclength tracer to its near-critical end, then
    solve) converges in 45/52; the 7 left are isobutane + n-butane and propane
    + isobutane, the most similar molecules.
  - Not changed: engine, data/, validation. The envelope start is a candidate
    for the app (owner decision). Draft PR for review.

- **2026-12-21, desktop (three independent VLE data sets):**
  - Done, on `independent-vle` (stacked on `ppr78-study`): bubble pressures
    against three NIST ThermoML records from laboratories outside the May
    group (`docs/investigations/independent_vle_check.md`): Han et al. 2012
    methane + ethane (60 mixture states, 126-140 K), Seong et al. 2008
    propane + n-butane (70) and Lim et al. 2004 propane + isobutane (36), the
    last two new binaries. Checked extractor; raw files hashed, not
    redistributed; pure-component ends scored separately.
  - kij = 0: 3.09 % AARD (20/60 within U) for methane + ethane, 0.76 %
    (62/70) for propane + n-butane, 0.40 % (36/36) for propane + isobutane.
    Every state converged under every model. Against Raoult's law built from
    each record's own pure pressures, the measured propane + butane vapour
    fractions lie 1.6-1.9 times as far from ideal as PR: a consistency
    indication about the vapour data, not proof.
  - Not changed: engine, data/, validation, defaults. Draft PR for review.

- **2026-12-21, desktop (second data source: Kandil et al. 2010):**
  - The owner approved downloading the NIST ThermoML record for Kandil et al.
    (2010), methane + isobutane at 151-251 K (doi 10.1021/je900971r; 19,978
    bytes, SHA-256 in the manifest; not redistributed, same policy as May 2015).
  - Done, on `kandil-2010-check` (stacked on `ppr78-study`): a read-only,
    out-of-sample check (`docs/investigations/kandil_2010_check.md`), with a
    checked extractor (the record gives the isobutane fraction, not methane's;
    rows paired by state). Bubble AARD on its 10 states: kij = 0 3.08 %
    (2/10 within U), PPR78 2004 1.68 % (8/10), E-PPR78 1.66 % (8/10), the
    May-fitted 0.012 1.32 % (10/10). The May-fitted kij survives a data set it
    never saw. The three states below 180 K (89-92 % methane) stay about 2.6-
    3.7 % low under every model: kij has little leverage there (0.25-0.43 %
    per 0.01) and they would need kij 0.06-0.14, so that error is not a kij
    problem; they also carry the largest relative U(p) (7.2 and 4.2 %).
  - Not changed: engine, data/, validation, defaults. Draft PR for review.
- **2026-12-20, desktop (merged PR 47 and PR 74; predicted kij study):**
  - The owner approved merging PR 47 (butanes for validation) and PR 74 (the
    butane study); both merged, CI green on `master`. PR 75 (butanes in the app)
    now targets `master` and stays a draft.
  - Done, on `ppr78-study`: a read-only test of a published, predictive kij,
    PPR78 (Jaubert & Mutelet 2004) and E-PPR78 (2022), on all 76 states
    (`docs/investigations/ppr78_study.md`). Nothing is fitted. PPR78 (2004),
    which predates the data, lowers the butane bubble AARD (3.42 -> 1.32 %,
    3.50 -> 2.61 % on shared states) but raises it for ethane (0.92 -> 1.26 %)
    and propane (1.01 -> 1.46 %). E-PPR78 is worse for propane and n-butane.
    No published kij beats kij = 0 everywhere, so kij = 0 stays the default.
  - Constants read from the torch-flash transcriptions; the 2004 set reproduces
    the paper's Appendix A example, the 2022 set agrees with the tables on
    wiki.whitson.com. The papers' PDFs were not downloaded.
  - Next: the owner decides on PR 75 and on a second data source.

- **2026-12-20, desktop (butanes as optional inputs in the app, draft):**
  - Done, on `butanes-in-app`, stacked on the butane study PR: plan step 5 (a).
    Isobutane and n-butane can be entered under *More components: butanes*. A
    case without them is unchanged: same mixture, case-file bytes and exports.
    A butane case is saved as case schema 1.2.0, names all five components in
    tables, exports and reports, and shows the accuracy note. Butane kij pairs
    stay 0 and volume translation says it has no butane shift.
  - Needs the owner: one sentence in the frozen `docs/EXPERIMENTAL_VALIDATION.md`
    ("The app still calculates with methane, ethane and propane only") must go
    when this merges. It was not edited.
  - Open PRs: 47, 74 and this one (all drafts, merge in that order), and 72.
  - Next: the owner reviews the butanes; then decide on a butane kij input.

- **2026-12-20, desktop (butane study and per-system accuracy table):**
  - Done, on `butanes-followup`, stacked on PR 47: plan step 6 with the Table 5
    constants (`docs/investigations/butane_study.md`). Fitted kij +0.0120
    (CH4+iC4) and +0.0098 (CH4+nC4) bring the bubble AARD to about 1.1 % and
    1.6 % over all states, but the highest-pressure CH4+nC4 states get worse
    (state 008: +4.5 % to +6.7 %). This is
    calibration on one source and is applied nowhere. The two `not_found`
    dew states have no PR dew pressure to find. The Validation page now shows
    accuracy per system. The published CH4+C2 and CH4+C3 studies are unchanged.
  - Open PRs: 47 (butanes, draft), its follow-up (draft) and 72 (v1.9.0 draft).
  - Next: the owner reviews the butanes; then the butanes in the app (plan
    step 5 (a)).

- **2026-12-20, desktop (butanes admitted on the draft branch, not merged):**
  - Done: the six Table 5 values were read from the open-access article, shown
    to the owner and entered with approval; `tools/admit_butanes.py` ran in
    final mode. CH4+C2 and CH4+C3 rows and the golden master are
    byte-identical. Bubble: CH4+iC4 3.42 % AARD (17 of 17), CH4+nC4 3.55 %
    (19 of 19), mostly outside the measurement uncertainty. Dew: 0 of 36
    unique. New tests recompute every quoted butane number, and a separate
    Peng–Robinson solver that imports nothing from the engine reproduces all
    76 bubble pressures. The Validation page says the butanes are
    validation only.
  - Known on this computer, also on unmodified `master`:
    `test_the_proposal_table_matches_the_reproducer` fails because two starts
    tie and rounding decides which is named (0.65 here, 0.6 in the table). The
    test was not changed.
  - Open PRs: 47 (butanes, draft, owner review) and 72 (v1.9.0 draft, awaiting
    the owner).
  - Next: the owner reviews the butane accuracy and decides the merge; then
    plan step 6 (kij and dew studies with the final constants).

- **2026-12-20, desktop (butanes draft brought up to date):**
  - Done: merged `master` into the butanes draft (PR 47). The only conflict
    was this log; every entry is kept. No value was changed: the butanes are
    still provisional and not admitted. The owner's local project folder
    moved, so its Python environment was repaired; no tracked file changed.
  - Open PRs: 47 (butanes draft, Table 5 values) and 72 (v1.9.0 draft,
    awaiting the owner).
  - Next: the owner reads the six Table 5 values; then the final step in
    PR 47. The owner also decides v1.9.0.

- **2026-11-15, web (release v1.9.0 prepared, draft, not merged):**
  - Done: version 1.9.0 with `uv lock`; `docs/release_notes/v1.9.0.md`
    (merged work only, honest limits) with `tests/test_release_notes_v1_9.py`
    recomputing every number; CHANGELOG 1.9.0 section.
  - Open PRs: 47 (butanes draft) and this draft (awaiting the owner).
  - Next: owner approves or declines v1.9.0; the desktop tags v1.8.0 at
    `5ed8aeb` and, if approved, v1.9.0 at this PR's merge commit.

- **2026-11-15, web (final handoff of the web session):**
  - Done: merged PR 66 (v1.8.0, merge commit `5ed8aeb`), PR 68 (P12 (b),
    byte-identical results), PR 69 (second-source desktop findings), PR 70
    (P10 survey) and PR 71 (adapters mutation testing, 95.0 %). Opened draft
    PR 72 (v1.9.0). Recheck of the final tree, run in the session: gates
    clean; full suite 2221 passed; `tests/test_app_browser.py` and the
    keyboard-focus tests passed; browser walk 32 of 32; deploy and smoke
    checks passed with runtime-only dependencies.
  - Open PRs: 47 (butanes draft, Table 5 values) and 72 (v1.9.0 draft,
    awaiting the owner).
  - Next: the desktop tags v1.8.0 at `5ed8aeb`; the owner decides v1.9.0
    and P10 (b); then the butanes and the second-source checklist.

- **2026-11-15, web (adapters.py mutation testing completed):**
  - Done: cosmic-ray ran all 884 mutants of `adapters.py`. Excluding the 165
    annotation-only mutants, the score went from 75.9 % to 95.0 % with two
    new test files (envelope-location, error, kij, refusal and view helpers).
    The 36 survivors are listed and explained in
    `docs/investigations/health_check_2026_11.md`: 34 are equivalent, and 2
    change the kij widget's step constant.
  - Open PRs: 47 (butanes draft) and this one.
  - Next: recheck master; draft v1.9.0; handoff.

- **2026-11-15, web (P10 survey, investigation only):**
  - Done: `tools/run_p10_survey.py` ran the app's envelope with and without
    the global fallback on the 16 survey cases. All 32 branches have identical
    accepted points and termination reasons; the fallback was tried 56 times
    and never rescued a step; the envelope time is 20.7 % lower without it.
    `docs/investigations/p10_survey.md` and its CSV, with a test that
    recomputes every number. No setting changed; P10 still waits for the
    owner.
  - Open PRs: 47 (butanes draft), 68 (P12 (b)), 69 (second-source plan) and
    this one.
  - Next: owner decides P10 (b); adapters mutation run.

- **2026-11-15, web (second-source plan: desktop findings recorded):**
  - Done: `docs/SECOND_SOURCE_PLAN.md` records the desktop's attempt: the
    ThermoML search API returned 503; four candidate DOIs have no ThermoML
    record (404), including the new Int. J. Thermophys. (2026) methane +
    propane paper; the VLE tool reproduces the record on the real May (2015)
    file (SHA-256 recorded; a test recomputes the numbers from the record).
    Every candidate is still NOT VERIFIED. A "next attempt" checklist for the
    desktop is added.
  - Open PRs: 47 (butanes draft), 68 (P12 (b)) and this one.
  - Next: P10 survey; adapters mutation run.

- **2026-11-15, web (v1.8.0 merged; P12 (b) implemented, owner-approved):**
  - Done: merged PR 66 (v1.8.0) with merge commit `5ed8aeb` for the desktop
    to tag. P12 (b): a stable verdict that rests only on trivial trials now
    carries `STABILITY_TRIVIAL_TRIALS_ONLY` in a new stability-result field,
    `verdict_diagnostics`; the verdict is unchanged. The Overview shows a short
    note, the Diagnostics page lists the code, and Labs 6 and 7 explain it.
    Proofs on one machine: engine fingerprint 801 of 801 identical with the
    new field left out; golden-master comparison report identical to
    master's; Module 17 record byte-identical. P12 (a) is not approved.
  - Open PRs: 47 (butanes draft) and this one.
  - Next: P10 survey; second-source plan update; adapters mutation run.

- **2026-11-15, desktop (v1.8.0 released, owner-approved):**
  - Done: the owner approved v1.8.0, P12 (b) only, and a P10 survey with no
    engine change. Merged master into the release PR, dropped the "awaiting
    approval" wording, and released v1.8.0 from this PR's merge commit.
  - Open PRs: 47 (butanes draft, Table 5 values).
  - Next: P12 (b) diagnostic; P10 survey; second-source downloads (desktop).

- **2026-11-15, web (release v1.8.0 prepared, draft, not merged):**
  - Done: version 1.8.0 (`uv lock`), `docs/release_notes/v1.8.0.md` (merged
    work only, honest known limits; numbers checked by
    `tests/test_release_notes_v1_8.py`), CHANGELOG section. Draft PR
    "Release v1.8.0 (awaiting owner approval)".
  - Open PRs: this release draft; 47 (butanes draft, Table 5 values).
  - Next: the owner approves v1.8.0; then merge, and the desktop tags it
    (tags and `gh release` are blocked in the web sessions).

- **2026-11-15, web (final web session: handoff):**
  - Done today, all merged:
    - error hints (PR 55);
    - handover documents (56);
    - property tests (57);
    - code glossary (58);
    - health check and browser walk (59);
    - engine invariants (60);
    - P12 reproducer and proposal (61);
    - Labs 6 and 7 (62);
    - offline second-source tools (63);
    - keyboard focus (64);
    - mutation tests (65).
    Full suite 2163 passed on the release branch; the browser walk had 31 of
    31 checks pass.
  - Open PRs: the v1.8.0 release draft (owner approval) and 47 (butanes
    draft, Table 5 values).
  - Next: the six "Suggested next steps" above, in order. This web account
    ends today; the desktop session continues from this log.

- **2026-11-15, web (mutation testing and the tests it called for):**
  - Done: cosmic-ray on `units.py`, `case_files.py` and `adapters.py`.
    Without annotation-only mutants:
    - units 83.9 % -> 95.0 %;
    - case files 76.4 % -> 89.3 %;
    - adapters (time-boxed, 475 of 872 mutants) 54.4 % -> 75.4 %.
    New tests: `tests/test_units_known_values.py`,
    `tests/test_case_files_edges.py` and `tests/test_adapters_boundaries.py`
    (for example a 1.1.0 case file losing its kij, and `true` accepted as a
    number). Results in `docs/investigations/health_check_2026_11.md`. The
    CHANGELOG "Unreleased" section now lists everything since v1.7.0.
  - Next: rerun the adapters mutants with the envelope-helper tests; draft
    v1.8.0.

- **2026-11-15, web (visible keyboard focus):**
  - Done: a keyboard probe of the real page found that a focused sidebar page
    link got only a 15 % background tint and a focused number field no ring at
    all. `styles.FOCUS_STYLE` adds a solid focus ring in the theme's link
    colour (sidebar links, number fields, inputs, selects); nothing else in the
    theme changes. `tests/test_app_keyboard_focus.py` (Chromium, keyboard
    Tab) fails on the old code and passes now.
  - Next: mutation-testing results, draft v1.8.0.

- **2026-11-15, web (offline data tools for a second source):**
  - Done: `tools/compare_thermoml_vle.py` reads a ThermoML JSON record, pairs
    P and y by (T, x) and runs the frozen engine's bubble and dew at kij = 0
    (or `--kij`). On a fixture built from committed May (2015) rows it
    reproduces the validation record's statuses, pressures, reasons and
    codes. `tools/compare_liquid_density.py` compares measured liquid
    densities with PR with and without the shipped Péneloux shift. Also
    `docs/SECOND_SOURCE_PLAN.md`, with every candidate NOT VERIFIED and the
    exact desktop commands, and `docs/SECOND_SOURCE_FRAMEWORK_DESIGN.md`
    (design only; the adapter is untouched).
  - Next: the desktop downloads candidates and runs the tools; draft v1.8.0.

- **2026-11-15, web (Labs 6 and 7):**
  - Done: Lab 6, phase stability and the flash: TPD at four pressures,
    Rachford-Rice by hand, Wilson vs converged K-values, and a near-critical
    "stable" verdict that the envelope contradicts. Lab 7, the critical point,
    the envelope and retrograde condensation: certified critical point from
    two seeds, cricondenbar and cricondentherm, a retrograde isotherm at
    327 K, and the states just inside the dew curve that the flash calls
    single phase (both tie to proposal P12). Every number is recomputed by
    `tests/test_teaching_lab_06.py` and `tests/test_teaching_lab_07.py`. One
    Learn-mode exercise each for Labs 5-7 (`tests/test_learn_labs_5_7.py`).
    Linked from Learn mode, README, user guide and docs index.
  - Next: mutation testing results, offline data tools, draft v1.8.0.

- **2026-11-15, web (engine finding: proposal P12):**
  - Done: `tools/reproduce_near_critical_false_stable.py` and proposal P12 in
    `docs/ENGINE_CHANGE_PROPOSALS.md`. For 50/50 C1/C3 at 8.534 MPa, the flash
    reports "stable" from 314 K to 320 K (both stability trials trivial), yet
    the extended envelope puts every state inside the two-phase region. At
    314 K one extra start near the feed finds a negative tangent-plane
    distance. Suggested: (a) extra starts near the feed when both trials are
    trivial; (b) a diagnostic when "stable" rests only on trivial trials.
    `tests/test_reproduce_near_critical_false_stable.py` pins the evidence.
    The engine is unchanged.
  - Next: owner decides P12; Labs 6-7.

- **2026-11-15, web (engine invariants, read-only):**
  - Done: `tests/test_engine_invariants.py` (171 checks, about 5 s) recomputes
    from the engine's public functions, with the engine's own tolerances:
    flash material balance, normalized phases, equal fugacities and
    K = y/x; each trial's tangent-plane distance and the verdict that
    follows; bubble/dew K-values and equal fugacities at the reported
    pressure. The grid covers 25 converged two-phase flashes, 29 stable feeds
    and 7 converged bubble/dew points. Every invariant holds, so no engine
    proposal was needed.
  - Next: mutation testing, Labs 6-7, offline data tools.

- **2026-11-15, web (health check and browser walk):**
  - Done: `docs/investigations/health_check_2026_11.md`. On fresh master:
    - every gate passed; full suite 1861 passed in 245 s; coverage 89.1 %
      (app 93.1 %);
    - the deployed-only environment passed;
    - the bad-input probe found two weak messages (fixed in PR 55);
    - only 4 of 42 diagnostic codes were explained (fixed in PR 58).
    New `tools/browser_walk.py` runs every action twice, parses every
    download, does save/reload/load, kij, volume translation and 390 px
    checks: 31 of 31 passed. New `tests/test_status_claims.py` checks the
    status page's and the guides' current-state numbers.
  - Next: engine invariants, mutation testing, Labs 6-7, offline data tools.

- **2026-11-15, web (plain-language glossary of every engine code):**
  - Done: the app explained 4 of the engine's 42 diagnostic codes. The
    Diagnostics page now shows a glossary table of all 42, and the flash
    diagnostics table has a "Meaning" column. `tests/test_code_glossary.py`
    reads the codes from the engine source, so a new code without an entry
    (or an entry for a removed code) fails the test. Codes and engine
    messages are still shown verbatim.
  - Next: engine invariants and mutation testing.

- **2026-11-15, web (property-based tests for the app layer):**
  - Done: `tests/test_app_properties.py` (hypothesis, derandomized, about 2 s)
    covers several properties: every unit conversion round-trips; inputs
    inside 50-1000 K and 1 Pa-1 GPa are accepted unchanged and those outside
    are refused with the limits in the message; compositions not totalling
    100 mol % and out-of-range kij are refused; save-then-load gives the same
    case; arbitrary bytes and corrupted fields give a case-file error; every
    export parses and contains its inputs; the report shows the inputs and
    the engine's status; sweep requests are accepted exactly when the range
    and point count are valid.
  - Next: diagnostic-code glossary, engine invariants, mutation testing.

- **2026-11-15, web (handover documents):**
  - Done: `docs/MAINTAINER_GUIDE.md` covers setup, daily commands, what CI
    runs, adding a test, the frozen-engine rule and proposals, the release
    procedure (tags and `gh release` from the desktop) and troubleshooting.
    `docs/STATE_OF_OPENPHASE.md` is a short faculty-facing summary with
    recommendations for each open decision; every number in it is checked by
    `tests/test_state_of_openphase.py`. Also a CHANGELOG "Unreleased" section,
    the docs index, and stale status lines (five labs; v1.7.0 published).
  - Open PRs: 47 (butanes draft, Table 5 values).
  - Next: the health-check report and the browser walk.

- **2026-11-15, web (error messages say how to fix them):**
  - Recorded: the desktop tagged and published v1.7.0 on 15 Nov 2026 at
    `923d492` (GitHub release "OpenPhase v1.7") and checked the live app: it
    woke in 31 s and a flash ran with no errors.
  - Done: a refused case file now adds "Choose a .json file made with Save
    case in OpenPhase, or enter the inputs in the form instead", and an
    all-zero composition says to enter a positive mol % for at least one
    component. Found in the 2026-11 health check;
    `tests/test_error_hints.py` fails on the old code and passes now.
  - Open PRs: 47 (butanes draft, Table 5 values).
  - Next: the rest of the health check (browser walk, docs truth).

- **2026-11-10, web (v1.7.0 tag blocked; Lab 5):**
  - v1.7.0: master CI on `923d492` passed, but this web session could not
    push the annotated tag `v1.7.0` (the git proxy refused the tag push four
    times) and has no tool to create a GitHub release. Neither the tag nor
    the release exists yet. The desktop runs `git tag -a v1.7.0 923d492` and
    `git push origin v1.7.0`, then the `gh release create v1.7.0 ...` command
    from the owner's instructions.
  - Second CH4+C3 source and measured mixture densities: not done.
    trc.nist.gov (ThermoML), doi.org and the publishers are blocked by this
    session's network proxy (403), so nothing was downloaded or parsed and no
    dataset is called verified.
  - Done: Lab 5, liquid density and volume translation
    (`docs/teaching/LAB_05_LIQUID_DENSITY.md`, with an instructor key). It
    covers pure propane by hand, the saturation-curve errors before and after
    the shift, and a two-phase C1/C3 mixture. Every number is recomputed by
    `tests/test_teaching_lab_05.py`. Linked from Learn mode, the README, the
    user guide and the docs index.
  - Open PRs: 47 (butanes draft, Table 5 values).
  - Next: tag and release v1.7.0 (desktop). Allow trc.nist.gov in the web
    environment to run the second-source and mixture-density studies.

- **2026-11-09, web (butanes DRAFT, owner approval B, not merged):**
  - Done: draft PR "Butanes: DRAFT, do not merge until Table 5 values
    arrive". Second data file and manifest (36 May 2015 points), optional
    butane systems, and `tools/admit_butanes.py`, the one final-step
    command. Consumers (validation adapter, kij report, count tests) now work
    before and after admission. Dry run on provisional CoolProp values: C1-C3
    rows byte-identical to master, golden master unchanged. Suite after
    admission: 1860 passed; the only failure is the provenance gate for
    provisional rows, which final-mode rows pass. Provisional bubble AARD
    3.45 % (C1+iC4) and 3.56 % (C1+nC4); all 36 dew states stop with the
    engine's own reason. See `docs/investigations/butanes_admission_dry_run.md`.
  - Next: the owner enters the Table 5 values and runs the final step.

- **2026-11-09, desktop (v1.7.0 released, owner-approved):**
  - Done: the owner approved publishing v1.7.0. Dropped the "awaiting approval"
    wording from the changelog and this page, then merged the release PR; the
    tag `v1.7.0` and the GitHub release come from its merge commit once master
    CI passes. Also corrected "volume translation not yet built" here.
  - Open PRs: 47 (butanes draft, Table 5 values).
  - Next: the owner supplies the six Table 5 values, then the butanes consumer
    updates; the owner decides P10.

- **2026-11-09, desktop (volume translation table was hidden):**
  - Done: flipping "Show volume-translated densities" changed nothing visible,
    because the table sat inside the collapsed "Technical details" section.
    AppTest reads collapsed content, so the tests passed. It now follows the
    phase compositions on Overview; an AppTest check (which fails on the old
    code) and a browser step guard it.
  - Next: merge master into PR 51; the owner decides v1.7.0.

- **2026-11-09, desktop (v1.6.0 published; review of the finalize session):**
  - Done: published v1.6.0 at `34ac3e5` (owner-approved; the fix for repeated
    sweeps went in first). Independently checked the finalize session: the P9
    caches give identical results serially and in 8 threads; a separate script
    reproduces the volume-translation density errors; a real-browser walk of
    every page shows no errors, and the public app runs current master.
  - Fixed: the app said the first envelope takes "half a minute to a minute".
    Timed from click to plot it takes 103 s on the public app and 115-162 s on
    a laptop, so the note now says one to three minutes.
  - Open PRs: 51 (release v1.7.0, owner), 47 (butanes draft, Table 5 values).
  - Next: owner decides v1.7.0, P10 and P11 defaults.

- **2026-11-08, web (release v1.7.0 prepared, not merged):**
  - Done: on fresh master (after PRs 43, 44, 46, 48, 49, 50) the full suite,
    `tests/test_app_browser.py`, `tools/streamlit_smoke.py` and
    `tools/deploy_check.py` (runtime-only environment) passed. Version 1.7.0
    (`uv lock`), `docs/release_notes/v1.7.0.md` (only what merged; numbers
    checked by `tests/test_release_notes.py`), changelog section.
  - Open PRs: this release PR (do not merge without the owner), butanes
    draft (do not merge).
  - Next: owner approves v1.7.0; tag v1.6.0 first if it is still wanted.

- **2026-11-08, web (CO2/N2 plan, owner approval D, docs only):**
  - Done: `docs/CO2_N2_ADMISSION_PLAN.md`: why CO2 and N2 are harder (kij,
    solid CO2, supercritical N2), property sources, provisional CoolProp
    6.6.0 constants run in the session, candidate VLE datasets (all marked
    not verified: ThermoML, doi.org and publishers did not resolve from the
    web session), steps and owner decisions. Nothing in data/, engine or app.
  - Open PRs: butanes draft (do not merge).
  - Next: release v1.7.0 PR (awaiting owner approval).

- **2026-11-08, web (volume translation P11, owner approval C):**
  - Done: optional Péneloux module `eos/volume_translation.py`, off by
    default and called by no solver (engine fingerprint unchanged). App
    switch "Advanced: volume translation (Péneloux)" adds one Overview table.
    Shifts fitted at T_r = 0.7 against the accepted pure-component reference
    file. Held-out liquid-density AARD 8.74/6.51/5.51 % falls to
    2.64/2.69/2.76 % (C1/C2/C3). The worst error, at T_r = 0.98, gets slightly
    worse. No mixture-density validation. See `docs/VOLUME_TRANSLATION.md`.
  - Open PRs: butanes draft (do not merge).
  - Next: release v1.7.0 PR (awaiting owner approval).

- **2026-11-08, web (final docs):**
  - Done: new README (what OpenPhase is and is not, quick start, public app,
    pages, labs, evidence, known limits); `docs/USER_GUIDE.md`;
    `docs/README.md` index split into current, design and historical
    documents; `CHANGELOG.md` from the GitHub releases and release notes. The
    README evidence table is checked against the record by
    `tests/test_validation_claims.py`.
  - Open PRs: butanes draft (do not merge).
  - Next: release v1.7.0 PR (awaiting owner approval).

- **2026-11-08, web (final polish):**
  - Done: rewrote the top of this page (what exists, decided items incl.
    P6-P9, waiting items, not implemented, next steps); parallel CI and the
    50-1000 K / 1 Pa-1 GPa input range recorded as accepted defaults.
    Usability findings #8 (all downloads `openphase-`), #10 (capitalised
    Validation direction labels, same stored values) and #11 (operating point
    marked on the envelope plot) fixed with tests. New
    `tests/test_docs_references.py` checks that every path the docs mention
    exists (none were dead).
  - Next: butanes draft PR, final docs.

- **2026-11-08, web (engine speed-up P9, owner approval A):**
  - Done: `tools/engine_fingerprint.py` hashes the complete canonical form of
    801 results (all 40 May states both ways, with and without Newton and kij;
    synthetic binaries and ternaries; flash; stability; the app's envelope,
    overlay, saturation pair, critical point and map). P9 as applied: a
    validation that already succeeded for the very same immutable row, row
    tuple, interaction mapping or (Z, A, B) root is not repeated; every call
    path and every public check is unchanged. 801 of 801 results identical,
    full suite green with no test edited. First envelope 82 -> 35 s (default
    example), 107 -> 48 s (critical seed), same machine. App time note
    updated and pinned to the measured CSV. P10 (result-changing speed-ups)
    measured and written up for the owner.
  - Next: final polish, butanes draft PR, final docs.

- **2026-11-08, desktop (release v1.6.0):**
  - Done: the owner approved v1.6. After this PR merges and master CI passes,
    the desktop session publishes the release (tag `v1.6.0`), and the owner
    reboots the Streamlit app.
  - Owner approvals for the next session (2026-11-08): engine speed-ups with
    byte-identical results (P9); a butanes draft PR on provisional values, not
    merged until the Table 5 values arrive; optional volume translation; a
    CO2/N2 plan (docs only).
  - Next: the finalize session (toward v1.7).

- **2026-11-08, desktop (repeated sweep bug):**
  - Done: an independent review of PR 39 found that repeating a sweep with the
    same inputs failed ("stopped unexpectedly") and removed the earlier result:
    the cached function updated a progress bar created outside it, which
    Streamlit cannot replay on a cache hit. Sweeps now use a small bounded
    store, with the progress bar outside it. A new test repeats flash, critical
    solver, criticality map and sweep through their real pages; it fails on the
    old code.
  - Next: merge master into PR 36, then release v1.6.0.

- **2026-11-03, web (Diagnostics raw-objects freeze, owner report):**
  - Done: the owner reported the app freezing after the Diagnostics "Show
    advanced raw public objects" switch. Reproduced in a real browser: with
    nothing run the switch is harmless, but after a phase envelope it drew
    the full envelope object (about 43 MB of JSON) and froze the tab. The
    page now shows a short envelope summary and offers the full object as a
    download built only on click. Tests: `tests/test_app_diagnostics_raw.py`
    and a browser step that turns the switch on and off.
  - Next: owner decisions on PR 36 (v1.6.0), P9 and the input range.

- **2026-11-03, web (v1.6.0 release notes updated, not merged):**
  - Done: merged master (crash hunt, performance, usability, deployment
    health, and the Diagnostics fix) into
    `release-v1.6.0` and added them to
    `docs/release_notes/v1.6.0.md`. PR 36 stays open; no tag.
  - Waiting for the owner: approve PR 36 (then merge, tag, reboot and run
    the checklist in `docs/STREAMLIT_APPLICATION.md`); P9; the input range;
    the butane values.

- **2026-11-03, web (deployment health):**
  - Done: `tests/test_app_deployment.py` (runtime imports declared, lock pins
    the project and its dependencies, Python 3.12 everywhere, every
    `config.toml` option is a Streamlit option, the app and engine import only
    built modules, the known-limits text). `tools/deploy_check.py` runs every
    page and a flash with only the deployed dependencies; it and
    `tools/streamlit_smoke.py` pass in a `--no-dev` environment. The app's
    known limits now name the validation source (May et al. (2015), via NIST
    ThermoML) and the input range. Reboot steps and a post-reboot checklist in
    `docs/STREAMLIT_APPLICATION.md`.
  - Next: the v1.6 release notes in PR 36 (owner decides the release).

- **2026-11-03, web (usability review):**
  - Done: `docs/investigations/usability_review.md` (12 findings from desktop,
    phone and dark-scheme screenshots). Fixed the 2 high and 5 medium ones:
    an honest envelope time note (minutes, not 20-30 s), Overview starts with
    "Start here" and shows the result before the model panel, the sidebar is
    collapsed on phones, empty states name the button, the composition table
    shows 6 significant figures with mol % (its format string was invalid),
    the phase split is stated in words, and Learn mode links the four labs.
    `tests/test_app_usability.py` pins each fix; the browser test adds a
    390 px page load and flash.
  - Open (low, for the owner): download names mix `pvt-` and `openphase-`.
  - Next: deployment health, then the v1.6 release notes.

- **2026-11-03, web (app performance):**
  - Done: `tools/profile_app.py` and `docs/investigations/app_performance.md`
    (before/after, median of 3). The phase envelope is the only slow action
    (about 2-3 min, engine time); everything else is under 5 s. Engine results
    are now cached with `st.cache_resource` (deeply immutable, bounded), so a
    repeated envelope takes 0.13 s instead of 3.4 s; the sweep is cached too.
    `tests/test_app_performance.py` proves byte-identical results and exports,
    complete keys and bounded memory. Engine proposal P9 (validate component
    parameters once per evaluation, about half the envelope time) waits for
    the owner.
  - Next: usability review and fixes.

- **2026-11-03, web (crash hunt):**
  - Done: robustness AppTests (`tests/test_app_robustness*.py`, harness in
    `tests/_robustness.py`) drive every page with hostile inputs, every unit,
    kij edges, odd sweeps, broken case files and every RUN action with each
    shipped example; a scenario fails on a raw exception, a generic
    safe-boundary message or a logged app error. Fixed: inputs the engine
    raises on (supported input range 50-1000 K, 1 Pa-1 GPa, now checked in
    the form), engine reasons shown when an action still raises, and deeply
    nested case files. No number changed.
  - Open: the input range is a web-session choice; the owner may change it.
  - Next: app performance (profile, caching), then usability.

- **2026-11-03, desktop (kij input visual check):**
  - Done: checked the web session's PRs 28 and 30-35 on GitHub (all merged,
    master CI green) and the kij expander in the real app: fields, disabled
    absent pairs, badge, caption and result note all correct. One fix: the
    Overview "Model and limitations" text still said "no fitted interaction
    parameters are used" with a user kij set; it now states the kij used.
  - Open: PR 36 (release v1.6.0) waits for the owner.
  - Next: owner approves v1.6 (then merge, tag, reboot and check the live
    app); butane values from Yang & Richter (2025) Table 5.

- **2026-11-02, web (v1.6.0 release prepared, not merged):**
  - Done: version 1.6.0 in `pyproject.toml` and `uv.lock`, the "(v1.6)"
    deployment wording in the README and `STREAMLIT_APPLICATION.md`, and
    `docs/release_notes/v1.6.0.md`. PR "Release v1.6.0 (awaiting owner
    approval)" is open and not merged; no tag.
  - Waiting for the owner: approval of the release PR, then the tag and the
    Streamlit Cloud reboot; the butane Table 5 values.
  - Next: after approval, merge, tag v1.6.0 and check the public app.

- **2026-11-02, web (butanes admission plan, docs only):**
  - Done: `docs/BUTANES_ADMISSION_PLAN.md`, a step-by-step plan for admitting
    isobutane and n-butane once the owner supplies the six Yang & Richter
    (2025) Table 5 values and approves the frozen-path edits. Nothing applied;
    `data/` and the engine are untouched.
  - Waiting for the owner: the six values and the approval; the choice of a
    second CSV versus extending the existing one; app option (a) or (b).

- **2026-11-02, web (Lab 4: what kij does):**
  - Done: `docs/teaching/LAB_04_BINARY_INTERACTION.md` (CH4+C3 at 243.62 K):
    bubble pressures at kij = 0 and the fitted +0.0021 against four measured
    states, a P-x-y table at both kij, and the state 013 dew solve, which
    stays ambiguous at both kij (20 of 23 CH4+C3 dew states ambiguous either
    way). No dew pressure is quoted at an ambiguous state.
    `tests/test_teaching_lab_04.py` recomputes every number through the app's
    input boundary and the engine.
  - Next: the v1.6.0 release PR (owner approval needed), the butanes plan.

- **2026-11-02, web (optional kij input, Option 2):**
  - Done: the owner approved Option 2 of P6. The sidebar form has a collapsed
    *Advanced: binary interaction (kij)* expander (one field per pair in the
    mixture, default 0, range -0.10 to +0.20). The submitted kij reaches every
    engine call the app makes; with kij = 0 no `binary_interactions` is passed,
    so results and exports are byte-identical. A non-zero kij shows a
    *user-supplied kij* badge and is stated on result pages, in exports, the
    HTML report and case files (schema 1.1.0 only when non-zero). The
    Validation page keeps the kij = 0 record. The operating-temperature
    readout also lists the incipient phase, for Lab 4.
  - Next: Lab 4 (kij), then the v1.6 release PR for the owner.

- **2026-11-02, web (plain-language solver codes):**
  - Done: `src/pvt_phase_simulator_ui/solver_codes.py` gives one sentence each
    for `BOUNDARY_SATURATION_ROOT`, `HIDDEN_SATURATION_ROOT` +
    `MULTIPLE_SATURATION_ROOTS` and `SATURATION_ROOT_UNBRACKETED`, always next
    to the code. The Phase Envelope action also solves bubble and dew pressure
    at the operating temperature; codes are explained there, on Diagnostics,
    in a Validation-page table of record states, in the export (schema 1.2.0)
    and in the HTML report. AppTests cover one real state per code.
  - Next: the owner-approved optional kij input (Option 2), then Lab 4.

- **2026-11-02, web (P7/P8 follow-ups):**
  - Done: reran the envelope survey (14 of 16 closed; P7 also fixed the 330 K
    warm start) and extended `tools/run_hidden_dew_root_check.py` to confirm
    every `HIDDEN_SATURATION_ROOT` state without the production verdict, by
    bracketing, PR's bubble isotherm or the traced dew branch, recorded per
    state in `docs/investigations/hidden_dew_root_check.csv` (13 of 13
    confirmed; CH4+C2 008 only by the dew branch). Stale numbers fixed in Lab 1,
    Learn mode, `PROJECT_STATUS.md`, `VALIDATION_FRAMEWORK.md`,
    `DEW_INVESTIGATION.md` and `STREAMLIT_APPLICATION.md`, with a test that
    recomputes each from the record. PR #27's evidence files are labelled
    pre-P7/P8 and left unchanged.
  - Next: plain-language solver codes in the app, then the kij input.

- **2026-11-02, web (kij study, P6):**
  - Done: `tools/run_kij_study.py`, the rendered `docs/investigations/kij_study.md`
    and `tests/test_kij_study.py` (PR #28), rerun on the P7/P8 engine; kij = 0
    reproduces the regenerated Module 17 record state by state. No engine
    change. Fits to bubble pressure: CH4+C2 0, CH4+C3 +0.0021 (AARD 0.99 % to
    0.68 % on a fixed set of 22); provisional butanes +0.0121 (iC4) and +0.0098
    (nC4). A constant kij does not reduce the ambiguous dew states. Published
    PR kij values could not be verified from the web session.
  - Next: P7/P8 follow-ups (stale numbers, survey rerun), plain-language
    solver codes, the owner-approved optional kij input (Option 2), Lab 4.

- **2026-11-02, web (CI: run the full suite in parallel):**
  - Done: the "Full test suite" step runs `pytest -n auto --dist loadfile`
    (pytest-xdist added to the dev group, `uv.lock` updated). After P7/P8 the
    serial suite took about 15.5 min of its 20-min step on master, and the kij
    study PR timed out at 84 %. Same tests, same gates, same timeout.
  - Open: PRs #28, #30, #31 and #32 merge master in after this.
  - Next: finish the kij study PR, then the chain.

- **2026-11-01, desktop (engine P7 + P8, owner-approved):**
  - Done: `saturation_pressure.py` runs the boundary walk when the grid finds
    no root (P7) and, where a walk stops at a failed step, checks the rest of
    the interval with a bounded Newton solve that may only make a result
    ambiguous, never supply its pressure (P8). Module 17 artifacts, the
    Newton comparison and the P3 study regenerated; Lab 2 and the validation
    write-up updated. The Newton comparison now also treats states the
    default solver calls ambiguous as multi-root.
  - Parallel: the web session's kij study (PR #28) must merge master and
    rerun on the new engine.
  - Next: release v1.6 (owner approval); then the butanes decision.

- **2026-11-01, desktop (new components proposal):**
  - Done: `docs/NEW_COMPONENTS_PROPOSAL.md`. The May (2015) ThermoML record
    already holds CH4+isobutane (17 states) and CH4+n-butane (19 states); a PR
    preview at kij = 0 gives bubble AARD 3.45 % and 3.51 % (bias about -3.5 %)
    with provisional CoolProp critical constants. Two solver findings, proposed
    as P7 (refine boundaries when the scan finds no root: recovers all 9
    `not_found` bubble states of the current record) and P8 (the P2 walk stops
    one step short: one butane dew result is the wrong root of two). An
    independent audit finds the same in the published record: CH4+C2 dew 009
    and 013 have a second PR root (013: reported -25.8 %, other root -1.4 %).
  - Parallel: the web session runs the kij study (P6) on branch `kij-study`.
  - Next: owner decisions in section 7 of the proposal; read the butane values
    in Yang & Richter (2025) Table 5.

- **2026-10-31, desktop (release v1.5.0):**
  - Done: the owner approved v1.5. This PR bumps the version to 1.5.0. After it
    merges and master CI passes, the desktop session publishes the release
    (tag `v1.5.0`) and the owner reboots the Streamlit app.
  - Next: choose the next large step from `## Suggested next steps` (new
    components, kij, volume translation) or the faculty review.

- **2026-10-31, desktop (Validation page):**
  - Done: the Validation page has a "Further evidence" section with three tabs,
    each read from committed results with no calculation at page load:
    - dew conditioning (P3);
    - Newton refinement (P4);
    - pure components (V2-01-E).

    Checked visually in the local app; tests cover the summaries and the page.
  - Next: release v1.5 (owner approval), then the owner reboots the app.

- **2026-10-30, desktop (P3):**
  - Done: the dew conditioning study now covers CH4+C2 and CH4+C3 and survives
    isolated bubble-solve failures (grid of converged solves, interpolation
    fallback recorded per state). CH4+C3 values reproduce the earlier study to
    1e-8. CH4+C2: 15 of 15 assessable states within 1 U, 2 states above the
    converged isotherm.
  - Next: the Validation page "Further evidence" tabs (branch
    `validation-page`), then release v1.5.

- **2026-10-30, desktop (P2):**
  - Done: applied P2 in `saturation_pressure.py` as a stepwise walk from each
    converged node beside a failed one. Nine dew states became ambiguous. The
    ninth, CH4+C2 010, has a second root the Module 17 scan had missed. All nine
    second roots are confirmed by `tools/run_hidden_dew_root_check.py`.
    Regenerated the Module 17 artifacts and the Newton comparison, and updated
    the pinned values with explanations. Labs 2 and 3 quote no dew values and
    are unaffected.
  - Next: P3 (conditioning-aware dew metric for both binaries), then the
    Validation page "Further evidence" tabs (branch `validation-page`).

- **2026-10-30, web (Lab 3):**
  - Done: teaching Lab 3 (methane-propane 30/70, 50/50 and 70/30: envelope
    landmarks, certified critical points, trends with composition, and oil
    versus gas-condensate behaviour at 300 K), in PR #22. No fixed-temperature
    dew pressures are quoted (P2). Every key number is recomputed by
    `tests/test_teaching_lab_03.py`.
  - Open: PR #22 awaits CI. The desktop session is working on P2, P3 and the
    Validation page; if P2 changes bubble or critical results, the lab tests
    will flag the key.
  - Next: the desktop session continues with P2, then P3 and the Validation
    page.

- **2026-10-30, web (Lab 2):**
  - Done: teaching Lab 2 (methane-ethane at 243.6 K: bubble pressures, a P-x-y
    diagram from flash results, comparison with the May 2015 bubble data and the
    protected validation record), in PR #21. No dew pressures are quoted (P2).
    Every key number is recomputed by `tests/test_teaching_lab_02.py`.
  - Merged in PR #21 after CI passed. Lab 3 (composition effects on the
    methane-propane envelope) is in PR #22. If P2 changes bubble results, the
    lab tests will flag the key.
  - Next: Lab 3.

- **2026-10-30, desktop (pure-component data):**
  - Done: the owner dropped the wait for faculty review and approved P2, P3 and
    the pure-component reference data, each with the best-science option.
    Accepted the CoolProp-evaluated reference EOS data (PR #10). Published the
    v1.4.0 release on master `9787226`, with code identical to `609a809`.
  - Next: P2 (refine hidden-root grid intervals and report several roots as
    inconclusive), then P3 (conditioning-aware dew metric), then show both and
    the pure-component check on the Validation page.

- **2026-10-30, web (release v1.4.0):**
  - Done: the owner approved release v1.4. PRs #15 (P1), #16 (P5), #18 (P4
    report) and #17 (survey docs) are merged, each after CI passed. PR #19 bumps
    the version to 1.4.0 and describes the public deployment as v1.4 once it is
    rebooted.
  - PR #19 merged as commit 609a809 and master CI passed on it. The web session
    could not push the tag: the git proxy returned HTTP 403 for `v1.4.0`, while
    branch pushes work.
  - Open: the desktop session creates the tag `v1.4.0` on commit 609a809 (not on
    the current master head) and publishes the GitHub release. The notes are in
    the web session's last message. The owner then reboots the Streamlit app.
    Draft PR #10 awaits the faculty review. P2, P3 and the pure-component data
    stay on hold.
  - Next: send the faculty brief and act on the answers.

- **2026-10-30, web (survey):**
  - Done: re-ran the extended-envelope survey with the current code and added
    `tools/run_envelope_survey.py`. The old "10 closed, 6 early" case list was not
    kept, so the new list is a stated reconstruction. Before P1 it closes 9 and
    stops early in 7. Now it closes 13 and stops early in 3 (a warm-start bubble
    initialization failure and two trivial-state stops). Updated
    `docs/STREAMLIT_APPLICATION.md` and marked decision 1 done here and in
    `docs/DEW_INVESTIGATION.md`. Moved P1 and P5 to a "Decided" table.
  - Open: draft PR #10 awaits the faculty review. P2, P3 and the
    pure-component data are on hold until then.
  - Next: release v1.4.0 once this PR is merged and master CI is green.

- **2026-10-30, web (P4):**
  - Done: P4 option B. `tools/run_validation_newton_comparison.py` runs the Module
    17 data with and without Newton refinement and writes
    `docs/investigations/validation_newton_comparison.md`, in PR #18. The frozen
    artifacts are not regenerated, and the default run is checked against them.
    Newton solves 4 more CH4+C2 and 3 more CH4+C3 bubble states. Its extra dew
    results are labelled one root of several and left out of accuracy (P2, on
    hold). State CH4+C3 023 converges to different roots in the two runs.
  - Merged in PR #18 after CI passed. Draft PR #10 awaits the faculty review.
  - Next: merge the survey docs (PR #17), then release v1.4.0.

- **2026-10-30, web (P5):**
  - Done: the owner approved P5. The app now labels the standard dew stop marker
    "Dew branch stopped (engine near-critical guard)", in PR #16. Application
    layer only; the engine's own label in `plotting.py` is unchanged because the
    approval did not name that file.
  - Open: PR #16 awaits CI. P2, P3 and the pure-component data are on hold
    until the faculty review. P4 (option B) is queued.
  - Next: P4 option B as a separate PR.

- **2026-10-30, web (P1):**
  - Done: the owner approved P1. Implemented root-count-tolerant continuity in
    `pseudo_arclength.py` only, with the 25% jump guard and the proposal's
    tests, in PR #15. The 50/50 methane/propane dew branch now reaches
    322.52 K / 8.472 MPa. One existing test changed its example input, because
    P1 closes the case it used.
  - Merged in PR #15 after CI passed and an independent review. The review
    found three vacuous rejection tests, which were rewritten before merge.
  - Open: draft PR #10 awaits the faculty review. P2, P3 and the
    pure-component data are on hold until then.
  - Next: P5 (PR #16), then P4 option B.

- **2026-10-30, desktop:**
  - Done: added `CLAUDE.md` with the project rules, the two-account workflow
    and token-saving defaults that sessions follow without being asked.
  - Open: draft PR #10 (pure-component reference data) awaits an owner
    decision.
  - Next: the owner decides on engine proposals P1–P5 and PR #10; send the
    faculty brief.
