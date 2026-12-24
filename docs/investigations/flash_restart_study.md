# Restarting a failed flash (proposal P13)

Written by `tools/run_flash_restart_study.py` from
[`flash_restart_study.csv`](flash_restart_study.csv). Do not edit by hand.

**Question.** The flash starts from Wilson K-values. For some unstable feeds
they give no two-phase root, and the flash used to stop there. Does starting
again from the stability result help, and are the new answers right?

**Method.** 4000 random mixtures of two to four of the eight components,
150-380 K and 0.2-30 MPa, with the app's kij. Each split is checked with a
second Peng-Robinson program that shares no code with the engine: equal
fugacities, and a search for a third phase that would be more stable.

| Outcome | States |
|---|---:|
| Single phase | 2903 |
| Split from the ordinary start (unchanged by P13) | 949 |
| Ordinary start failed, restart gave a split | 126 |
| No answer: a split was found, but a third phase is more stable | 15 |
| No answer: no two-phase root, also after the restart | 6 |
| No answer: iteration limit (no restart is tried) | 1 |

**Result.** 126 of the 147 flashes that failed for want
of a root now give a split. In the second program the logarithms of the two
phases' fugacities differ by at most 9.9e-09 in all of them.

**Limits.**

- In 2 of the 126 restarted splits the second program
  finds a third phase that the engine's check misses. 19 of the
  949 ordinary splits have one too; those are not checked at all. Of
  these 21 states 21 contain H2S,
  and the warmest is at 191.3 K. The engine has no three-phase flash.
- The single-phase verdicts are not checked here (see P12).
- The flash looks for one liquid and one vapour, so it cannot report two
  liquids where a vapour root also exists.
- This tests the solver against its own model, not the model against
  measurements.
