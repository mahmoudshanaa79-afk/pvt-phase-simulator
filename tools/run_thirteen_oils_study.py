"""Test the reservoir-oil calculations on thirteen published oils they had not seen.

The oils are those of Jaubert, Avaullee and Souvay (2002). No constant of
``pvt_phase_simulator_oil`` was chosen with them. Usage::

    python -m tools.run_thirteen_oils_study

writes one row per measured value to ``docs/investigations/thirteen_oils_study.csv``
and the summary to ``docs/investigations/thirteen_oils_study.md``.
"""

from __future__ import annotations

import csv
import json
import os
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from functools import cache
from math import fsum
from pathlib import Path
from statistics import fmean
from typing import Any, Final

from pvt_phase_simulator_oil.characterization import (
    CarbonCut,
    OilAnalysis,
    PlusFraction,
    describe_oil,
)
from pvt_phase_simulator_oil.equilibrium import OilModel, match_methane_heavy_kij
from pvt_phase_simulator_oil.lab_tests import (
    LiberationRow,
    constant_composition_expansion,
    differential_liberation,
)
from tools import run_reservoir_oil_study as three

ROOT: Final = Path(__file__).resolve().parents[1]
DATA: Final = Path("docs/investigations/jaubert2002_oils.json")
RESULTS: Final = Path("docs/investigations/thirteen_oils_study.csv")
REPORT: Final = Path("docs/investigations/thirteen_oils_study.md")
GROUPS: Final = 12
BAR: Final = 1.0e5
ATMOSPHERE_BAR: Final = 1.01325
UNTUNED: Final = "untuned"
THREE_OILS: Final = "kij of the three earlier oils"
OTHERS: Final = "kij of the fifteen other oils"
MATCHED: Final = "matched"
MODES: Final = (UNTUNED, THREE_OILS, OTHERS, MATCHED)
#: The last step of the differential test, in one part or bled off in many.
FINAL_STEPS: Final = (1, 4, 20)
BUBBLE: Final = "bubble_pressure_bar"
GAS: Final = "solution_gas_ratio"
QUANTITIES: Final[Mapping[str, str]] = {
    "relative_volume_above": "Volume above the bubble point",
    "relative_volume_below": "Volume below the bubble point",
    "oil_volume": "Oil volume, differential test",
    "oil_density_kg_m3": "Oil density, differential test",
    GAS: "Gas in solution, Rs, differential test",
    "gas_z_factor": "Gas Z-factor, differential test",
}
COLUMNS: Final = (
    "oil",
    "mode",
    "methane_heavy_kij",
    "temperature_k",
    "quantity",
    "pressure_bar",
    "measured",
    "calculated",
)

Row = dict[str, str]


@dataclass(frozen=True, slots=True)
class Expansion:
    """Pressures in bar; volumes relative to the one at the bubble point."""

    temperature_k: float
    bubble_pressure_bar: float
    rows: tuple[tuple[float, float], ...]


@dataclass(frozen=True, slots=True)
class LiberationStep:
    pressure_bar: float
    oil_volume: float
    oil_density_kg_m3: float
    gas_given_off: float | None
    gas_z_factor: float | None


@dataclass(frozen=True, slots=True)
class Oil:
    name: str
    analysis: OilAnalysis
    expansions: tuple[Expansion, ...]
    liberation_temperature_k: float | None
    liberation: tuple[LiberationStep, ...]


def printed_data() -> dict[str, Any]:
    """The data file: values as printed, and what is wrong or missing in them."""

    data: dict[str, Any] = json.loads((ROOT / DATA).read_text(encoding="utf-8"))
    return data


def corrected_compositions(data: Mapping[str, Any]) -> dict[str, Any]:
    """Compositions with the listed corrections made and the missing cuts filled."""

    oils = {
        name: {
            "light": dict(oil["light"]),
            "cuts": {int(cut[0]): list(cut[1:]) for cut in oil["cuts"]},
        }
        for name, oil in data["oils"].items()
    }
    for item in data["corrections"]:
        part, key = item["place"]
        oil = oils[item["oil"]]
        if part == "light":
            assert oil["light"][key] == item["printed"]
            oil["light"][key] = item["used"]
        else:
            assert oil["cuts"][int(key)][0] == item["printed"]
            oil["cuts"][int(key)][0] = item["used"]
    missing = data["not_printed"]
    for number in missing["cuts"]:
        others = [
            oil["cuts"][number] for name, oil in oils.items() if name != missing["oil"]
        ]
        cut = oils[missing["oil"]]["cuts"][number]
        assert cut[1:] == [None, None]
        cut[1:] = [fmean(other[1] for other in others), fmean(o[2] for o in others)]
    return oils


@cache
def thirteen_oils() -> Mapping[str, Oil]:
    data = printed_data()
    found = {}
    for name, composition in corrected_compositions(data).items():
        cuts = composition["cuts"]
        # C6 is one of the model's own components.
        light = {**composition["light"], "C6": cuts[6][0]}
        total = fsum(light.values()) + fsum(cut[0] for n, cut in cuts.items() if n > 6)
        last = max(cuts)
        analysis = OilAnalysis(
            {label: amount / total for label, amount in light.items()},
            PlusFraction(
                last, cuts[last][0] / total, cuts[last][1], cuts[last][2] / 1000.0
            ),
            tuple(
                CarbonCut(n, amount / total, mass, density / 1000.0)
                for n, (amount, mass, density) in cuts.items()
                if 6 < n < last
            ),
        )
        oil = data["oils"][name]
        test = oil["liberation"]
        found[name] = Oil(
            name,
            analysis,
            tuple(
                Expansion(
                    item["temperature_k"],
                    item["bubble_pressure_bar"],
                    tuple((p, v) for p, v in item["rows"]),
                )
                for item in oil["expansions"]
            ),
            None if test is None else test["temperature_k"],
            () if test is None else tuple(LiberationStep(*r) for r in test["rows"]),
        )
    return found


def needed_kij(name: str) -> float:
    """The methane-C7+ kij that gives the measured bubble point of one oil."""

    oil = thirteen_oils()[name]
    test = oil.expansions[0]
    return match_methane_heavy_kij(
        describe_oil(oil.analysis, GROUPS),
        test.temperature_k,
        test.bubble_pressure_bar * BAR,
    )


def _expansion_rows(model: OilModel, test: Expansion) -> list[tuple[str, float, ...]]:
    pressures = [p for p, _ in test.rows if p != test.bubble_pressure_bar]
    if not pressures:
        return []
    _, rows = constant_composition_expansion(
        model, test.temperature_k, [p * BAR for p in pressures]
    )
    volumes = {row.pressure_pa: row.relative_volume for row in rows}
    return [
        (
            "relative_volume_above"
            if p > test.bubble_pressure_bar
            else "relative_volume_below",
            p,
            measured,
            volumes[p * BAR],
        )
        for p, measured in test.rows
        if p != test.bubble_pressure_bar
    ]


def _nearest(rows: Sequence[LiberationRow], pressure_bar: float) -> LiberationRow:
    # The last pressure is printed as 1.0 bar: atmospheric pressure.
    wanted = max(pressure_bar, ATMOSPHERE_BAR) * BAR
    return min(rows, key=lambda row: abs(row.pressure_pa - wanted))


def _liberation_rows(model: OilModel, oil: Oil) -> list[tuple[str, float, ...]]:
    assert oil.liberation_temperature_k is not None
    pressures = [
        step.pressure_bar * BAR
        for step in oil.liberation
        if step.pressure_bar > ATMOSPHERE_BAR
    ]
    saturated = next(step for step in oil.liberation if step.oil_volume == 1.0)
    end = oil.liberation[-1]
    found: list[tuple[str, float, ...]] = []
    for parts in FINAL_STEPS:
        rows = differential_liberation(
            model, oil.liberation_temperature_k, pressures, final_steps=parts
        ).rows
        start = _nearest(rows, saturated.pressure_bar)
        if parts > 1:
            if end.gas_given_off is not None:
                found.append(
                    (
                        f"{GAS}_{parts}_steps",
                        saturated.pressure_bar,
                        end.gas_given_off,
                        start.solution_gas_ratio,
                    )
                )
            continue
        for step in oil.liberation:
            row = _nearest(rows, step.pressure_bar)
            values = [
                (
                    "oil_volume",
                    step.oil_volume,
                    row.oil_volume_factor / start.oil_volume_factor,
                ),
                ("oil_density_kg_m3", step.oil_density_kg_m3, row.oil_density_kg_m3),
            ]
            if step.gas_given_off is not None and end.gas_given_off is not None:
                left = end.gas_given_off - step.gas_given_off
                if left > 0.0:
                    values.append((GAS, left, row.solution_gas_ratio))
            if step.gas_z_factor is not None and row.gas_z_factor is not None:
                values.append(("gas_z_factor", step.gas_z_factor, row.gas_z_factor))
            found += [
                (quantity, step.pressure_bar, measured, calculated)
                for quantity, measured, calculated in values
                # The oil volume at the bubble point is 1 by definition.
                if not (quantity == "oil_volume" and step is saturated)
            ]
    return found


def compare(name: str, kij: Mapping[str, float]) -> list[Row]:
    """Every measured value of one oil beside the calculated ones."""

    oil = thirteen_oils()[name]
    components = describe_oil(oil.analysis, GROUPS)
    rows: list[Row] = []
    for mode in MODES:
        model = OilModel(components, kij[mode])
        found = [
            (
                test.temperature_k,
                BUBBLE,
                test.bubble_pressure_bar,
                test.bubble_pressure_bar,
                model.bubble_point(test.temperature_k).pressure_pa / BAR,
            )
            for test in oil.expansions
        ]
        if mode in (UNTUNED, MATCHED):
            first = oil.expansions[0]
            found += [
                (first.temperature_k, *row) for row in _expansion_rows(model, first)
            ]
            if oil.liberation_temperature_k is not None:
                found += [
                    (oil.liberation_temperature_k, *row)
                    for row in _liberation_rows(model, oil)
                ]
        for temperature, quantity, pressure, measured, calculated in found:
            values = (
                name,
                mode,
                f"{kij[mode]:.6f}",
                f"{temperature:g}",
                quantity,
                f"{pressure:g}",
                f"{measured:.6g}",
                f"{calculated:.6g}",
            )
            rows.append(dict(zip(COLUMNS, values, strict=True)))
    return rows


def all_rows() -> list[Row]:
    names = list(thirteen_oils())
    earlier = three.matched_kij(GROUPS)
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) - 3)) as pool:
        needed = dict(zip(names, pool.map(needed_kij, names), strict=True))
        known = {**earlier, **needed}
        tasks = [
            {
                UNTUNED: 0.0,
                THREE_OILS: fmean(earlier.values()),
                OTHERS: fmean(v for other, v in known.items() if other != name),
                MATCHED: needed[name],
            }
            for name in names
        ]
        return [row for rows in pool.map(compare, names, tasks) for row in rows]


# Report ------------------------------------------------------------------------


def read(path: Path) -> list[Row]:
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def bubble_errors(rows: Iterable[Row], mode: str) -> dict[str, float]:
    """Percent error of each oil's bubble point at its reservoir temperature."""

    found: dict[str, float] = {}
    for row in rows:
        if row["mode"] == mode and row["quantity"] == BUBBLE:
            found.setdefault(row["oil"], three.percent_error(row))
    return found


def average_errors(rows: Iterable[Row], mode: str, quantity: str) -> dict[str, float]:
    """Average error size of each oil that has this quantity."""

    errors: dict[str, list[float]] = {}
    for row in rows:
        if row["mode"] == mode and row["quantity"] == quantity:
            errors.setdefault(row["oil"], []).append(abs(three.percent_error(row)))
    return {name: fmean(values) for name, values in errors.items()}


def _sizes(errors: Iterable[float]) -> str:
    values = list(errors)
    return (
        f"{fmean(abs(v) for v in values):.1f} | {fmean(values):+.1f} | "
        f"{max(values, key=abs):+.1f}"
    )


def render(rows: list[Row]) -> str:
    data = printed_data()
    kij = {
        (row["oil"], row["mode"]): float(row["methane_heavy_kij"])
        for row in rows
        if row["quantity"] == BUBBLE
    }
    errors = {mode: bubble_errors(rows, mode) for mode in MODES}
    names = list(errors[UNTUNED])
    lines = [
        "# Reservoir oil: thirteen published oils the method had not seen",
        "",
        "Generated by `python -m tools.run_thirteen_oils_study` from",
        "`thirteen_oils_study.csv`. Errors are in percent, calculated minus measured.",
        "",
        f"Source: {data['source']}. Values as printed: `jaubert2002_oils.json`.",
        "",
        "The constants of the oil package were fixed before these oils were typed, so",
        "this is a test on unseen data. 12 heavy groups are used throughout.",
        "",
        "## Bubble point",
        "",
        "- **Untuned**: constants from the book only.",
        "- **Three earlier oils**: the kij of methane with the heavy groups is the",
        "  average that the three laboratory reports in `reservoir_oil_study.md` need,",
        f"  {kij[names[0], THREE_OILS]:.4f}.",
        "- **Fifteen others**: the average that all the other oils need, never the",
        "  oil itself.",
        "",
        "| Oil | T, K | measured, bar | untuned | three earlier oils | "
        "fifteen others | kij this oil needs |",
        "|---|---|---|---|---|---|---|",
    ]
    oils = thirteen_oils()
    for name in names:
        test = oils[name].expansions[0]
        lines.append(
            f"| {name} | {test.temperature_k:g} | {test.bubble_pressure_bar:g} | "
            + " | ".join(
                f"{errors[mode][name]:+.1f}" for mode in (UNTUNED, THREE_OILS, OTHERS)
            )
            + f" | {kij[name, MATCHED]:.4f} |"
        )
    lines += [
        "",
        "| Thirteen oils | average size | average | largest |",
        "|---|---|---|---|",
    ]
    lines += [
        f"| {label} | {_sizes(errors[mode].values())} |"
        for mode, label in (
            (UNTUNED, "Untuned"),
            (THREE_OILS, "Three earlier oils"),
            (OTHERS, "Fifteen others"),
        )
    ]
    others = [
        (row["oil"], row["temperature_k"], three.percent_error(row))
        for row in rows
        if row["mode"] == MATCHED
        and row["quantity"] == BUBBLE
        and float(row["temperature_k"]) != oils[row["oil"]].expansions[0].temperature_k
    ]
    lines += [
        "",
        "Two oils were measured at four temperatures. Matched at the first one only,",
        "the errors at the others are:",
        "",
        *(f"- {name}, {t} K: {error:+.1f} %" for name, t, error in others),
        "",
        "One kij does not follow the temperature: near room temperature the",
        "calculated pressure is far too low.",
        "",
        "## Laboratory tests",
        "",
        "Average error size of one oil, from the best oil to the worst.",
        "",
        "| Quantity | oils | untuned | bubble point matched |",
        "|---|---|---|---|",
    ]
    for quantity, label in QUANTITIES.items():
        cells = []
        for mode in (UNTUNED, MATCHED):
            values = average_errors(rows, mode, quantity).values()
            cells.append(f"{min(values):.1f} to {max(values):.1f}")
        lines.append(f"| {label} | {len(values)} | {' | '.join(cells)} |")
    lines += [
        "",
        "All the gas dissolved at the bubble point, matched, with the last step of the",
        "differential test made in one part or bled off in several (the paper does not",
        "say which):",
        "",
        "| Oil | measured, m³/m³ | 1 step | 4 steps | 20 steps |",
        "|---|---|---|---|---|",
    ]
    for name, oil in oils.items():
        cells = []
        for parts in FINAL_STEPS:
            wanted = GAS if parts == 1 else f"{GAS}_{parts}_steps"
            found = [
                row
                for row in rows
                if (row["oil"], row["mode"], row["quantity"]) == (name, MATCHED, wanted)
            ]
            if found:
                # The most gas: the row at the bubble point.
                row = max(found, key=lambda item: float(item["measured"]))
                cells.append(f"{three.percent_error(row):+.1f}")
        if cells:
            lines.append(
                f"| {name} | {oil.liberation[-1].gas_given_off:g} | "
                + " | ".join(cells)
                + " |"
            )
    lines += [
        "",
        "## Printing errors and missing values",
        "",
        "The data file keeps the printed values and lists what is changed:",
        "",
    ]
    for item in data["corrections"]:
        label = "C20+" if item["place"][0] == "cuts" else item["place"][1]
        lines.append(
            f"- {item['oil']}, {label}: {item['printed']} printed, {item['used']} "
            f"used. {item['reason']}"
        )
    missing = data["not_printed"]
    lines += [
        f"- {missing['oil']}, C{missing['cuts'][0]} to C{missing['cuts'][-1]}: "
        f"{missing['reason']} Its bubble-point error is therefore less certain.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    rows = all_rows()
    with (ROOT / RESULTS).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    (ROOT / REPORT).write_text(render(rows), encoding="utf-8", newline="\n")
    print(f"{len(rows)} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
