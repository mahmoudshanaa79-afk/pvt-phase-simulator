# The state of OpenPhase (December 2026)

A short summary for a faculty reader. Every number on this page is recomputed
from the engine or from a committed record by `tests/test_state_of_openphase.py`.

## What it is

OpenPhase is an educational phase-behaviour simulator for light hydrocarbons,
built on the Peng–Robinson equation of state with classical mixing rules. It
covers methane, ethane and propane, whose critical constants come from Yang &
Richter (2025). Isobutane and n-butane are optional in the app, with their
lower accuracy stated beside the inputs, and so are CO2, N2 and H2S, whose pairs
use a kij fitted to measurements or predicted (PPR78). It calculates:
- phase stability (tangent-plane distance);
- two-phase flashes;
- bubble and dew pressures;
- phase envelopes;
- certified mixture critical points.

A public Streamlit app exposes all of it, with Learn mode and seven teaching
labs whose numbers are checked against the engine. Results always carry the
solver's status and reason. An ambiguous or failed calculation is reported as
such, never replaced by a guess.

## Evidence

**Measured VLE, no fitting.** Comparison with May et al. (2015) at kij = 0:

| System | Bubble pressure | Unique dew pressure found |
|---|---|---|
| methane + ethane | 1.02 % AARD at 17 of 17 states | 8 of 17 states, 2.07 % AARD |
| methane + propane | 1.01 % AARD at 23 of 23 states | 1 of 23 states |
| methane + isobutane | 3.42 % AARD at 17 of 17 states | 0 of 17 states |
| methane + n-butane | 3.55 % AARD at 19 of 19 states | 0 of 19 states |

The butane errors are mostly larger than the measurement uncertainty, so they
are a real weakness of the model at kij = 0.

**Dew points are often ill-posed in PR, not wrong.** At most methane +
propane states, PR has two dew pressures for the measured vapour, so the
solver reports *inconclusive*. Comparing PR's vapour composition at the
measured pressure instead, it lies within the stated measurement uncertainty
at 22 of 23 states.

**Pure components.** Against reference equations of state from saturation
down to T_r = 0.5:
- vapour pressures agree to 0.73 % (methane), 0.59 % (ethane) and 0.72 %
  (propane) AARD;
- saturated-liquid densities are off by up to 12.77 %, the known PR bias.

**Critical point.** The certified critical point of 50/50 methane/propane is
321.58 K and 8.534 MPa. Both Gibbs criticality conditions are solved and
re-checked.

**A second model.** The Second Model page compares Peng–Robinson with GERG-2008
(CoolProp 6.6.0). On the measured bubble pressures that both solve, the average
errors are 4.54 % and 2.94 % for two-component gas mixtures, but 3.61 % and
4.81 % for three-component ones and 3.55 % and 9.03 % for methane + n-butane.
Neither model is always closer
([comparison](investigations/reference_model_study.md)).

**A real reservoir oil.** The Reservoir Oil page describes an oil with C7+ by a
published method and calculates three laboratory tests. Against three published
reports the untuned bubble point is 8.1 to 10.2 % too low. With one number
matched to it, volumes below the bubble point are within 0.3 % and oil densities
within 1.9 % on average, but the gas in solution of the differential test is 12.7
to 29.1 % too high. Thirteen more published oils, calculated without changing
anything, have an average error of 6.0 % in the untuned bubble point
([method, results and weak points](RESERVOIR_OIL.md)).

**Software.** CI runs lint, type checks, the full test suite in parallel, a
real-browser test and a check with only the deployed dependencies on every
change. A fingerprint of 801 engine results guards changes that must not
alter results.

## Limitations

- **One source in the protected validation record.** Its states all come from
  May et al. (2015), one laboratory. Other laboratories are compared in separate
  studies: the gas pairs below, and [three more hydrocarbon data
  sets](investigations/independent_vle_check.md) (average bubble-pressure errors
  at kij = 0: methane + ethane down to 126 K, 3.09 %; propane + n-butane, 0.76
  %; propane + isobutane, 0.40 %). A fitted kij of +0.0021 for methane + propane
  is calibration on that source, not validation.
- **No predictive kij helps everywhere.** The published PPR78 kij roughly halves
  the butane bubble-pressure error but makes ethane and propane worse
  ([PPR78 study](investigations/ppr78_study.md)), so kij = 0 stays the default.
- **Dew ambiguity.** Most measured methane + propane dew states have no
  unique PR answer, and the app shows none.
- **Volume translation is not validated for mixtures.** The optional Péneloux
  shift is fitted to pure saturated liquids. It lowers the average
  liquid-density error of the held-out pure states from 8.74 % to 2.64 %
  (methane), but makes the worst near-critical error worse, and no measured
  mixture density has been compared.
- **Eight components.** Methane to n-butane, CO2, N2 and H2S. Mixtures of a
  butane with ethane have not been compared with data. The gas pairs
  were scored on 1521 measured bubble pressures of binaries and 234 of
  three-component mixtures
  ([fitted kij study](investigations/fitted_kij_study.md)). CO2 mixtures are refused below
  216.6 K (no solid phase).
- **Near a critical point** the stability test can wrongly call a state
  stable. No three-phase flash.
- **Reservoir oil** covers black oils only, on sixteen published oils, with one
  adjustable number that does not carry over from one oil to another: no gas
  condensates, viscosity or general EOS tuning.
- **Cold mixtures with H2S** can form a third phase. In a survey of 4000 random
  states, 21 reported splits had a more stable third phase; all 21 contain H2S
  and are at 191.3 K or colder
  ([flash restart study](investigations/flash_restart_study.md)).

## Open decisions, with a recommendation

| Decision | Recommendation |
|---|---|
| Offer a kij for the methane + butane pairs in the app | **Consider it, as an optional input like the others.** The [butane study](investigations/butane_study.md) lowers the average bubble error with it, but on the data it was fitted to. |
| P10: faster envelope options that change result objects | **Approve option (b) only after a wider survey** shows no lost envelope points. Reject (a): it loses a branch and the hidden-root safety net. |
| Volume translation default | **Keep it off** until measured mixture liquid densities are compared. |
| Faculty review of the dew interpretation and the evidence | **Ask for it.** It is the main scientific claim a reviewer should check. |
