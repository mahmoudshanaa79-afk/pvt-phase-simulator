"""Fit kij of the CO2, N2 and H2S pairs, and test it on data it has not seen.

Read-only with respect to the engine and ``data/``. The measurements are the 801
two-component bubble pressures of ``tools.run_gas_study`` plus those typed from
the papers in ``gas_vle_library_manifest.json``, and the three-component states
of the same papers, which are never used in a fit.

The rule, in ``choose``: a pair takes one constant kij, fitted to its states from
200 K up, when that constant is at least 10 % more accurate than PPR78 at
temperatures left out of the fit. Otherwise it keeps PPR78. A trial kij at which
a state cannot be solved counts as a 25 % error, so a fit cannot win by dropping
the hard states.

The whole rule, choice included, is repeated with every paper left out in turn
and with every temperature left out in turn; the errors quoted are for the part
left out. The fit uses ``tools.fast_bubble``; every reported pressure comes from
the production bubble solver.

    python -m tools.run_fitted_kij_study --fit          # print the fitted values
    python -m tools.run_fitted_kij_study --solve        # solve and report
    python -m tools.run_fitted_kij_study --render-only  # report only
"""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from functools import cached_property
from itertools import combinations
from pathlib import Path
from statistics import fmean, median
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray

from pvt_phase_simulator.component_database import get_component
from pvt_phase_simulator.eos.fitted_kij import (
    FITTED_KIJ,
    HANDOVER_TEMPERATURES_K,
    fitted_weight,
)
from pvt_phase_simulator.eos.predictive_kij import calculate_ppr78_kij
from pvt_phase_simulator.eos.saturation_pressure import (
    SaturationKind,
    SaturationStatus,
    calculate_saturation_pressure,
)
from pvt_phase_simulator.fluid_models import FluidMixture, MixtureComponent
from tools import run_gas_study
from tools.fast_bubble import bubble_pressures_kpa
from tools.run_gas_study import FOLDER, GASES, LABELS, ORDER, read, write

LIBRARY_POINTS: Final = FOLDER / "gas_vle_library_points.csv"
THREE_POINTS: Final = FOLDER / "gas_vle_three_component_points.csv"
MANIFEST: Final = FOLDER / "gas_vle_library_manifest.json"
RESULTS: Final = FOLDER / "fitted_kij_study.csv"
THREE_RESULTS: Final = FOLDER / "fitted_kij_study_three_components.csv"
REPORT: Final = FOLDER / "fitted_kij_study.md"

#: PPR78; the rule with this state's paper, then its temperature, left out of
#: the fit; and the rule with all data, which is what the engine holds.
CHOICES: Final = ("ppr78", "unseen_paper", "unseen_temperature", "engine")
THREE_CHOICES: Final = ("ppr78", "unseen_paper", "engine")
NAMES: Final = {
    "ppr78": "PPR78, nothing fitted",
    "unseen_paper": "New rule, this paper left out of the fit",
    "unseen_temperature": "New rule, this temperature left out of the fit",
    "engine": "New rule as shipped (fitted to these data)",
}

FIT_MINIMUM_TEMPERATURE_K: Final = HANDOVER_TEMPERATURES_K[1]
#: States closer than this in temperature are left out together.
TEMPERATURE_GAP_K: Final = 8.0
MINIMUM_TEMPERATURE_GROUPS: Final = 3
MINIMUM_FIT_STATES: Final = 5
REQUIRED_RATIO: Final = 0.9
ERROR_LIMIT: Final = 0.25
COARSE_KIJ: Final = np.round(np.arange(-0.10, 0.3001, 0.02), 3)
FINE_KIJ: Final = np.round(np.arange(-0.10, 0.3001, 0.001), 3)

type Index = NDArray[np.intp]


def two_component_points(root: Path = Path()) -> list[dict[str, str]]:
    return read(root / run_gas_study.POINTS) + read(root / LIBRARY_POINTS)


def _ppr78(first: str, second: str, temperature_k: float) -> float:
    return calculate_ppr78_kij(
        get_component(first), get_component(second), temperature_k
    )


# --- the rule -------------------------------------------------------------------


@dataclass(frozen=True)
class Rule:
    """The fit and the choice between the fit and PPR78, on any set of states."""

    points: tuple[Mapping[str, str], ...]

    @cached_property
    def temperature(self) -> NDArray[np.float64]:
        return np.array([float(p["temperature_k"]) for p in self.points])

    @cached_property
    def pair(self) -> list[tuple[str, str]]:
        return [(p["component_1"], p["component_2"]) for p in self.points]

    @cached_property
    def predicted(self) -> NDArray[np.float64]:
        return np.array(
            [
                _ppr78(*pair, t)
                for pair, t in zip(self.pair, self.temperature, strict=True)
            ]
        )

    @cached_property
    def loss(self) -> NDArray[np.float64]:
        """Relative error of every state (row) at every ``FINE_KIJ`` (column)."""

        count, trials = len(self.points), len(COARSE_KIJ)
        pressure = bubble_pressures_kpa(
            self.points,
            np.repeat(np.arange(count), trials),
            np.tile(COARSE_KIJ, count),
        ).reshape(count, trials)
        measured = np.array([float(p["pressure_kpa"]) for p in self.points])
        loss = np.full((count, len(FINE_KIJ)), ERROR_LIMIT)
        for row, values in enumerate(pressure):
            solved = np.isfinite(values)
            if solved.sum() < 4:
                continue
            fine = np.exp(
                np.interp(
                    FINE_KIJ,
                    COARSE_KIJ[solved],
                    np.log(values[solved]),
                    left=np.nan,
                    right=np.nan,
                )
            )
            error = np.abs(fine / measured[row] - 1.0)
            loss[row] = np.where(
                np.isfinite(error), np.minimum(error, ERROR_LIMIT), ERROR_LIMIT
            )
        return loss

    @cached_property
    def predicted_loss(self) -> NDArray[np.float64]:
        return np.array(
            [
                np.interp(kij, FINE_KIJ, row)
                for kij, row in zip(self.predicted, self.loss, strict=True)
            ]
        )

    def warm(self, index: Index) -> Index:
        return index[self.temperature[index] >= FIT_MINIMUM_TEMPERATURE_K]

    def temperature_groups(self, index: Index) -> NDArray[np.intp]:
        """Group number of every state: a gap above 8 K starts a new group."""

        values = np.unique(self.temperature[index])
        steps = np.concatenate(([0], np.diff(values) > TEMPERATURE_GAP_K))
        numbers = np.cumsum(steps)
        return numbers[np.searchsorted(values, self.temperature[index])]

    def _best_column(self, index: Index) -> int:
        return int(np.argmin(self.loss[index].mean(axis=0)))

    def compare(self, index: Index) -> tuple[float, float] | None:
        """Error at left-out temperatures, PPR78 then fit; None if too few data."""

        states = self.warm(index)
        groups = self.temperature_groups(states)
        if len(states) < MINIMUM_FIT_STATES:
            return None
        if len(set(groups.tolist())) < MINIMUM_TEMPERATURE_GROUPS:
            return None
        fitted = np.empty(len(states))
        for group in set(groups.tolist()):
            out = groups == group
            fitted[out] = self.loss[states[out], self._best_column(states[~out])]
        return float(self.predicted_loss[states].mean()), float(fitted.mean())

    def choose(self, index: Index) -> float | None:
        """The fitted constant for a pair, or None to keep PPR78."""

        errors = self.compare(index)
        if errors is None or errors[1] >= REQUIRED_RATIO * errors[0]:
            return None
        return float(FINE_KIJ[self._best_column(self.warm(index))])

    def states_of(self, pair: tuple[str, str]) -> Index:
        return np.array([n for n, own in enumerate(self.pair) if own == pair], np.intp)

    def pairs(self) -> list[tuple[str, str]]:
        return sorted(
            set(self.pair), key=lambda p: (ORDER.index(p[0]), ORDER.index(p[1]))
        )


def blend(constant: float | None, predicted: float, temperature_k: float) -> float:
    if constant is None:
        return predicted
    weight = fitted_weight(temperature_k)
    return weight * constant + (1.0 - weight) * predicted


def fitted_values(rule: Rule) -> dict[tuple[str, str], float]:
    """The constants the rule keeps when it sees all the data."""

    values = {pair: rule.choose(rule.states_of(pair)) for pair in rule.pairs()}
    return {pair: value for pair, value in values.items() if value is not None}


def engine_constant(first: str, second: str) -> float | None:
    names = frozenset((get_component(first).name, get_component(second).name))
    return FITTED_KIJ.get(names)


def fitted_pairs() -> list[tuple[str, str]]:
    """The pairs the engine holds a fitted value for, in component order."""

    return [
        (gas, other)
        for gas in GASES
        for other in ORDER[ORDER.index(gas) + 1 :]
        if engine_constant(gas, other) is not None
    ]


def fit_papers(points: Sequence[Mapping[str, str]], pair: tuple[str, str]) -> set[str]:
    """Papers with states the fitted value of ``pair`` was fitted to."""

    return {
        p["source_id"]
        for p in points
        if (p["component_1"], p["component_2"]) == pair
        and float(p["temperature_k"]) >= FIT_MINIMUM_TEMPERATURE_K
    }


def constants(rule: Rule) -> dict[str, list[float | None]]:
    """The constant each choice gives every two-component state."""

    count = len(rule.points)
    chosen: dict[str, list[float | None]] = {
        "ppr78": [None] * count,
        "unseen_paper": [None] * count,
        "unseen_temperature": [None] * count,
        "engine": [engine_constant(*pair) for pair in rule.pair],
    }
    for pair in rule.pairs():
        index = rule.states_of(pair)
        papers = np.array([rule.points[n]["source_id"] for n in index])
        for name, labels in (
            ("unseen_paper", papers),
            ("unseen_temperature", rule.temperature_groups(index)),
        ):
            for label in set(labels.tolist()):
                out = labels == label
                value = rule.choose(index[~out])
                for n in index[out]:
                    chosen[name][n] = value
    return chosen


# --- production solver ----------------------------------------------------------


def _solve(
    task: tuple[tuple[str, ...], tuple[float, ...], float, tuple[float, ...]],
) -> tuple[str, str, tuple[str, ...]]:
    """Status, pressure (kPa) and vapour of one state; kij in pair order."""

    ids, fractions, temperature, kij = task
    components = [get_component(name) for name in ids]
    mixture = FluidMixture(
        tuple(
            MixtureComponent(component, x)
            for component, x in zip(components, fractions, strict=True)
        )
    )
    interactions: dict[tuple[str, str], float] = {}
    for (first, second), value in zip(combinations(components, 2), kij, strict=True):
        interactions[(first.name, second.name)] = value
        interactions[(second.name, first.name)] = value
    result = calculate_saturation_pressure(
        mixture,
        temperature,
        SaturationKind.BUBBLE_POINT,
        binary_interactions=interactions,
    )
    if result.status is not SaturationStatus.CONVERGED or result.pressure_pa is None:
        return result.status.value, "", ("",) * len(ids)
    vapour = result.incipient_composition or ()
    return (
        result.status.value,
        f"{result.pressure_pa / 1e3:.6g}",
        tuple(f"{y:.5f}" for y in vapour) or ("",) * len(ids),
    )


def _row(
    point: Mapping[str, str],
    ids: tuple[str, ...],
    fractions: tuple[float, ...],
    choices: Mapping[str, tuple[float, ...]],
    solved: Mapping[Any, tuple[str, str, tuple[str, ...]]],
) -> dict[str, str]:
    row = {"point_id": point["point_id"]}
    temperature = float(point["temperature_k"])
    for name, kij in choices.items():
        status, pressure, vapour = solved[(ids, fractions, temperature, kij)]
        row[f"{name}_kij"] = " ".join(f"{value:.6f}" for value in kij)
        row[f"{name}_status"] = status
        row[f"{name}_kpa"] = pressure
        row[f"{name}_vapour"] = " ".join(vapour if len(ids) > 2 else vapour[:1])
    return row


def two_component_kij(rule: Rule) -> list[dict[str, tuple[float, ...]]]:
    chosen = constants(rule)
    return [
        {
            name: (
                round(
                    blend(chosen[name][n], rule.predicted[n], rule.temperature[n]), 6
                ),
            )
            for name in CHOICES
        }
        for n in range(len(rule.points))
    ]


def three_component_kij(
    rule: Rule, points: Sequence[Mapping[str, str]]
) -> list[dict[str, tuple[float, ...]]]:
    """kij of the three pairs; no three-component state is ever in a fit."""

    cache: dict[tuple[str, str, str], float | None] = {}

    def unseen(first: str, second: str, paper: str) -> float | None:
        key = (first, second, paper)
        if key not in cache:
            index = rule.states_of((first, second))
            keep = np.array(
                [n for n in index if rule.points[n]["source_id"] != paper], np.intp
            )
            cache[key] = rule.choose(keep) if len(keep) else None
        return cache[key]

    rows = []
    for point in points:
        temperature = float(point["temperature_k"])
        values: dict[str, list[float]] = {name: [] for name in THREE_CHOICES}
        for pair in combinations(three_ids(point), 2):
            first, second = sorted(pair, key=ORDER.index)
            if first not in GASES:
                for name in THREE_CHOICES:
                    values[name].append(0.0)
                continue
            predicted = _ppr78(first, second, temperature)
            for name, constant in (
                ("ppr78", None),
                ("unseen_paper", unseen(first, second, point["source_id"])),
                ("engine", engine_constant(first, second)),
            ):
                values[name].append(round(blend(constant, predicted, temperature), 6))
        rows.append({name: tuple(kij) for name, kij in values.items()})
    return rows


def three_ids(point: Mapping[str, str]) -> tuple[str, ...]:
    return tuple(point[f"component_{n}"] for n in (1, 2, 3))


def _fractions(point: Mapping[str, str], count: int) -> tuple[float, ...]:
    if count == 2:
        first = float(point["liquid_fraction_1"])
        return (first, 1.0 - first)
    # Rounded in the papers: the three add up to within 0.005 of one.
    values = [float(point[f"liquid_fraction_{n}"]) for n in (1, 2, 3)]
    total = sum(values)
    return (values[0] / total, values[1] / total, 1.0 - sum(values[:2]) / total)


def solve_rows(
    points: Sequence[Mapping[str, str]],
    kij: Sequence[Mapping[str, tuple[float, ...]]],
    count: int,
) -> list[dict[str, str]]:
    states = [
        (tuple(p[f"component_{n + 1}"] for n in range(count)), _fractions(p, count))
        for p in points
    ]
    tasks = list(
        dict.fromkeys(
            (*state, float(point["temperature_k"]), value)
            for point, state, choices in zip(points, states, kij, strict=True)
            for value in choices.values()
        )
    )
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) - 2)) as pool:
        solved = dict(zip(tasks, pool.map(_solve, tasks, chunksize=4), strict=True))
    return [
        _row(point, *state, choices, solved)
        for point, state, choices in zip(points, states, kij, strict=True)
    ]


# --- report ---------------------------------------------------------------------


def errors(
    points: Sequence[Mapping[str, str]], rows: Sequence[Mapping[str, str]], name: str
) -> dict[str, float]:
    """Percent size of the bubble-pressure error of every solved state."""

    return {
        point["point_id"]: abs(
            100.0 * (float(row[f"{name}_kpa"]) / float(point["pressure_kpa"]) - 1.0)
        )
        for point, row in zip(points, rows, strict=True)
        if row[f"{name}_kpa"]
    }


def _table(
    points: Sequence[Mapping[str, str]],
    rows: Sequence[Mapping[str, str]],
    names: Sequence[str],
    groups: Sequence[tuple[str, set[str]]],
) -> list[str]:
    every = {name: errors(points, rows, name) for name in names}
    common = set.intersection(*(set(values) for values in every.values()))
    lines = [
        "| States | " + " | ".join(NAMES[name] for name in names) + " |",
        "|---|" + "---|" * len(names),
    ]
    for label, members in groups:
        shared = sorted(common & members)
        cells = [
            f"{fmean(sizes):.2f} ({median(sizes):.2f})"
            for sizes in ([every[name][p] for p in shared] for name in names)
        ]
        lines.append(f"| {label}, {len(shared)} | " + " | ".join(cells) + " |")
    lines.append(
        f"| not solved, of {len(points)} | "
        + " | ".join(str(len(points) - len(every[name])) for name in names)
        + " |"
    )
    return lines


def _label(pair: tuple[str, str]) -> str:
    return f"{LABELS[pair[0]]} + {LABELS[pair[1]]}"


def render(
    points: Sequence[Mapping[str, str]],
    rows: Sequence[Mapping[str, str]],
    three_points: Sequence[Mapping[str, str]],
    three_rows: Sequence[Mapping[str, str]],
    manifest: Mapping[str, Any],
) -> str:
    papers = {p["source_id"] for p in points} | {p["source_id"] for p in three_points}
    everything = {p["point_id"] for p in points}
    warm = {
        p["point_id"]
        for p in points
        if float(p["temperature_k"]) >= FIT_MINIMUM_TEMPERATURE_K
    }
    low, high = HANDOVER_TEMPERATURES_K
    lines = [
        "# Fitted kij for the CO2, N2 and H2S pairs, tested on unseen data",
        "",
        "Generated by `python -m tools.run_fitted_kij_study`. Errors are the size of",
        "the bubble-pressure error in percent, average then (median), on the states",
        "every column solves, with the production bubble solver.",
        "",
        f"**{len(points)} two-component states, all {len(set(_pairs(points)))} gas "
        f"pairs, and {len(three_points)} three-component states, from "
        f"{len(papers)} papers.**",
        "",
        "## The rule",
        "",
        f"- One constant kij per pair, fitted to its states from {high:.0f} K up, and",
        "  kept only when it is at least 10 % more accurate than PPR78 at temperatures",
        "  left out of the fit. Every other pair keeps PPR78.",
        f"- Below {high:.0f} K the fitted value hands over smoothly to PPR78, which is",
        f"  alone below {low:.0f} K.",
        "- A trial kij that leaves a state unsolved is charged a 25 % error.",
        "- These temperatures were set after a first test in which constants fitted to",
        "  normal temperatures did worse than PPR78 in the cold. They were not",
        "  themselves tested on new data.",
        "",
        "## Two components, on data left out of the fit",
        "",
        "The choice between the fit and PPR78 is made again each time, without the",
        "part left out. A pair measured in one paper only keeps PPR78 in the paper",
        "test.",
        "",
        *_table(
            points,
            rows,
            CHOICES,
            [
                ("all", everything),
                (f"{high:.0f} K and above", warm),
                (f"below {high:.0f} K", everything - warm),
            ],
        ),
        "",
        "The last column has seen the data it is scored on, so it is the flattering",
        "one. The two before it are the honest estimates.",
        "",
        "## Three components, never used in any fit",
        "",
        *_table(
            three_points,
            three_rows,
            THREE_CHOICES,
            [("all", {p["point_id"] for p in three_points})]
            + [
                (
                    f"`{source}`, " + " + ".join(LABELS[name] for name in ids),
                    {p["point_id"] for p in three_points if p["source_id"] == source},
                )
                for source, ids in dict.fromkeys(
                    (p["source_id"], three_ids(p)) for p in three_points
                )
            ],
        ),
        "",
        "## By pair",
        "",
        "Average error, percent, on the states every column solves.",
        "",
        "| Pair | states | papers | T (K) | kij used | PPR78 | paper left out | "
        "temperature left out | as shipped |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    sized = {name: errors(points, rows, name) for name in CHOICES}
    for pair in sorted(
        set(_pairs(points)), key=lambda p: (ORDER.index(p[0]), ORDER.index(p[1]))
    ):
        own = [p for p, q in zip(points, _pairs(points), strict=True) if q == pair]
        sources = {p["source_id"] for p in own}
        temperatures = [float(p["temperature_k"]) for p in own]
        shared = [
            p["point_id"]
            for p in own
            if all(p["point_id"] in sized[name] for name in CHOICES)
        ]
        constant = engine_constant(*pair)
        cells = [f"{fmean(sized[name][p] for p in shared):.2f}" for name in CHOICES]
        if len(sources) == 1:
            cells[1] = "one paper"
        lines.append(
            f"| {_label(pair)} | {len(shared)} of {len(own)} | {len(sources)} | "
            f"{min(temperatures):.0f}–{max(temperatures):.0f} | "
            f"{'PPR78' if constant is None else f'{constant:+.3f}'} | "
            + " | ".join(cells)
            + " |"
        )
    unsolved, solved = (
        median(
            abs(float(p["vapour_fraction_1"]) - float(p["liquid_fraction_1"]))
            for p, row in zip(points, rows, strict=True)
            if p["vapour_fraction_1"] and bool(row["engine_kpa"]) is converged
        )
        for converged in (False, True)
    )
    single = [
        _label(pair) for pair in fitted_pairs() if len(fit_papers(points, pair)) == 1
    ]
    lines += [
        "",
        "## What this does not show",
        "",
        "- Only bubble pressures are fitted and scored. Dew pressures, densities and",
        "  critical points are not.",
        "- Outside a pair's measured temperatures the fitted value is an",
        "  extrapolation. Between two hydrocarbons kij is still 0.",
        "- The fitted values belong to this engine's Peng-Robinson constants and",
        "  should not be used with another equation of state.",
        "- States that are not solved are counted, never scored as zero error. In",
        f"  the median their measured liquid and vapour differ by only "
        f"{unsolved:.2f} in mole",
        f"  fraction, against {solved:.2f} for solved states: they lie near the "
        "critical point.",
        "- " + ", ".join(single) + ": the fitted value rests on",
        "  one paper, so no second laboratory checks it.",
        "",
        "## Sources",
        "",
        "The first 801 two-component states are those of [the gas study]"
        "(gas_study.md), with its 14",
        "sources. The others were typed from the tables of:",
        "",
    ]
    for source in manifest["sources"]:
        authors = ", ".join(name.split(",")[0] for name in source["authors"][:3])
        more = " and others" if len(source["authors"]) > 3 else ""
        lines.append(
            f"- `{source['source_id']}`: {authors}{more} ({source['year']}), "
            f"{source['title']}, doi:{source['doi']} "
            f"({source['two_component_points']} two-component and "
            f"{source['three_component_points']} three-component states)."
            + (f" {source['note']}" if "note" in source else "")
        )
    return "\n".join(lines) + "\n"


def _pairs(points: Sequence[Mapping[str, str]]) -> list[tuple[str, str]]:
    return [(p["component_1"], p["component_2"]) for p in points]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fit", action="store_true")
    mode.add_argument("--solve", action="store_true")
    mode.add_argument("--render-only", action="store_true")
    options = parser.parse_args()
    points = two_component_points()
    three_points = read(THREE_POINTS)
    if options.fit:
        rule = Rule(tuple(points))
        kept = fitted_values(rule)
        for pair in rule.pairs():
            print(
                _label(pair),
                kept.get(pair, "PPR78"),
                rule.compare(rule.states_of(pair)),
            )
        return
    if options.solve:
        rule = Rule(tuple(points))
        write(RESULTS, solve_rows(points, two_component_kij(rule), 2))
        write(
            THREE_RESULTS,
            solve_rows(three_points, three_component_kij(rule, three_points), 3),
        )
    REPORT.write_text(
        render(
            points,
            read(RESULTS),
            three_points,
            read(THREE_RESULTS),
            json.loads(MANIFEST.read_text(encoding="utf-8")),
        ),
        encoding="utf-8",
        newline="\n",
    )


if __name__ == "__main__":
    main()
