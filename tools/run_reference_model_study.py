"""Peng-Robinson and GERG-2008 (through CoolProp) against the same measurements.

Read-only with respect to the engine and ``data/``. Three kinds of states:

- the two-component and the three-component gas mixtures of
  ``tools.run_fitted_kij_study``, bubble pressures. Peng-Robinson is taken from
  that study with each state's own paper left out of the kij fit;
- the same mixtures, dew pressures, where the paper gives a vapour. The kij were
  never fitted to a dew pressure;
- the methane + ethane, propane and butane bubble pressures of the validation
  record, at kij = 0.

GERG-2008 answers come from ``pvt_phase_simulator_ui.reference_model``, the module
the app uses, and count only when it certifies them.

    python -m tools.run_reference_model_study --solve
    python -m tools.run_reference_model_study --render-only
"""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean, median
from typing import Final

from pvt_phase_simulator.component_database import get_component
from pvt_phase_simulator.eos.fitted_kij import FittedGasInteractions
from pvt_phase_simulator.eos.saturation_pressure import (
    SaturationKind,
    calculate_saturation_pressure,
)
from pvt_phase_simulator.fluid_models import FluidMixture, MixtureComponent
from pvt_phase_simulator_ui.reference_model import calculate_reference_boundary
from tools import run_fitted_kij_study as fitted
from tools.run_gas_study import FOLDER, read, write

RESULTS: Final = FOLDER / "reference_model_study.csv"
REPORT: Final = FOLDER / "reference_model_study.md"
VALIDATION: Final = Path("docs/validation/module17_vle_validation.csv")

SETS: Final = {
    "two": "CO2, N2 and H2S pairs, bubble",
    "three": "three-component gas mixtures, bubble",
    "two_dew": "CO2, N2 and H2S pairs, dew",
    "three_dew": "three-component gas mixtures, dew",
    "hydrocarbon": "methane + ethane or propane, bubble",
    "butane": "methane + isobutane or n-butane, bubble",
}


@dataclass(frozen=True)
class State:
    point_id: str
    group: str
    ids: tuple[str, ...]
    fractions: tuple[float, ...]
    temperature_k: float
    measured_kpa: str
    #: Status and pressure when another committed study already has them.
    peng_robinson: tuple[str, str] | None

    @property
    def kind(self) -> SaturationKind:
        dew = self.group.endswith("_dew")
        return SaturationKind.DEW_POINT if dew else SaturationKind.BUBBLE_POINT

    def mixture(self) -> FluidMixture:
        return FluidMixture(
            tuple(
                MixtureComponent(get_component(name), x)
                for name, x in zip(self.ids, self.fractions, strict=True)
            )
        )


def _composition(
    point: Mapping[str, str], phase: str, count: int
) -> tuple[float, ...] | None:
    """Mole fractions of one phase, or None when the paper has none inside (0, 1)."""

    if count == 2:
        text = point[f"{phase}_fraction_1"]
        values = [float(text), 1.0 - float(text)] if text else []
    else:
        values = [float(point[f"{phase}_fraction_{n}"]) for n in (1, 2, 3)]
    if not values or min(values) <= 0.0:
        return None
    total = sum(values)
    scaled = [value / total for value in values[:-1]]
    return (*scaled, 1.0 - sum(scaled))


def states(root: Path = Path()) -> list[State]:
    found = []
    for name, count, points, rows in (
        ("two", 2, fitted.two_component_points(root), read(root / fitted.RESULTS)),
        (
            "three",
            3,
            read(root / fitted.THREE_POINTS),
            read(root / fitted.THREE_RESULTS),
        ),
    ):
        for point, row in zip(points, rows, strict=True):
            ids = tuple(point[f"component_{n + 1}"] for n in range(count))
            temperature = float(point["temperature_k"])
            liquid = _composition(point, "liquid", count)
            vapour = _composition(point, "vapour", count)
            known = (row["unseen_paper_status"], row["unseen_paper_kpa"])
            for group, fractions, result in (
                (name, liquid, known),
                (f"{name}_dew", vapour, None),
            ):
                if fractions is not None:
                    found.append(
                        State(
                            point["point_id"],
                            group,
                            ids,
                            fractions,
                            temperature,
                            point["pressure_kpa"],
                            result,
                        )
                    )
    heavy = {
        "ch4_c2": ("hydrocarbon", "ethane"),
        "ch4_c3": ("hydrocarbon", "propane"),
        "ch4_ic4": ("butane", "isobutane"),
        "ch4_nc4": ("butane", "n_butane"),
    }
    for row in read(root / VALIDATION):
        predicted = row["bubble_predicted_pressure_pa"]
        first = json.loads(row["liquid_mole_fractions"])[0]
        group, other = heavy[row["system_id"]]
        found.append(
            State(
                row["source_point_id"],
                group,
                ("methane", other),
                (first, 1.0 - first),
                float(row["temperature_k"]),
                f"{float(row['experimental_pressure_pa']) / 1e3:g}",
                (
                    row["bubble_status"],
                    f"{float(predicted) / 1e3:.6g}" if predicted else "",
                ),
            )
        )
    return found


def solve(state: State) -> dict[str, str]:
    """Both models as the app runs them: GERG-2008 starts from the engine's answer."""

    mixture = state.mixture()
    ours = calculate_saturation_pressure(
        mixture,
        state.temperature_k,
        state.kind,
        binary_interactions=FittedGasInteractions.for_mixture(mixture),
    )
    known = state.peng_robinson or (ours.status.value, _kpa(ours.pressure_pa))
    gerg = calculate_reference_boundary(mixture, state.temperature_k, state.kind, ours)
    return {
        "point_id": state.point_id,
        "group": state.group,
        "measured_kpa": state.measured_kpa,
        "peng_robinson_status": known[0],
        "peng_robinson_kpa": known[1],
        "gerg_status": gerg.status.value,
        "gerg_kpa": _kpa(gerg.pressure_pa),
        "gerg_search": gerg.reason.split(":")[0] if gerg.pressure_pa else "",
    }


def _kpa(pressure_pa: float | None) -> str:
    return "" if pressure_pa is None else f"{pressure_pa / 1e3:.6g}"


def error(row: Mapping[str, str], model: str) -> float | None:
    if not row[f"{model}_kpa"]:
        return None
    return abs(100.0 * (float(row[f"{model}_kpa"]) / float(row["measured_kpa"]) - 1.0))


@dataclass(frozen=True)
class Summary:
    """Both models on the states both solve, and how many each leaves out."""

    states: int
    common: int
    peng_robinson: tuple[float, float]
    gerg: tuple[float, float]
    gerg_closer: int
    unsolved: tuple[int, int]


def summarise(rows: Sequence[Mapping[str, str]]) -> Summary:
    pairs = [(error(row, "peng_robinson"), error(row, "gerg")) for row in rows]
    both = [(a, b) for a, b in pairs if a is not None and b is not None]
    first, second = [a for a, _ in both], [b for _, b in both]
    return Summary(
        len(rows),
        len(both),
        (fmean(first), median(first)),
        (fmean(second), median(second)),
        sum(b < a for a, b in both),
        (sum(a is None for a, _ in pairs), sum(b is None for _, b in pairs)),
    )


def summaries(rows: Sequence[Mapping[str, str]]) -> dict[str, Summary]:
    return {
        name: summarise([row for row in rows if row["group"] == name]) for name in SETS
    }


def by_system(rows: Sequence[Mapping[str, str]]) -> dict[str, Summary]:
    """Bubble pressures only, for each set of components."""

    groups: dict[str, list[Mapping[str, str]]] = {}
    for state, row in zip(states(), rows, strict=True):
        assert state.point_id == row["point_id"]
        if state.kind is SaturationKind.BUBBLE_POINT:
            names = (item.component.name for item in state.mixture().components)
            groups.setdefault(" + ".join(sorted(names)), []).append(row)
    return {name: summarise(groups[name]) for name in sorted(groups)}


def render(rows: Sequence[Mapping[str, str]]) -> str:
    lines = [
        "# Peng-Robinson and GERG-2008 against the same measurements",
        "",
        "Generated by `python -m tools.run_reference_model_study`. Errors are the size",
        "of the pressure error in percent, average then (median), on the states both",
        "models solve.",
        "",
        "| Set | states | both solve | Peng-Robinson | GERG-2008 | GERG-2008 closer | "
        "not solved: Peng-Robinson | not solved: GERG-2008 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, s in summaries(rows).items():
        lines.append(
            f"| {SETS[name]} | {s.states} | {s.common} | "
            f"{s.peng_robinson[0]:.2f} ({s.peng_robinson[1]:.2f}) | "
            f"{s.gerg[0]:.2f} ({s.gerg[1]:.2f}) | {s.gerg_closer} | "
            f"{s.unsolved[0]} | {s.unsolved[1]} |"
        )
    outcomes = Counter(row["gerg_status"] for row in rows)
    searches = Counter(row["gerg_search"] for row in rows if row["gerg_search"])
    lines += [
        "",
        "GERG-2008 outcomes over all sets: "
        + ", ".join(f"{name} {count}" for name, count in sorted(outcomes.items()))
        + ". Answers by search: "
        + ", ".join(f"{name} {count}" for name, count in sorted(searches.items()))
        + ".",
        "",
        "## Bubble pressures by system",
        "",
        "Average error in percent on the states both models solve; the closer model",
        "in bold.",
        "",
        "| System | both solve | Peng-Robinson | GERG-2008 |",
        "|---|---|---|---|",
    ]
    for name, s in by_system(rows).items():
        ours, theirs = f"{s.peng_robinson[0]:.2f}", f"{s.gerg[0]:.2f}"
        if s.peng_robinson[0] < s.gerg[0]:
            ours = f"**{ours}**"
        else:
            theirs = f"**{theirs}**"
        lines.append(f"| {name} | {s.common} | {ours} | {theirs} |")
    lines += [
        "",
        "## How to read this",
        "",
        "- The averages leave out every state that one of the models does not solve,",
        "  and those are mostly the hard ones near a critical point. The last two",
        "  columns say how many.",
        "- The bubble pressures of the gas mixtures are a fair test of Peng-Robinson:",
        "  each was calculated with its own paper left out of the kij fit. They are",
        "  not a test on unseen data for GERG-2008, whose authors fitted it to a large",
        "  literature database that may include these papers.",
        "- The large GERG-2008 error for methane + n-butane fits the literature:",
        "  Rowland et al. (2016, doi:10.1016/j.jct.2016.01.005) report lowering the",
        "  bubble-pressure error for methane + butane from 9 % to 1.4 % at 244 K with",
        "  new parameters. CoolProp has the original ones.",
        "- The dew pressures use the kij as shipped. No dew pressure was used in the",
        "  kij fit, but the liquid at the same state was. Many measured gases have",
        "  two dew pressures, or lie close to the pressure where the two meet; there a",
        "  small composition error changes the pressure a lot, so the median says more",
        "  than the average.",
        "- This is GERG-2008 as CoolProp 6.6.0 holds it: each pure component has its",
        "  own reference equation instead of GERG-2008's shorter one, and CO2 + N2 has",
        "  newer parameters (Gernert, 2013).",
        "- CoolProp supplies the equations; the search is OpenPhase's own. It starts",
        "  from the Peng-Robinson answer, otherwise from a cold temperature that is",
        "  warmed up in steps, and CoolProp's own search is the last resort. An answer",
        "  counts only when both phases, recalculated from their densities, agree in",
        "  pressure and fugacity to 0.01 %, the mixture passes a stability test and",
        "  the state is inside the model's normal range (90 to 450 K, up to 35 MPa).",
        "",
        "The measurements and their sources are listed in",
        "[the fitted kij study](fitted_kij_study.md) and",
        "[the validation record](../EXPERIMENTAL_VALIDATION.md).",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--solve", action="store_true")
    mode.add_argument("--render-only", action="store_true")
    if parser.parse_args().solve:
        with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) - 2)) as pool:
            write(RESULTS, list(pool.map(solve, states(), chunksize=8)))
    REPORT.write_text(render(read(RESULTS)), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
