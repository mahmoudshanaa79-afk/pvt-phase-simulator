# OpenPhase

*An open phase-behaviour simulator built on the Peng–Robinson equation of state.*

OpenPhase (repository and distribution name `pvt-phase-simulator`) calculates
the phase behaviour of light-hydrocarbon mixtures. It is an educational and
portfolio project: every result states its status and the engine's own reason,
and every number shown to students is recomputed from the engine by a test.

![A phase envelope drawn by OpenPhase: bubble curve, dew curve and the operating point](docs/images/phase_envelope.png)

*The phase envelope of 50 % methane + 50 % propane. The cross is the submitted
state, 300 K and 5 MPa: inside the envelope, so gas and liquid coexist.*

**In short**

- Give it a mixture, a temperature and a pressure. It says whether you get gas,
  liquid or both, and how much of each.
- Eight components: methane to n-butane, CO2, N2 and H2S.
- A separate page for a real reservoir oil with C7+: bubble point, density and
  three standard laboratory tests, compared with sixteen published oils.
- Compared with 1521 measured bubble pressures of gas mixtures from 28 published
  papers: 4.5 % average error, with each paper left out of the fit when it is
  tested.
- 18 of those 1521 states have no converged answer, nearly all because the model's
  own critical point comes first. The app then shows the solver's own reason instead
  of a guess.

![The Overview page of the app after a flash calculation](docs/images/overview.png)

- **Public app:** <https://pvt-phase-simulator-wpykmumyxwefbv3prht7gv.streamlit.app/>
  (Streamlit Community Cloud, served from `master`; it can take a minute to
  wake up).
- **Where the project stands:** [`docs/PROJECT_STATUS.md`](docs/PROJECT_STATUS.md).
- **How to use the app:** [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md).
- **All documentation:** [`docs/README.md`](docs/README.md).
- **Changes by version:** [`CHANGELOG.md`](CHANGELOG.md).

## What OpenPhase is

- A Peng–Robinson model with classical mixing rules for **methane, ethane and
  propane**, whose critical constants and acentric factors are verified
  against Yang & Richter (2025), doi:10.1021/acs.jced.5c00110.
- Phase-stability tests (tangent-plane distance), a two-phase flash, bubble
  and dew pressures, phase-envelope tracing (with an optional extension
  towards the critical region) and a certified mixture critical-point solver.
- Compared, without any fitting, with 40 measured methane + ethane and
  methane + propane states from May et al. (2015).
- A Streamlit app with a Learn mode and seven teaching labs.

## What OpenPhase is not

- **Not commercial PVT software**, and not a substitute for engineering
  review.
- Not a full reservoir-fluid package. The Reservoir Oil page covers black oils
  only, with one adjustable number: no gas condensates, no constant-volume
  depletion, no viscosity and no general EOS tuning.
- Not a three-phase or multiphase flash.
- Not a density tool for its eight components. Plain PR saturated-liquid densities are off by up to about 13 %.
  An optional, display-only volume translation narrows the average error for
  pure saturated liquids, but no mixture density has been validated
  ([`docs/VOLUME_TRANSLATION.md`](docs/VOLUME_TRANSLATION.md)).

## Quick start

You need Python 3.12 or newer and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --locked
```

```bash
uv run streamlit run streamlit_app.py
```

The app opens in your browser. Pick an example in the sidebar, press
**RUN FLASH**, then open the other pages. The
[user guide](docs/USER_GUIDE.md) walks through each one.

## App pages

| Page | What it does |
|---|---|
| Overview | The flash result for the submitted case: phases, fractions, compositions, model scope, downloads |
| Phase Envelope | Bubble and dew curves, the optional extended trace towards the critical region, and the operating point |
| Critical Point | The certified critical-point solver and a criticality map |
| Engineering Sweeps | Flash results over a pressure or temperature range; failed points stay failed |
| Reservoir Oil | A real oil with C7+: constant composition expansion, differential liberation and separator test, beside published laboratory data |
| Second Model | Bubble and dew pressure from Peng–Robinson and from GERG-2008, side by side |
| Validation | The protected comparison with measured data, plus further evidence tabs |
| Diagnostics | Solver codes and engine messages in plain language |

The sidebar also holds **Learn mode** (explanations and "Try this"
exercises), **Save or load case**, and the collapsed **Advanced: binary
interaction (kij)** inputs. kij = 0 unless you set a value; a non-zero kij is
labelled as user-supplied in every result and export. The collapsed
**Advanced: volume translation (Péneloux)** switch, off by default, adds
translated phase volumes and densities to Overview without changing any
result.

## Teaching labs

- [Lab 1: methane–propane phase behaviour](docs/teaching/LAB_01_METHANE_PROPANE.md)
- [Lab 2: methane–ethane bubble pressures and the P–x–y diagram](docs/teaching/LAB_02_METHANE_ETHANE.md)
- [Lab 3: how composition moves the phase envelope](docs/teaching/LAB_03_COMPOSITION_AND_THE_ENVELOPE.md)
- [Lab 4: what kij does](docs/teaching/LAB_04_BINARY_INTERACTION.md)
- [Lab 5: liquid density and volume translation](docs/teaching/LAB_05_LIQUID_DENSITY.md)
- [Lab 6: phase stability and the flash](docs/teaching/LAB_06_STABILITY_AND_FLASH.md)
- [Lab 7: the critical point, the envelope and retrograde condensation](docs/teaching/LAB_07_CRITICAL_POINT_AND_RETROGRADE.md)

## Evidence

From the protected validation record
([`docs/EXPERIMENTAL_VALIDATION.md`](docs/EXPERIMENTAL_VALIDATION.md)),
at kij = 0:

| System | Bubble pressure | Unique dew pressure found |
|---|---|---|
| methane + ethane | 1.02 % AARD, 17 of 17 states | 8 of 17 states |
| methane + propane | 1.01 % AARD, 23 of 23 states | 1 of 23 states |
| methane + isobutane | 3.42 % AARD, 17 of 17 states | 0 of 17 states |
| methane + n-butane | 3.55 % AARD, 19 of 19 states | 0 of 19 states |

Most dew failures are not solver crashes. At those states PR itself has two
dew pressures, and the engine reports *inconclusive* instead of picking one
([`docs/DEW_INVESTIGATION.md`](docs/DEW_INVESTIGATION.md)). Further evidence:

- the kij study: [`docs/investigations/kij_study.md`](docs/investigations/kij_study.md);
- a pure-component check against reference equations of state:
  [`docs/PURE_COMPONENT_SATURATION.md`](docs/PURE_COMPONENT_SATURATION.md);
- the equations and where each is implemented:
  [`docs/EQUATIONS.md`](docs/EQUATIONS.md).

### Reservoir oil

Three published laboratory reports, average error from the best oil to the
worst ([method and weak points](docs/RESERVOIR_OIL.md)):

![The Reservoir Oil page: calculated lines and measured points of a laboratory report](docs/images/reservoir_oil.png)

*A Core Laboratories report, bubble point matched. The volumes follow the
measurements; the gas in solution, Rs, is too high.*

| Quantity | Error, no tuning | Error, bubble point matched |
|---|---|---|
| Bubble-point pressure | 8.1 to 10.2 % | matched |
| Volume below the bubble point | 2.3 to 2.4 % | 0.2 to 0.3 % |
| Oil density | 0.9 to 1.7 % | 0.9 to 1.9 % |
| Bo, differential test | 4.3 to 5.1 % | 3.4 to 4.3 % |
| Rs, differential test | 16.2 to 33.8 % | 12.7 to 29.1 % |
| Bo, separator test | 0.2 to 2.1 % | 0.6 to 2.5 % |
| Gas/oil ratio, separator test | 0.6 to 3.0 % | 0.9 to 3.1 % |

[Thirteen more published oils](docs/investigations/thirteen_oils_study.md) were then
calculated without changing anything: the untuned bubble point has an average error
of 6.0 % and is usually too low. With it matched, volumes below it are within 1.3 %
and densities within 2.9 % on average. Rs in the differential test is the weak point,
and none of the sixteen is a heavy oil.

## Known limits

- **One source in the protected validation record.** Its states all come from
  May et al. (2015). Other laboratories are compared in separate studies: the
  gas pairs below, and
  [three more hydrocarbon data sets](docs/investigations/independent_vle_check.md)
  (methane + ethane down to 126 K, 3.09 %; propane + n-butane, 0.76 %; propane +
  isobutane, 0.40 %; average bubble-pressure errors at kij = 0).
- **Dew pressures** are often not unique in PR near the maximum vapour
  composition. The app then reports none, by design.
- **Eight components.** Methane, ethane and propane; optionally isobutane and
  n-butane (sidebar, *More components: butanes*) and CO2, N2 and H2S (*More
  components: CO2, N2, H2S*). Bubble pressures of methane + butane are less
  accurate, and mixtures of a butane with ethane have not been compared with data.
- **CO2, N2 and H2S pairs use a fitted or a predicted kij.** Eight of the 18
  pairs use a kij fitted to published measurements, because it was better on data
  left out of the fit; the others use the predicted PPR78 kij, which changes with
  temperature. On 1521 measured two-component bubble pressures, each tested with
  its own paper left out of the fit, the error is 4.5 % on average (median
  2.4 %), against 5.1 % for PPR78 alone; on 234 three-component states it is
  4.0 %, against 6.2 %. 18 of the 1521 have no converged answer, nearly all
  because the model's own critical point comes first
  ([`docs/investigations/fitted_kij_study.md`](docs/investigations/fitted_kij_study.md)).
  Mixtures with CO2 are refused below 216.6 K, where solid CO2 can form.
- **Near a critical point**, the stability test can wrongly call a state
  stable. Treat near-critical classifications with caution.
- **The first phase envelope of a case is slow** (the page states the expected
  time). The curve itself is shown first, while the rest is still running.
  Running the same case again is answered from a cache.
- The extended envelope can stop early. When it does, it shows the engine's
  reason and the envelope is not called closed.

## Development

```bash
uv sync
```

```bash
uv run ruff check . && uv run ruff format --check .
```

```bash
uv run mypy
```

```bash
uv run pytest -q -n auto
```

CI ([`.github/workflows/quality.yml`](.github/workflows/quality.yml)) runs
the lockfile check, Ruff, formatting, mypy, the full test suite, a
real-browser test and a Streamlit health check on every push. It never
deploys. The scientific engine (`src/pvt_phase_simulator/`), the property data
(`data/`), the validation record (`docs/validation/`) and the golden master
(`tests/golden_master/`) change only with the owner's explicit approval
([`docs/ENGINE_CHANGE_PROPOSALS.md`](docs/ENGINE_CHANGE_PROPOSALS.md)).

Package layout:

```text
src/pvt_phase_simulator/        # scientific engine (frozen)
  eos/                          # PR roots, mixing, fugacity, stability, flash,
                                # saturation, envelope, criticality
src/pvt_phase_simulator_ui/     # Streamlit app
src/pvt_phase_simulator_validation/  # validation framework and reports
streamlit_app.py                # app entry point
tests/                          # tests, including the golden master
tools/                          # generators, studies, smoke checks
docs/                           # documentation (see docs/README.md)
```

All engine APIs take SI units (K, Pa, mol). The app converts field units only
at its inputs and outputs.
