# Reservoir oil: C7+, densities and laboratory tests

The engine of OpenPhase knows eight pure components. A real reservoir oil also
holds hundreds of heavy molecules, reported together as **C7+**. The package
`pvt_phase_simulator_oil` and the app's **Reservoir Oil** page describe such an oil
and calculate three laboratory tests. Nothing in the validated engine was changed.

## How close it is

Three published laboratory reports, every typed value compared, 12 heavy groups.
Each cell is the average error size, from the best oil to the worst.

| Quantity | Error, no tuning | Error, bubble point matched |
|---|---|---|
| Bubble-point pressure | 8.1 to 10.2 % | matched |
| Volume above the bubble point | 0.6 to 0.9 % | 0.2 % |
| Volume below the bubble point | 2.3 to 2.4 % | 0.2 to 0.3 % |
| Oil density | 0.9 to 1.7 % | 0.9 to 1.9 % |
| Bo, differential test | 4.3 to 5.1 % | 3.4 to 4.3 % |
| Rs, differential test | 16.2 to 33.8 % | 12.7 to 29.1 % |
| Bo, separator test | 0.2 to 2.1 % | 0.6 to 2.5 % |
| Gas/oil ratio, separator test | 0.6 to 3.0 % | 0.9 to 3.1 % |

"No tuning" uses only constants printed in the book below. "Matched" changes one
number so that the bubble point equals the measured one; the rest is still a
prediction. All results: [the comparison](investigations/reservoir_oil_study.md).

### A test on thirteen oils it had not seen

After the method was finished, thirteen more oils were typed from Jaubert, Avaullee
and Souvay (2002) and calculated without changing anything
([all results](investigations/thirteen_oils_study.md)):

| Quantity | Thirteen new oils |
|---|---|
| Bubble point, no tuning | 6.0 % average error, 5.7 % too low on average, 13.5 % at worst |
| Bubble point, average kij of the three reports above | 5.0 % average error, 11.7 % at worst |
| Volume below the bubble point, matched | 0.0 to 1.3 % |
| Oil density, matched | 1.0 to 2.9 % |
| Rs, differential test, matched | 5.3 to 27.7 % |

Three compositions have printing errors in the paper. They are corrected openly:
the data file keeps the printed value, the value used, and the reason.

## What is weak, and why

- **The untuned bubble point is usually too low**, on 14 of the 16 oils. One number
  fixes it, the kij of methane with the heavy groups, but its value does not carry
  over to other oils. It looked as if it did: among the three reports, with the
  average of the other two oils, each oil's bubble point is within 2 % of the
  measured one. The thirteen new oils need values from -0.005 to 0.065, and with the
  average of the first three their error only falls from 6.0 to 5.0 %. So the app
  uses no general value, and a measured bubble point is needed for a good answer.
- **One kij does not follow the temperature.** Two of the new oils were measured at
  four temperatures. Matched at reservoir temperature, their bubble points near
  300 K come out 8 and 12 % too low.
- **Rs in the differential test is unreliable.** It is too high in both reports
  above. In the new oils the gas dissolved at the bubble point is between 8.9 % too
  low and 19.6 % too high. Part of this is how the last step, from the lowest
  pressure to atmospheric, is made. In one step (the textbook definition, used here)
  more gas forms than when it is bled off slowly. The reports do not say which was
  done, and neither choice suits all the oils.
- **The Core Laboratories report disagrees with itself.** Its differential test
  leaves an oil that is denser than the separator's tank oil, but whose molar mass,
  worked out from the report's own numbers, is smaller. Both cannot be right. The
  separator test agrees with this model and the differential gas volume does not.
  The errors are shown as they are, without correction.
- **Fewer groups look better, for the wrong reason.** With 3 heavy groups the
  differential test comes closer to the reports, and the separator test moves away.
  With 12 groups the bubble point is within 0.3 % of using every carbon number
  separately, so the 12-group errors are the model's own. The default is 12, as the
  book recommends for a comparison with laboratory data.

## The method

Everything is from K. S. Pedersen, P. L. Christensen and J. A. Shaikh, *Phase
Behavior of Petroleum Reservoir Fluids*, 3rd ed., CRC Press, 2024,
doi:10.1201/9780429457418, read through the AUB Libraries.

1. **Split C7+** into carbon numbers up to C80. Amounts fall by a constant factor
   and density rises with the logarithm of the carbon number, so that the measured
   amount, molar mass and density are kept exactly (chapter 5).
2. **Critical temperature, critical pressure and acentric factor** of every cut from
   its molar mass and density (equations 5.1 to 5.3, Peng–Robinson coefficients of
   Table 5.3).
3. **Group** the cuts into parts of about equal weight (equations 5.29 to 5.31).
4. **Density**: a Péneloux volume shift. For heavy groups it makes the density at
   15 °C and 1 atm equal to the measured one. It never changes the phase split.
5. **kij**: N2, CO2 and H2S pairs from the book; zero between hydrocarbons, apart
   from the one number that can be matched.

The book's own characterised oils (Tables 7.5 and 7.11, seven heavy groups) are
reproduced: critical temperatures within 0.15 °C, critical pressures and acentric
factors to the printed digits, and volume shifts within 0.05 cm³/mol.

Where the book disagrees with itself:

- equation 5.6 is printed with the opposite sign of the shifts in its own tables;
  the tables are followed;
- Table 4.2 prints other kij values for N2–CO2 and CO2–C7+ than the worked oils do.
  The worked oils are followed. The choice moves the bubble point by less than
  0.5 %;
- one volume in Table 3.5 (0.9765 at 351.4 bar) is larger than the one at the next
  lower pressure, which is impossible for a liquid. It is left out and named in the
  data file.

## A separate solver

The equation of state is the engine's: the tests take each calculated bubble point
and let the engine itself confirm equal fugacities for every component, and they
compare flashes of a shorter oil. A separate solver was needed for two reasons:

- the engine is written for a few components and becomes slow with 13 or more;
- the engine tells liquid from vapour by the compressibility factor Z. In a heavy
  oil the liquid can have the *larger* Z, and the engine's bubble search then
  rejects the right answer. This solver uses mass density.

A stability check, flash or bubble point that does not converge is reported with
its reason. A gas condensate (dew point instead of bubble point) is refused.

## Limits

- Black oils only. No gas condensate tests, water, wax, asphaltenes or viscosity.
- Sixteen oils. None of them is a heavy oil, and none has much CO2 (at most 3.6 %)
  or H2S (at most 2.3 %).
- Two liquid phases are not looked for.
- For learning and comparison, not for field decisions.

## Data

The measured numbers are in `src/pvt_phase_simulator_oil/data/reference_oils.json`,
typed from:

- W. D. McCain Jr., *Properties of Petroleum Fluids*, 3rd ed., PennWell, 2017,
  Table 11-1 (a Core Laboratories report);
- Pedersen, Christensen and Shaikh (2024), Tables 3.5, 3.6, 3.13, 3.22 and 3.23.

The thirteen oils are in `docs/investigations/jaubert2002_oils.json`, typed from
J.-N. Jaubert, L. Avaullee and J.-F. Souvay, *J. Pet. Sci. Eng.* 34 (2002) 65–107,
doi:10.1016/S0920-4105(02)00153-5, read through the AUB Libraries.

To repeat the comparisons:

```bash
uv run python -m tools.run_reservoir_oil_study
uv run python -m tools.run_thirteen_oils_study
```
