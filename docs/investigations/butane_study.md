# Butane study: kij and the dew question with the Table 5 constants

Written by `tools/run_butane_study.py`; every number comes from the CSV and JSON files next to this page. Data: May et al. (2015), 17 methane + isobutane and 19 methane + n-butane states. This replaces the provisional butane section of `kij_study.md`.

**A fitted kij is calibration on this one source, not validation.** kij = 0 stays the default and the validation reference. Nothing here changes the engine, the record or the app.

## kij fitted to bubble pressure

| System | Fitted kij | Bootstrap 95 % | States in the fit | AARD at kij = 0 | AARD at the fitted kij |
|---|---:|---:|---:|---:|---:|
| methane + isobutane | +0.0120 | +0.0090 to +0.0160 | 17 | 3.42 % | 1.14 % |
| methane + n-butane | +0.0098 | +0.0090 to +0.0100 | 17 | 3.50 % | 0.98 % |

The fit uses only states that converge at every kij tried. For methane + n-butane that leaves out 008 and 015, so the AARD above is too favourable. The next table keeps every state.

### Every state, none left out

| System | kij | Converged | AARD | Worst error | Worst state |
|---|---:|---:|---:|---:|---|
| methane + isobutane | 0 | 17 of 17 | 3.42 % | -7.59 % | 007 |
| methane + isobutane | +0.0120 | 17 of 17 | 1.14 % | -2.86 % | 007 |
| methane + n-butane | 0 | 19 of 19 | 3.55 % | -7.76 % | 010 |
| methane + n-butane | +0.0100 | 19 of 19 | 1.56 % | +6.66 % | 008 |

A single kij does not fix everything: compare the worst errors. At the highest methane + n-butane pressures PR is already too high at kij = 0, and a positive kij raises it further.

### Leave one isotherm out: methane + isobutane

| Held-out isotherm (K) | States | In fixed set | Scored | Training n | kij fitted without it | Held-out AARD at kij = 0 | at that kij |
|---|---:|---:|---:|---:|---:|---:|---:|
| 203.25 | 1 | 1 | 1 | 16 | +0.0120 | 1.51 % | 1.27 % |
| 213.39 | 1 | 1 | 1 | 16 | +0.0120 | 2.15 % | 1.24 % |
| 223.49 | 1 | 1 | 1 | 16 | +0.0120 | 2.69 % | 0.94 % |
| 233.57 | 1 | 1 | 1 | 16 | +0.0120 | 3.00 % | 0.68 % |
| 243.58–243.61 | 10 | 10 | 10 | 7 | +0.0100 | 3.57 % | 1.35 % |
| 253.60 | 1 | 1 | 1 | 16 | +0.0110 | 4.07 % | 0.96 % |
| 263.56 | 1 | 1 | 1 | 16 | +0.0110 | 4.44 % | 1.53 % |
| 273.47 | 1 | 1 | 1 | 16 | +0.0110 | 4.57 % | 1.88 % |

### Leave one isotherm out: methane + n-butane

| Held-out isotherm (K) | States | In fixed set | Scored | Training n | kij fitted without it | Held-out AARD at kij = 0 | at that kij |
|---|---:|---:|---:|---:|---:|---:|---:|
| 203.25 | 1 | 1 | 1 | 16 | +0.0100 | 2.91 % | 0.67 % |
| 213.36 | 1 | 1 | 1 | 16 | +0.0100 | 3.60 % | 0.35 % |
| 223.44 | 1 | 1 | 1 | 16 | +0.0100 | 3.74 % | 0.28 % |
| 233.49–233.50 | 2 | 2 | 2 | 15 | +0.0100 | 3.92 % | 0.08 % |
| 243.52–244.53 | 11 | 9 | 11 | 8 | +0.0100 | 3.48 % | 2.44 % |
| 253.52 | 1 | 1 | 1 | 16 | +0.0100 | 3.50 % | 0.08 % |
| 263.48 | 1 | 1 | 1 | 16 | +0.0100 | 3.94 % | 0.60 % |
| 273.42 | 1 | 1 | 1 | 16 | +0.0100 | 3.70 % | 0.58 % |

## Dew: vapour composition at the measured pressure

The production solver gives no unique dew pressure for the butanes at kij = 0. The table asks the well-posed question instead: at the measured pressure, how far is PR's vapour composition from the measured one, in units of the stated uncertainty U? A measured vapour richer in methane than PR's maximum on that isotherm has no PR dew pressure at all.

| System | kij | Dew states | Unique dew pressure | Assessable | Within 1 U | Within 2 U | Measured y above PR's maximum |
|---|---:|---:|---:|---:|---:|---:|---:|
| methane + isobutane | 0 | 17 | 0 | 17 | 12 | 15 | 0 |
| methane + isobutane | +0.0120 | 17 | 0 | 17 | 11 | 15 | 0 |
| methane + n-butane | 0 | 19 | 0 | 19 | 16 | 18 | 2 |
| methane + n-butane | +0.0098 | 19 | 0 | 19 | 16 | 18 | 2 |

At kij = 0 the measured vapour lies above PR's maximum at 2 states (`may2015_ch4_nc4_007`, `may2015_ch4_nc4_016`). They are exactly the states for which the solver found no dew pressure: on PR's isotherm there is none to find. The other states have more than one PR dew pressure.
