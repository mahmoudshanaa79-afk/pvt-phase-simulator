"""Random flashes, checked with separate equations (engine proposal P13).

Usage::

    uv run python tools/run_flash_restart_study.py            # calculate and write
    uv run python tools/run_flash_restart_study.py --render   # report only

The states are random mixtures of two to four of the app's eight components,
150-380 K and 0.2-30 MPa, inside the limits of the app. Every split is checked
with the small Peng-Robinson model below, which shares no code with the engine:
equal fugacities, and a tangent-plane test from many starts for a third phase.
Only the component properties and the kij values come from the project.
"""

from __future__ import annotations

import argparse
import csv
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from pvt_phase_simulator.eos.flash import (
    FLASH_SPLIT_NOT_STABLE,
    STABILITY_RESTART_USED,
    calculate_two_phase_flash,
)
from pvt_phase_simulator.eos.mixing_rules import resolve_binary_interactions
from pvt_phase_simulator_ui.adapters import (
    ALL_COMPONENT_NAMES,
    validate_scientific_inputs,
)

ROOT = Path(__file__).resolve().parents[1]
RESULTS = Path("docs/investigations/flash_restart_study.csv")
REPORT = Path("docs/investigations/flash_restart_study.md")
COLUMNS = (
    "feed_mol_percent",
    "temperature_k",
    "pressure_mpa",
    "outcome",
    "reason",
    "vapour_fraction",
    "fugacity_difference",
    "lowest_tpd",
)
SEEDS, STATES_PER_SEED = range(1, 6), 800
CARBON_DIOXIDE = ALL_COMPONENT_NAMES.index("Carbon dioxide")
HYDROGEN_SULFIDE = ALL_COMPONENT_NAMES.index("Hydrogen sulfide")
#: A tangent-plane distance below this means another phase is more stable.
THIRD_PHASE = -1e-7
GAS_CONSTANT = 8.31446261815324
ROOT2 = 2.0**0.5

State = tuple[tuple[float, ...], float, float]


def sample(seed: int, count: int = STATES_PER_SEED) -> list[State]:
    """Random states that the app accepts, rounded as a user would type them."""

    random = np.random.default_rng(seed)
    found: list[State] = []
    while len(found) < count:
        size = int(random.integers(2, 5))
        chosen = sorted(random.choice(8, size, replace=False).tolist())
        fractions = random.dirichlet(np.ones(size))
        temperature = float(random.uniform(150, 380))
        pressure = float(np.exp(random.uniform(np.log(0.2), np.log(30))))
        if fractions.min() < 0.01 or (CARBON_DIOXIDE in chosen and temperature < 216.7):
            continue
        feed = [0.0] * 8
        for index, fraction in zip(chosen, fractions, strict=True):
            feed[index] = round(100 * float(fraction), 1)
        feed[chosen[-1]] = round(feed[chosen[-1]] + 100 - sum(feed), 1)
        found.append((tuple(feed), round(temperature, 1), round(pressure, 2)))
    return found


class SeparatePengRobinson:
    """Peng-Robinson fugacities at one temperature and pressure."""

    def __init__(self, components: Sequence, kij: np.ndarray, t: float, p: float):  # type: ignore[type-arg]
        tc = np.array([item.critical_temperature_k for item in components])
        pc = np.array([item.critical_pressure_pa for item in components])
        omega = np.array([item.acentric_factor for item in components])
        kappa = 0.37464 + 1.54226 * omega - 0.26992 * omega**2
        alpha = (1 + kappa * (1 - np.sqrt(t / tc))) ** 2
        a = 0.45724 * (GAS_CONSTANT * tc) ** 2 / pc * alpha
        self.b = 0.07780 * tc / pc * p / t
        self.a = np.sqrt(np.outer(a, a)) * (1 - kij) * p / (GAS_CONSTANT * t) ** 2
        self.wilson = np.log(pc / p) + 5.373 * (1 + omega) * (1 - tc / t)

    def log_phi(self, weights: np.ndarray) -> np.ndarray:
        """Values on the root with the lowest Gibbs energy."""

        x = weights / weights.sum()
        a, b = x @ self.a @ x, x @ self.b
        roots = np.roots([1, b - 1, a - 3 * b * b - 2 * b, b**3 + b * b - a * b])
        real = roots[abs(roots.imag) < 1e-9].real
        real = real[real > b]
        values = []
        for z in (real.min(), real.max()):
            logarithm = np.log((z + (1 + ROOT2) * b) / (z + (1 - ROOT2) * b))
            spread = 2 * (self.a @ x) / a - self.b / b
            values.append(
                self.b / b * (z - 1)
                - np.log(z - b)
                - a / (2 * ROOT2 * b) * spread * logarithm
            )
        return np.asarray(min(values, key=lambda item: float(x @ item)))

    def lowest_tpd(self, x: np.ndarray) -> float:
        """Lowest tangent-plane distance of any other phase that was found."""

        size = len(x)
        plane = np.log(x) + self.log_phi(x)
        starts = [
            x * np.exp(power * self.wilson) for power in (1.0, -1.0, 1 / 3, -1 / 3)
        ]
        for index in range(size):
            rich = np.full(size, 0.02 / (size - 1))
            rich[index] = 0.98
            starts += [rich, 0.5 * x + 0.5 * np.eye(size)[index]]
        lowest = 0.0
        for weights in starts:
            for _ in range(1500):
                updated = np.exp(plane - self.log_phi(weights))
                change = abs(np.log(updated / weights)).max()
                weights = updated
                if change < 1e-10:
                    break
            if abs(np.log(weights / weights.sum() / x)).max() > 1e-3:
                bracket = np.log(weights) + self.log_phi(weights) - plane - 1
                lowest = min(lowest, float(1 + weights @ bracket))
        return lowest


def solve(state: State) -> dict[str, str]:
    """One flash as the app runs it, with the separate check of its split."""

    feed, temperature, pressure = state
    inputs = validate_scientific_inputs(feed, temperature, pressure)
    result = calculate_two_phase_flash(
        inputs.mixture(),
        inputs.temperature_k,
        inputs.pressure_pa,
        inputs.binary_interactions(),
    )
    codes = [item.code for item in result.diagnostics]
    row = dict.fromkeys(COLUMNS, "")
    row["feed_mol_percent"] = " ".join(f"{value:g}" for value in feed)
    row["temperature_k"], row["pressure_mpa"] = f"{temperature:g}", f"{pressure:g}"
    if result.phase_state.value == "single_phase":
        row["outcome"] = "single phase"
        return row
    if result.phase_state.value != "two_phase":
        failures = [code for code in codes if code.startswith("FLASH_")]
        third = FLASH_SPLIT_NOT_STABLE in failures
        row["outcome"] = "no answer"
        row["reason"] = FLASH_SPLIT_NOT_STABLE if third else failures[-1]
        return row
    restarted = STABILITY_RESTART_USED in codes
    row["outcome"] = "split after a restart" if restarted else "split"
    assert result.liquid_phase is not None and result.vapor_phase is not None
    liquid, vapour, components = [], [], []
    for item, x, y in zip(
        result.feed_mixture.components,
        result.liquid_phase.composition,
        result.vapor_phase.composition,
        strict=True,
    ):
        if item.mole_fraction > 0.0:
            components.append(item.component)
            liquid.append(x)
            vapour.append(y)
    names = [item.name for item in components]
    kij = np.zeros((len(names), len(names)))
    table = resolve_binary_interactions(
        inputs.binary_interactions(), inputs.temperature_k
    )
    for pair, value in (table or {}).items():
        first, second = tuple(pair)
        if first in names and second in names:
            i, j = names.index(first), names.index(second)
            kij[i, j] = kij[j, i] = value
    model = SeparatePengRobinson(
        components, kij, inputs.temperature_k, inputs.pressure_pa
    )
    x, y = np.array(liquid), np.array(vapour)
    difference = np.log(x) + model.log_phi(x) - np.log(y) - model.log_phi(y)
    row["vapour_fraction"] = f"{result.vapor_fraction:.6f}"
    row["fugacity_difference"] = f"{abs(difference).max():.1e}"
    row["lowest_tpd"] = f"{min(model.lowest_tpd(x), model.lowest_tpd(y)):.1e}"
    return row


def read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def has_third_phase(row: dict[str, str]) -> bool:
    return bool(row["lowest_tpd"]) and float(row["lowest_tpd"]) < THIRD_PHASE


def counts(rows: Sequence[dict[str, str]]) -> dict[str, float]:
    """Every number that the report and the documents quote."""

    def of(outcome: str) -> list[dict[str, str]]:
        return [row for row in rows if row["outcome"] == outcome]

    ordinary, restarted, none = (
        of("split"),
        of("split after a restart"),
        of("no answer"),
    )
    reasons = [row["reason"] for row in none]
    wrong = [row for row in ordinary + restarted if has_third_phase(row)]
    return {
        "states": len(rows),
        "single": len(of("single phase")),
        "ordinary": len(ordinary),
        "restarted": len(restarted),
        "no_answer": len(none),
        "failed_before": len(restarted)
        + sum(reason != "FLASH_MAXIMUM_ITERATIONS" for reason in reasons),
        "rejected": reasons.count(FLASH_SPLIT_NOT_STABLE),
        "no_root": reasons.count("FLASH_NO_RR_ROOT"),
        "iterations": reasons.count("FLASH_MAXIMUM_ITERATIONS"),
        "ordinary_wrong": sum(map(has_third_phase, ordinary)),
        "restarted_wrong": sum(map(has_third_phase, restarted)),
        "wrong_with_h2s": sum(
            row["feed_mol_percent"].split()[HYDROGEN_SULFIDE] != "0" for row in wrong
        ),
        "warmest_wrong": max(float(row["temperature_k"]) for row in wrong),
    }


def render(rows: Sequence[dict[str, str]]) -> str:
    n = counts(rows)
    wrong = n["ordinary_wrong"] + n["restarted_wrong"]
    worst = max(
        float(row["fugacity_difference"])
        for row in rows
        if row["outcome"] == "split after a restart"
    )
    return f"""# Restarting a failed flash (proposal P13)

Written by `tools/run_flash_restart_study.py` from
[`flash_restart_study.csv`](flash_restart_study.csv). Do not edit by hand.

**Question.** The flash starts from Wilson K-values. For some unstable feeds
they give no two-phase root, and the flash used to stop there. Does starting
again from the stability result help, and are the new answers right?

**Method.** {n["states"]} random mixtures of two to four of the eight components,
150-380 K and 0.2-30 MPa, with the app's kij. Each split is checked with a
second Peng-Robinson program that shares no code with the engine: equal
fugacities, and a search for a third phase that would be more stable.

| Outcome | States |
|---|---:|
| Single phase | {n["single"]} |
| Split from the ordinary start (unchanged by P13) | {n["ordinary"]} |
| Ordinary start failed, restart gave a split | {n["restarted"]} |
| No answer: a split was found, but a third phase is more stable | {n["rejected"]} |
| No answer: no two-phase root, also after the restart | {n["no_root"]} |
| No answer: iteration limit (no restart is tried) | {n["iterations"]} |

**Result.** {n["restarted"]} of the {n["failed_before"]} flashes that failed for want
of a root now give a split. In the second program the logarithms of the two
phases' fugacities differ by at most {worst:.1e} in all of them.

**Limits.**

- In {n["restarted_wrong"]} of the {n["restarted"]} restarted splits the second program
  finds a third phase that the engine's check misses. {n["ordinary_wrong"]} of the
  {n["ordinary"]} ordinary splits have one too; those are not checked at all. Of
  these {wrong} states {n["wrong_with_h2s"]} contain H2S,
  and the warmest is at {n["warmest_wrong"]} K. The engine has no three-phase flash.
- The single-phase verdicts are not checked here (see P12).
- The flash looks for one liquid and one vapour, so it cannot report two
  liquids where a vapour root also exists.
- This tests the solver against its own model, not the model against
  measurements.
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render", action="store_true")
    parser.add_argument("--workers", type=int, default=5)
    arguments = parser.parse_args()
    if not arguments.render:
        states = [state for seed in SEEDS for state in sample(seed)]
        with ProcessPoolExecutor(arguments.workers) as pool:
            rows = list(pool.map(solve, states, chunksize=20))
        with (ROOT / RESULTS).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, COLUMNS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    report = render(read(ROOT / RESULTS))
    (ROOT / REPORT).write_text(report, encoding="utf-8", newline="\n")
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
