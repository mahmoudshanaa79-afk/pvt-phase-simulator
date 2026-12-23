"""Compare the reservoir-oil calculations with three published laboratory reports.

Usage::

    python -m tools.run_reservoir_oil_study

writes one row per measured value to ``docs/investigations/reservoir_oil_study.csv``
and the summary to ``docs/investigations/reservoir_oil_study.md``.
"""

from __future__ import annotations

import csv
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from math import fsum
from pathlib import Path
from typing import Final

from pvt_phase_simulator_oil.characterization import (
    DEFINED_COMPONENTS,
    HEAVY,
    OilAnalysis,
    describe_oil,
)
from pvt_phase_simulator_oil.equilibrium import OilModel, match_methane_heavy_kij
from pvt_phase_simulator_oil.lab_tests import (
    constant_composition_expansion,
    differential_liberation,
    separator_test,
)
from pvt_phase_simulator_oil.reference_oils import (
    MeasuredLiberation,
    ReferenceOil,
    reference_oils,
)

ROOT: Final = Path(__file__).resolve().parents[1]
RESULTS: Final = Path("docs/investigations/reservoir_oil_study.csv")
REPORT: Final = Path("docs/investigations/reservoir_oil_study.md")
#: The recommended description, and the smaller one of the book's own examples.
GROUPS: Final = (12, 3)
PUBLISHED: Final = "published"
MATCHED: Final = "matched"
COLUMNS: Final = (
    "oil",
    "groups",
    "mode",
    "test",
    "quantity",
    "pressure_bar",
    "measured",
    "calculated",
)
QUANTITIES: Final[Mapping[str, str]] = {
    "bubble_pressure_bar": "Bubble-point pressure",
    "relative_volume_above": "Relative volume above the bubble point",
    "relative_volume_below": "Relative volume below the bubble point",
    "oil_volume_factor": "Oil volume factor, Bo",
    "solution_gas_ratio": "Gas in solution, Rs",
    "oil_density_kg_m3": "Oil density",
    "gas_z_factor": "Gas Z-factor",
    "gas_volume_factor": "Gas volume factor, Bg",
    "gas_gravity": "Gas gravity",
    "residual_oil_density_kg_m3": "Residual oil density",
    "separator_oil_volume_factor": "Bo of the reservoir oil",
    "separator_total_gas_oil_ratio": "Total gas/oil ratio",
    "tank_oil_density_kg_m3": "Stock-tank oil density",
}
TESTS: Final[Mapping[str, str]] = {
    "bubble": "Bubble point",
    "expansion": "Constant composition expansion",
    "liberation": "Differential liberation",
    "separator": "Separator test",
}

Row = dict[str, str]


@dataclass(frozen=True, slots=True)
class Summary:
    count: int
    average: float
    bias: float
    largest: float


def _row(
    oil: str,
    groups: int,
    mode: str,
    test: str,
    quantity: str,
    pressure_pa: float,
    measured: float,
    calculated: float,
) -> Row:
    values = (
        oil,
        str(groups),
        mode,
        test,
        quantity,
        f"{pressure_pa / 1e5:.4f}",
        f"{measured:.6g}",
        f"{calculated:.6g}",
    )
    return dict(zip(COLUMNS, values, strict=True))


def compare(oil: ReferenceOil, groups: int, mode: str) -> list[Row]:
    """Every measured value of one report beside the calculated one."""

    components = describe_oil(oil.analysis, groups)
    kij = (
        match_methane_heavy_kij(components, oil.temperature_k, oil.bubble_pressure_pa)
        if mode == MATCHED
        else 0.0
    )
    model = OilModel(components, kij)
    rows: list[Row] = []

    def add(
        test: str, quantity: str, pressure: float, measured: float, value: float
    ) -> None:
        rows.append(
            _row(
                oil.identifier, groups, mode, test, quantity, pressure, measured, value
            )
        )

    measured_bubble = oil.bubble_pressure_pa
    point = model.bubble_point(oil.temperature_k)
    add(
        "bubble",
        "bubble_pressure_bar",
        measured_bubble,
        measured_bubble / 1e5,
        point.pressure_pa / 1e5,
    )
    if oil.expansion:
        _, expansion = constant_composition_expansion(
            model, oil.temperature_k, [pressure for pressure, _ in oil.expansion]
        )
        calculated = {row.pressure_pa: row.relative_volume for row in expansion}
        for pressure, volume in oil.expansion:
            if abs(pressure / measured_bubble - 1.0) < 1.0e-9:
                continue  # 1 by definition
            side = "above" if pressure > measured_bubble else "below"
            add(
                "expansion",
                f"relative_volume_{side}",
                pressure,
                volume,
                calculated[pressure],
            )
    if oil.liberation:
        result = differential_liberation(
            model,
            oil.temperature_k,
            [step.pressure_pa for step in oil.liberation],
            oil.standard,
        )
        for step in oil.liberation:
            row = min(
                result.rows, key=lambda item: abs(item.pressure_pa - step.pressure_pa)
            )
            for quantity in (
                "oil_volume_factor",
                "solution_gas_ratio",
                "oil_density_kg_m3",
                "gas_z_factor",
                "gas_volume_factor",
                "gas_gravity",
            ):
                measured, value = getattr(step, quantity), getattr(row, quantity)
                # Above the calculated bubble point there is no calculated gas.
                if measured and value is not None:
                    add("liberation", quantity, step.pressure_pa, measured, value)
        if oil.residual_oil_density_kg_m3 is not None:
            add(
                "liberation",
                "residual_oil_density_kg_m3",
                oil.standard.pressure_pa,
                oil.residual_oil_density_kg_m3,
                result.residual_oil_density_kg_m3,
            )
    for item in oil.separators:
        train = separator_test(model, oil.temperature_k, item.stages, oil.standard)
        pressure = item.stages[0][1]
        add(
            "separator",
            "separator_oil_volume_factor",
            pressure,
            item.oil_volume_factors[0],
            train.oil_volume_factors[0],
        )
        add(
            "separator",
            "separator_total_gas_oil_ratio",
            pressure,
            item.total_gas_oil_ratio,
            train.total_gas_oil_ratio,
        )
        if item.tank_oil_density_kg_m3 is not None:
            add(
                "separator",
                "tank_oil_density_kg_m3",
                pressure,
                item.tank_oil_density_kg_m3,
                train.tank_oil_density_kg_m3,
            )
    return rows


def all_rows() -> list[Row]:
    return [
        row
        for oil in reference_oils().values()
        for groups in GROUPS
        for mode in (PUBLISHED, MATCHED)
        for row in compare(oil, groups, mode)
    ]


def percent_error(row: Row) -> float:
    return 100.0 * (float(row["calculated"]) / float(row["measured"]) - 1.0)


def summarize(rows: Iterable[Row]) -> Summary:
    errors = [percent_error(row) for row in rows]
    return Summary(
        len(errors),
        fsum(abs(error) for error in errors) / len(errors),
        fsum(errors) / len(errors),
        max(errors, key=abs),
    )


def select(rows: Iterable[Row], **wanted: str | int) -> list[Row]:
    return [
        row
        for row in rows
        if all(row[key] == str(value) for key, value in wanted.items())
    ]


# Extra checks ------------------------------------------------------------------


def matched_kij(groups: int) -> dict[str, float]:
    """The methane–C7+ kij each oil needs for its measured bubble point."""

    return {
        name: match_methane_heavy_kij(
            describe_oil(oil.analysis, groups),
            oil.temperature_k,
            oil.bubble_pressure_pa,
        )
        for name, oil in reference_oils().items()
    }


def left_out_errors(groups: int) -> dict[str, tuple[float, float]]:
    """Bubble-point error of each oil with the average kij of the other oils."""

    needed = matched_kij(groups)
    result = {}
    for name, oil in reference_oils().items():
        others = [value for key, value in needed.items() if key != name]
        kij = fsum(others) / len(others)
        point = OilModel(describe_oil(oil.analysis, groups), kij).bubble_point(
            oil.temperature_k
        )
        error = 100.0 * (point.pressure_pa / oil.bubble_pressure_pa - 1.0)
        result[name] = (kij, error)
    return result


def last_step_effect(
    oil: ReferenceOil, final_steps: Sequence[int] = (1, 4, 20)
) -> dict[int, tuple[float, float]]:
    """Bo and Rs at the bubble point when the last step is split into parts."""

    components = describe_oil(oil.analysis)
    kij = match_methane_heavy_kij(components, oil.temperature_k, oil.bubble_pressure_pa)
    model = OilModel(components, kij)
    pressures = [step.pressure_pa for step in oil.liberation]
    result = {}
    for parts in final_steps:
        rows = differential_liberation(
            model, oil.temperature_k, pressures, oil.standard, parts
        ).rows
        row = min(rows, key=lambda item: abs(item.pressure_pa - oil.bubble_pressure_pa))
        result[parts] = (row.oil_volume_factor, row.solution_gas_ratio)
    return result


def printed_kij_effect(oil: ReferenceOil) -> float:
    """Bubble-point change in percent with Table 4.2's two odd kij values."""

    components = describe_oil(oil.analysis)
    base = OilModel(components).bubble_point(oil.temperature_k).pressure_pa
    # A second model: the first one has already used, and kept, its own kij.
    model = OilModel(components)
    names = [HEAVY if item.is_heavy else item.label for item in components]
    table = {frozenset(("N2", "CO2")): 0.017, frozenset(("CO2", HEAVY)): 0.010}
    for i, one in enumerate(names):
        for j, other in enumerate(names):
            value = table.get(frozenset((one, other)))
            if value is not None:
                model._one_minus_kij[i, j] = 1.0 - value
    return 100.0 * (model.bubble_point(oil.temperature_k).pressure_pa / base - 1.0)


def oil_molar_mass(analysis: OilAnalysis) -> float:
    light = fsum(
        amount * DEFINED_COMPONENTS[label].molar_mass_g_mol
        for label, amount in analysis.light.items()
    )
    heavy = fsum(
        cut.mole_fraction * cut.molar_mass_g_mol
        for cut in (*analysis.cuts, analysis.plus)
    )
    return light + heavy


def saturated_step(oil: ReferenceOil) -> MeasuredLiberation:
    """The measured differential-liberation step at the bubble point."""

    return min(
        oil.liberation,
        key=lambda step: abs(step.pressure_pa - oil.bubble_pressure_pa),
    )


def remaining_oil_molar_mass(
    oil: ReferenceOil,
    volume_factor: float,
    gas_ratio: float,
    left_density_kg_m3: float,
) -> float:
    """Molar mass of the oil left, from measured numbers only.

    One cubic metre of oil left needed ``volume_factor`` cubic metres of
    reservoir oil and gave off ``gas_ratio`` standard cubic metres of gas.
    """

    density = saturated_step(oil).oil_density_kg_m3
    moles = volume_factor * density * 1.0e3 / oil_molar_mass(oil.analysis)
    moles -= gas_ratio / oil.standard.gas_molar_volume_m3
    return left_density_kg_m3 * 1.0e3 / moles


# Report ------------------------------------------------------------------------


def _cell(rows: list[Row]) -> str:
    if not rows:
        return "–"
    summary = summarize(rows)
    if summary.count == 1:
        return f"{summary.bias:+.1f}"
    return f"{summary.average:.1f} ({summary.bias:+.1f})"


def render(rows: list[Row]) -> str:
    """The report, from the committed rows and the quick extra checks."""

    oils = reference_oils()
    lines = [
        "# Reservoir oil against three published laboratory reports",
        "",
        "Generated by `python -m tools.run_reservoir_oil_study` from",
        "`reservoir_oil_study.csv`. Errors are in percent: the average size, then",
        "the average with its sign in brackets. A single value shows its sign only.",
        "",
        '"Published" uses only constants printed in the book. "Matched" changes one',
        "number, the kij of methane with the heavy groups, so that the bubble point",
        "equals the measured one; everything else is then still a prediction.",
        "",
    ]
    for name, oil in oils.items():
        lines += [
            f"## {oil.name}",
            "",
            f"{oil.source}.",
            "",
            "| Test | Quantity | values | Published, 12 groups | Matched, 12 groups "
            "| Published, 3 groups | Matched, 3 groups |",
            "|---|---|---|---|---|---|---|",
        ]
        for test, test_name in TESTS.items():
            for quantity, label in QUANTITIES.items():
                chosen = select(rows, oil=name, test=test, quantity=quantity)
                if not chosen:
                    continue
                cells = [
                    select(chosen, groups=groups, mode=mode)
                    for groups in GROUPS
                    for mode in (PUBLISHED, MATCHED)
                ]
                lines.append(
                    f"| {test_name} | {label} | {len(cells[1])} | "
                    + " | ".join(_cell(cell) for cell in cells)
                    + " |"
                )
        lines.append("")
    lines += [
        "## The one adjusted number, tested on an oil it has not seen",
        "",
        "Each oil's bubble point calculated with the average kij of the other two.",
        "Three oils are far too few to call this value general.",
        "",
        "| Oil | groups | kij this oil needs | kij from the other two | "
        "Bubble-point error |",
        "|---|---|---|---|---|",
    ]
    for groups in GROUPS:
        needed = matched_kij(groups)
        for name, (kij, error) in left_out_errors(groups).items():
            lines.append(
                f"| {oils[name].name} | {groups} | {needed[name]:.4f} | {kij:.4f} | "
                f"{error:+.1f} |"
            )
    lines += [
        "",
        "## How the last step of the differential test is made",
        "",
        "The last step goes from the lowest cell pressure to atmospheric pressure at",
        "reservoir temperature. In one step (the textbook definition, used above) the",
        "gas stays with the oil; in many small steps it is bled off. Reports do not",
        "say how it was done. Bo and Rs at the bubble point, matched, 12 groups:",
        "",
        "| Oil | | 1 step | 4 steps | 20 steps | Measured |",
        "|---|---|---|---|---|---|",
    ]
    for oil in oils.values():
        if not oil.liberation:
            continue
        effect = last_step_effect(oil)
        measured = saturated_step(oil)
        lines += [
            f"| {oil.name} | Bo | "
            + " | ".join(f"{value[0]:.3f}" for value in effect.values())
            + f" | {measured.oil_volume_factor:.3f} |",
            "| | Rs, m³/m³ | "
            + " | ".join(f"{value[1]:.1f}" for value in effect.values())
            + f" | {measured.solution_gas_ratio:.1f} |",
        ]
    lines += ["", "## Do the reports agree with themselves?", ""]
    lines += [
        "The molar mass of the oil left at the end, worked out from measured numbers",
        "only (volume, density, gas volume, composition). Oil that has lost more gas",
        "must be heavier.",
        "",
        "| Oil | left after | density, kg/m³ | molar mass, g/mol |",
        "|---|---|---|---|",
    ]
    for oil in oils.values():
        if not oil.liberation or oil.residual_oil_density_kg_m3 is None:
            continue
        measured = saturated_step(oil)
        mass = remaining_oil_molar_mass(
            oil,
            measured.oil_volume_factor,
            measured.solution_gas_ratio,
            oil.residual_oil_density_kg_m3,
        )
        lines.append(
            f"| {oil.name} | differential liberation | "
            f"{oil.residual_oil_density_kg_m3:.0f} | {mass:.0f} |"
        )
        for item in oil.separators:
            assert item.tank_oil_density_kg_m3 is not None
            mass = remaining_oil_molar_mass(
                oil,
                item.oil_volume_factors[0],
                item.total_gas_oil_ratio,
                item.tank_oil_density_kg_m3,
            )
            lines.append(
                f"| | separator at {item.stages[0][1] / 1e5:.1f} bar | "
                f"{item.tank_oil_density_kg_m3:.0f} | {mass:.0f} |"
            )
    lines += ["", "## Two kij values the book prints differently", ""]
    lines += [
        "Table 4.2 gives +0.017 for N2–CO2 and 0.010 for CO2–C7+; the worked oils",
        "(Tables 7.6 and 7.12) use -0.017 and 0.100, as here. Using Table 4.2 instead",
        "changes the bubble point by "
        + ", ".join(
            f"{printed_kij_effect(oil):+.2f} % ({oil.name})" for oil in oils.values()
        )
        + ".",
        "",
    ]
    return "\n".join(lines)


def read(path: Path) -> list[Row]:
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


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
