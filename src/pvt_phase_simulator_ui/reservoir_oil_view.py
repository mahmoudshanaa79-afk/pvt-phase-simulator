"""The Reservoir Oil page: a real oil with C7+ and the three laboratory tests.

The page has its own inputs. It does not use the sidebar mixture, and it feeds no
other page, report or export. The calculations are in ``pvt_phase_simulator_oil``.
"""

from __future__ import annotations

import csv
import io
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, cast

import plotly.graph_objects as go  # type: ignore[import-untyped]
import streamlit as st

from pvt_phase_simulator_oil.characterization import (
    DEFAULT_GROUPS,
    DEFINED_COMPONENTS,
    MAXIMUM_GROUPS,
    OilAnalysis,
    OilComponent,
    OilInputError,
    analysis_from_percent,
    describe_oil,
)
from pvt_phase_simulator_oil.equilibrium import (
    BubblePoint,
    OilCalculationError,
    OilModel,
    match_methane_heavy_kij,
)
from pvt_phase_simulator_oil.lab_tests import (
    CUBIC_FEET_PER_BARREL,
    METRIC_STANDARD,
    ExpansionRow,
    LiberationResult,
    SeparatorResult,
    StandardConditions,
    api_gravity,
    constant_composition_expansion,
    differential_liberation,
    separator_test,
)
from pvt_phase_simulator_oil.reference_oils import ReferenceOil, reference_oils
from pvt_phase_simulator_ui.context import session, unit_preferences
from pvt_phase_simulator_ui.learn import render_learn_panel
from pvt_phase_simulator_ui.units import (
    UnitPreferences,
    pressure_from_pa,
    temperature_from_k,
)

LOGGER = logging.getLogger(__name__)

ACTION_LABEL: Final = "RUN LAB TESTS"
RESULT_KEY: Final = "reservoir_oil_report"
FAILURE_KEY: Final = "reservoir_oil_failure"
INPUTS_KEY: Final = "reservoir_oil_inputs"
OWN_OIL: Final = "own"
OIL_ACTION_FAILURE: Final = (
    "The laboratory tests stopped unexpectedly and did not return a result. Any "
    "earlier result was removed so it cannot be mistaken for the current oil."
)
INTRODUCTION: Final = (
    "The other pages use up to eight pure components. A real reservoir oil also has "
    "hundreds of heavy molecules, which a laboratory reports as one amount called "
    "C7+. This page splits C7+ into groups, then calculates the tests a PVT "
    "laboratory makes on an oil sample. It has its own inputs: the mixture in the "
    "sidebar is not used here."
)
UNTUNED_NOTE: Final = (
    "This bubble point is a prediction without tuning. On all three published oils "
    "on this page, that prediction is too low, by 8 to 10 %. On thirteen other "
    "published oils its average error is 6 %, and at worst it is 13.5 % too low. If "
    "you have a measured bubble point, enter it and match it."
)
LIMITS: Final = (
    "For black oils only: a gas condensate is refused. Not included: water, wax, "
    "asphaltenes and viscosity. The method is published (Pedersen, Christensen and "
    "Shaikh, 2024); see docs/RESERVOIR_OIL.md. These results are for learning and "
    "comparison, not for field decisions."
)


@dataclass(frozen=True, slots=True)
class Accuracy:
    """Average error sizes in percent, smallest and largest over the oils."""

    label: str
    oils: int
    published: tuple[float, float]
    matched: tuple[float, float] | None


#: Twelve heavy groups. tests/test_reservoir_oil_study.py checks every number
#: against docs/investigations/reservoir_oil_study.csv.
ACCURACY: Final[Mapping[tuple[str, str], Accuracy]] = {
    ("bubble", "bubble_pressure_bar"): Accuracy(
        "Bubble-point pressure", 3, (8.1, 10.2), None
    ),
    ("expansion", "relative_volume_above"): Accuracy(
        "Volume above the bubble point", 2, (0.6, 0.9), (0.2, 0.2)
    ),
    ("expansion", "relative_volume_below"): Accuracy(
        "Volume below the bubble point", 2, (2.3, 2.4), (0.2, 0.3)
    ),
    ("liberation", "oil_density_kg_m3"): Accuracy(
        "Oil density", 2, (0.9, 1.7), (0.9, 1.9)
    ),
    ("liberation", "oil_volume_factor"): Accuracy(
        "Bo, differential test", 2, (4.3, 5.1), (3.4, 4.3)
    ),
    ("liberation", "solution_gas_ratio"): Accuracy(
        "Rs, differential test", 2, (16.2, 33.8), (12.7, 29.1)
    ),
    ("separator", "separator_oil_volume_factor"): Accuracy(
        "Bo, separator test", 2, (0.2, 2.1), (0.6, 2.5)
    ),
    ("separator", "separator_total_gas_oil_ratio"): Accuracy(
        "Gas/oil ratio, separator test", 2, (0.6, 3.0), (0.9, 3.1)
    ),
}
ACCURACY_NOTE: Final = (
    "Average size of the error on each published oil, smallest to largest, with "
    "12 heavy groups. The weak point is Rs in the differential test, always too "
    "high here. Part of it depends on how the last step to atmospheric pressure is "
    "made, which the reports do not say. For the Core Laboratories oil the report's "
    "own numbers also disagree: its two tests cannot both be right about the gas. "
    "Every number: docs/investigations/reservoir_oil_study.md."
)


@dataclass(frozen=True, slots=True)
class OilCase:
    """Everything that decides a result, so a changed input is noticed."""

    oil: str
    light_percent: tuple[tuple[str, float], ...]
    plus_percent: float
    plus_molar_mass: float
    plus_density: float
    temperature_k: float
    measured_bubble_pa: float | None
    separator_temperature_k: float
    separator_pressure_pa: float
    groups: int
    match: bool


@dataclass(frozen=True, slots=True, eq=False)
class OilReport:
    case: OilCase
    components: tuple[OilComponent, ...]
    methane_heavy_kij: float
    bubble: BubblePoint
    expansion: tuple[ExpansionRow, ...]
    liberation: LiberationResult
    separators: tuple[SeparatorResult, ...]


def _starting_values() -> dict[str, float | int | str | bool]:
    """The form starts with the Core Laboratories analysis."""

    oil = reference_oils()["core_lab"]
    plus = oil.analysis.plus
    values: dict[str, float | int | str | bool] = {
        "oil_choice": "core_lab",
        "oil_groups": DEFAULT_GROUPS,
        "oil_match": True,
        "oil_plus": round(100.0 * plus.mole_fraction, 6),
        "oil_plus_mass": plus.molar_mass_g_mol,
        "oil_plus_density": plus.density_g_cm3,
        "oil_temperature_c": 100.0,
        "oil_bubble_bar": 0.0,
        "oil_separator_c": 25.0,
        "oil_separator_bar": 8.0,
    }
    for label in DEFINED_COMPONENTS:
        amount = oil.analysis.light.get(label, 0.0)
        values[f"oil_{label}"] = round(100.0 * amount, 6)
    return values


def _restore_inputs() -> None:
    """Streamlit forgets a page's inputs on another page; bring them back."""

    saved = cast(dict[str, object], session().get(INPUTS_KEY, {}))
    for key, value in _starting_values().items():
        if key not in st.session_state:
            st.session_state[key] = saved.get(key, value)


def _save_inputs() -> None:
    session()[INPUTS_KEY] = {
        key: st.session_state[key]
        for key in _starting_values()
        if key in st.session_state
    }


def _name(identifier: str) -> str:
    if identifier == OWN_OIL:
        return "My own analysis"
    return reference_oils()[identifier].name


def _analysis(case: OilCase) -> OilAnalysis:
    if case.oil != OWN_OIL:
        return reference_oils()[case.oil].analysis
    return analysis_from_percent(
        dict(case.light_percent),
        case.plus_percent,
        case.plus_molar_mass,
        case.plus_density,
    )


def calculate_report(case: OilCase) -> OilReport:
    """All three tests; at the laboratory's pressures for a published oil."""

    reference = None if case.oil == OWN_OIL else reference_oils()[case.oil]
    components = describe_oil(_analysis(case), case.groups)
    kij = 0.0
    if case.match:
        if case.measured_bubble_pa is None:
            raise OilInputError("There is no measured bubble point to match.")
        kij = match_methane_heavy_kij(
            components, case.temperature_k, case.measured_bubble_pa
        )
    model = OilModel(components, kij)
    bubble = model.bubble_point(case.temperature_k)
    standard: StandardConditions = METRIC_STANDARD
    expansion_steps: Sequence[float] = ()
    liberation_steps: Sequence[float] = ()
    trains: Sequence[Sequence[tuple[float, float]]] = ()
    if reference is not None:
        standard = reference.standard
        expansion_steps = [pressure for pressure, _ in reference.expansion]
        liberation_steps = [step.pressure_pa for step in reference.liberation]
        trains = [item.stages for item in reference.separators]
    if not expansion_steps:
        shares = (2.0, 1.6, 1.3, 1.1, 1.0, 0.95, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3)
        expansion_steps = [bubble.pressure_pa * share for share in shares]
    if not liberation_steps:
        steps = (1.5, 1.25, 1.0, 0.85, 0.7, 0.55, 0.4, 0.25, 0.1)
        liberation_steps = [bubble.pressure_pa * share for share in steps]
    if reference is None:
        tank = (standard.temperature_k, standard.pressure_pa)
        first = (case.separator_temperature_k, case.separator_pressure_pa)
        trains = [(first, tank)]
    _, expansion = constant_composition_expansion(
        model, case.temperature_k, expansion_steps
    )
    return OilReport(
        case,
        components,
        kij,
        bubble,
        expansion,
        differential_liberation(model, case.temperature_k, liberation_steps, standard),
        tuple(
            separator_test(model, case.temperature_k, stages, standard)
            for stages in trains
        ),
    )


# Inputs ------------------------------------------------------------------------


def _own_inputs() -> None:
    st.caption(
        "Enter mol % as in a laboratory report; they must add up to 100. The first "
        "values are those of the Core Laboratories report."
    )
    columns = st.columns(4)
    for index, label in enumerate(DEFINED_COMPONENTS):
        columns[index % 4].number_input(
            f"{label} (mol %)",
            min_value=0.0,
            max_value=100.0,
            step=0.1,
            format="%.2f",
            key=f"oil_{label}",
        )
    columns = st.columns(3)
    columns[0].number_input(
        "C7+ (mol %)",
        min_value=0.0,
        max_value=100.0,
        step=0.1,
        format="%.2f",
        key="oil_plus",
    )
    columns[1].number_input(
        "C7+ molar mass (g/mol)",
        min_value=95.0,
        max_value=500.0,
        step=1.0,
        format="%.1f",
        key="oil_plus_mass",
        help="The most uncertain number of an oil analysis: errors of several "
        "percent are common.",
    )
    columns[2].number_input(
        "C7+ density at 15 °C (g/cm³)",
        min_value=0.6,
        max_value=1.1,
        step=0.001,
        format="%.4f",
        key="oil_plus_density",
    )
    columns = st.columns(4)
    columns[0].number_input(
        "Reservoir temperature (°C)",
        min_value=10.0,
        max_value=200.0,
        step=1.0,
        format="%.1f",
        key="oil_temperature_c",
    )
    columns[1].number_input(
        "Measured bubble point (bar)",
        min_value=0.0,
        max_value=1000.0,
        step=1.0,
        format="%.1f",
        key="oil_bubble_bar",
        help="Leave 0 if it was not measured. The bubble point is then "
        "predicted, not matched.",
    )
    columns[2].number_input(
        "Separator temperature (°C)",
        min_value=5.0,
        max_value=150.0,
        step=1.0,
        format="%.1f",
        key="oil_separator_c",
    )
    columns[3].number_input(
        "Separator pressure (bar)",
        min_value=1.1,
        max_value=150.0,
        step=1.0,
        format="%.1f",
        key="oil_separator_bar",
    )


def _number(key: str) -> float:
    return float(st.session_state[key])


def _published_facts(oil: ReferenceOil, units: UnitPreferences) -> None:
    analysis = oil.analysis
    heavy = analysis.plus.mole_fraction + sum(c.mole_fraction for c in analysis.cuts)
    temperature = temperature_from_k(oil.temperature_k, units.temperature)
    pressure = pressure_from_pa(oil.bubble_pressure_pa, units.pressure)
    st.markdown(
        f"Methane {100 * analysis.light['C1']:.1f} mol %, C7+ {100 * heavy:.1f} "
        f"mol %. Reservoir temperature {temperature:.1f} {units.temperature.value}, "
        f"measured bubble point {pressure:.4g} {units.pressure.value}."
    )
    st.caption(f"Source: {oil.source}.")


def _controls(units: UnitPreferences) -> OilCase:
    _restore_inputs()
    choice = str(
        st.selectbox(
            "Oil",
            options=[*reference_oils(), OWN_OIL],
            format_func=_name,
            key="oil_choice",
        )
    )
    reference = None if choice == OWN_OIL else reference_oils()[choice]
    if reference is None:
        _own_inputs()
    else:
        _published_facts(reference, units)
    unmeasured = reference is None and _number("oil_bubble_bar") <= 0.0
    st.toggle(
        "Match the measured bubble point",
        key="oil_match",
        disabled=unmeasured,
        help="Changes one number, the kij of methane with the heavy groups, until "
        "the calculated bubble point equals the measured one. Off: only published "
        "constants.",
    )
    with st.expander("Advanced: number of heavy groups"):
        st.slider(
            "Heavy groups", min_value=3, max_value=MAXIMUM_GROUPS, key="oil_groups"
        )
        st.caption(
            "12 follows the method's recommendation for comparing with laboratory "
            "data, and gives nearly the same bubble point as no grouping at all. "
            "With 3 groups the differential test comes closer to these reports, but "
            "that is one error partly hiding another."
        )
    groups = int(st.session_state["oil_groups"])
    match = bool(st.session_state["oil_match"]) and not unmeasured
    if reference is not None:
        case = OilCase(
            choice,
            (),
            0.0,
            0.0,
            0.0,
            reference.temperature_k,
            reference.bubble_pressure_pa,
            0.0,
            0.0,
            groups,
            match,
        )
    else:
        bubble = _number("oil_bubble_bar")
        amounts = ((label, _number(f"oil_{label}")) for label in DEFINED_COMPONENTS)
        case = OilCase(
            choice,
            tuple(item for item in amounts if item[1] > 0.0),
            _number("oil_plus"),
            _number("oil_plus_mass"),
            _number("oil_plus_density"),
            _number("oil_temperature_c") + 273.15,
            bubble * 1.0e5 if bubble > 0.0 else None,
            _number("oil_separator_c") + 273.15,
            _number("oil_separator_bar") * 1.0e5,
            groups,
            match,
        )
    _save_inputs()
    return case


# Results -----------------------------------------------------------------------


def _metrics(report: OilReport, units: UnitPreferences) -> None:
    case = report.case
    pressure = report.bubble.pressure_pa
    saturated = min(
        report.liberation.rows, key=lambda row: abs(row.pressure_pa - pressure)
    )
    first, second, third, fourth = st.columns(4)
    first.metric(
        "Bubble point",
        f"{pressure_from_pa(pressure, units.pressure):.4g} {units.pressure.value}",
    )
    second.metric(
        "Oil density there", f"{report.bubble.liquid.density_kg_m3:.0f} kg/m³"
    )
    third.metric("Bo there", f"{saturated.oil_volume_factor:.3f}")
    fourth.metric("Rs there", f"{saturated.solution_gas_ratio:.0f} m³/m³")
    st.caption(
        "Bo: volume of oil in the reservoir for each volume of oil left at the "
        "surface. Rs: gas that comes out of it, here "
        f"{saturated.solution_gas_ratio * CUBIC_FEET_PER_BARREL:.0f} scf/bbl. "
        "Both from the differential test."
    )
    if case.match:
        st.info(
            "The bubble point was matched, not predicted: kij of methane with the "
            f"heavy groups = {report.methane_heavy_kij:.4f}. Everything else is a "
            "prediction.",
            icon=":material/tune:",
        )
        return
    if case.measured_bubble_pa is not None:
        change = 100.0 * (pressure / case.measured_bubble_pa - 1.0)
        measured = pressure_from_pa(case.measured_bubble_pa, units.pressure)
        st.markdown(
            f"Measured bubble point: {measured:.4g} {units.pressure.value}. "
            f"The calculated one differs by {change:+.1f} %."
        )
    st.info(UNTUNED_NOTE, icon=":material/info:")


def _figure(
    title: str,
    y_title: str,
    units: UnitPreferences,
    calculated: Sequence[tuple[float, float]],
    measured: Sequence[tuple[float, float]],
) -> go.Figure:
    figure = go.Figure()
    points = sorted(calculated)
    figure.add_trace(
        go.Scatter(
            x=[pressure_from_pa(pressure, units.pressure) for pressure, _ in points],
            y=[value for _, value in points],
            mode="lines" if measured else "lines+markers",
            name="Calculated",
        )
    )
    if measured:
        figure.add_trace(
            go.Scatter(
                x=[
                    pressure_from_pa(pressure, units.pressure)
                    for pressure, _ in measured
                ],
                y=[value for _, value in measured],
                mode="markers",
                marker={"symbol": "circle-open", "size": 9, "line": {"width": 2}},
                name="Measured",
            )
        )
    figure.update_layout(
        title=title,
        xaxis_title=f"Pressure ({units.pressure.value})",
        yaxis_title=y_title,
        showlegend=True,
        legend={"orientation": "h", "yanchor": "top", "y": -0.25, "x": 0.0},
        margin={"t": 56, "b": 96},
    )
    return figure


def _charts(
    report: OilReport, reference: ReferenceOil | None, units: UnitPreferences
) -> None:
    rows = report.liberation.rows
    steps = reference.liberation if reference else ()
    figures = (
        (
            "oil_volume_chart",
            _figure(
                "Constant composition expansion",
                "Volume / volume at bubble point (-)",
                units,
                [(row.pressure_pa, row.relative_volume) for row in report.expansion],
                reference.expansion if reference else (),
            ),
        ),
        (
            "oil_bo_chart",
            _figure(
                "Differential test: Bo",
                "Oil volume factor Bo (-)",
                units,
                [(row.pressure_pa, row.oil_volume_factor) for row in rows],
                [(step.pressure_pa, step.oil_volume_factor) for step in steps],
            ),
        ),
        (
            "oil_rs_chart",
            _figure(
                "Differential test: Rs",
                "Gas in solution Rs (m³/m³)",
                units,
                [(row.pressure_pa, row.solution_gas_ratio) for row in rows],
                [(step.pressure_pa, step.solution_gas_ratio) for step in steps],
            ),
        ),
        (
            "oil_density_chart",
            _figure(
                "Differential test: oil density",
                "Oil density (kg/m³)",
                units,
                [(row.pressure_pa, row.oil_density_kg_m3) for row in rows],
                [(step.pressure_pa, step.oil_density_kg_m3) for step in steps],
            ),
        ),
    )
    for start in (0, 2):
        pair = figures[start : start + 2]
        for column, (key, figure) in zip(st.columns(2), pair, strict=True):
            column.plotly_chart(figure, width="stretch", height=400, key=key)


def _separator_table(
    report: OilReport, reference: ReferenceOil | None, units: UnitPreferences
) -> None:
    st.subheader("Separator test")
    if not report.separators:
        st.caption("This report has no separator test to compare with.")
        return
    st.caption(
        "The oil goes through separators to the stock tank, as in the field. Bo and "
        "the gas/oil ratio differ from the differential test because the gas leaves "
        "in another way."
    )
    measured = reference.separators if reference else ()
    if measured:
        pressures = [item.stages[0][1] for item in measured]
    else:
        pressures = [report.case.separator_pressure_pa]
    table: dict[str, list[str]] = {
        f"First separator ({units.pressure.value})": [
            f"{pressure_from_pa(value, units.pressure):.4g}" for value in pressures
        ],
        "Bo": [f"{item.oil_volume_factors[0]:.3f}" for item in report.separators],
        "Gas/oil ratio (m³/m³)": [
            f"{item.total_gas_oil_ratio:.1f}" for item in report.separators
        ],
        "Tank oil (°API)": [
            f"{api_gravity(item.tank_oil_density_kg_m3):.1f}"
            for item in report.separators
        ],
    }
    if measured:
        table["Bo measured"] = [
            f"{item.oil_volume_factors[0]:.3f}" for item in measured
        ]
        table["Gas/oil ratio measured"] = [
            f"{item.total_gas_oil_ratio:.1f}" for item in measured
        ]
        table["°API measured"] = [
            "–"
            if item.tank_oil_density_kg_m3 is None
            else f"{api_gravity(item.tank_oil_density_kg_m3):.1f}"
            for item in measured
        ]
    st.dataframe(table, hide_index=True, width="stretch")


def _optional(value: float | None, digits: int) -> str:
    return "–" if value is None else f"{value:.{digits}f}"


def _tables(report: OilReport, units: UnitPreferences) -> None:
    rows = report.liberation.rows
    parts = report.components
    with st.expander("All calculated numbers"):
        st.markdown("**Differential test**")
        st.dataframe(
            {
                f"Pressure ({units.pressure.value})": [
                    f"{pressure_from_pa(row.pressure_pa, units.pressure):.5g}"
                    for row in rows
                ],
                "Bo": [f"{row.oil_volume_factor:.3f}" for row in rows],
                "Rs (m³/m³)": [f"{row.solution_gas_ratio:.1f}" for row in rows],
                "Oil density (kg/m³)": [f"{row.oil_density_kg_m3:.0f}" for row in rows],
                "Gas Z": [_optional(row.gas_z_factor, 3) for row in rows],
                "Bg": [_optional(row.gas_volume_factor, 5) for row in rows],
                "Gas gravity": [_optional(row.gas_gravity, 3) for row in rows],
            },
            hide_index=True,
            width="stretch",
        )
        st.markdown("**The oil as the equation of state sees it**")
        st.dataframe(
            {
                "Component": [item.label for item in parts],
                "mol %": [f"{100 * item.mole_fraction:.3f}" for item in parts],
                "Tc (K)": [f"{item.critical_temperature_k:.1f}" for item in parts],
                "Pc (bar)": [
                    f"{item.critical_pressure_pa / 1e5:.2f}" for item in parts
                ],
                "Acentric factor": [f"{item.acentric_factor:.3f}" for item in parts],
                "Molar mass (g/mol)": [
                    f"{item.molar_mass_g_mol:.1f}" for item in parts
                ],
                "Volume shift (cm³/mol)": [
                    f"{1e6 * item.volume_shift_m3_mol:.2f}" for item in parts
                ],
            },
            hide_index=True,
            width="stretch",
        )
        st.download_button(
            "Save results (CSV)",
            data=report_csv(report),
            file_name="openphase-reservoir-oil.csv",
            mime="text/csv",
            on_click="ignore",
            icon=":material/download:",
        )


_LIBERATION_COLUMNS: Final = (
    "oil_volume_factor",
    "solution_gas_ratio",
    "oil_density_kg_m3",
    "gas_z_factor",
    "gas_volume_factor",
    "gas_gravity",
)


def report_csv(report: OilReport) -> bytes:
    """Every calculated number in SI units, one per line."""

    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(("test", "pressure_pa", "quantity", "value"))

    def add(test: str, pressure: float | None, quantity: str, value: object) -> None:
        if value is not None:
            where = "" if pressure is None else repr(float(pressure))
            writer.writerow((test, where, quantity, value))

    case, bubble = report.case, report.bubble
    add("input", None, "oil", case.oil)
    add("input", None, "heavy_groups", case.groups)
    add("input", None, "temperature_k", case.temperature_k)
    add("input", None, "bubble_point_matched", case.match)
    add("input", None, "methane_heavy_kij", report.methane_heavy_kij)
    density = float(bubble.liquid.density_kg_m3)
    add("bubble point", bubble.pressure_pa, "oil_density_kg_m3", density)
    for row in report.expansion:
        for name in ("relative_volume", "liquid_volume_fraction", "y_function"):
            add("expansion", row.pressure_pa, name, getattr(row, name))
    for step in report.liberation.rows:
        for name in _LIBERATION_COLUMNS:
            add("differential", step.pressure_pa, name, getattr(step, name))
    for number, train in enumerate(report.separators, start=1):
        test = f"separator {number}"
        add(test, None, "oil_volume_factor", train.oil_volume_factors[0])
        add(test, None, "total_gas_oil_ratio", train.total_gas_oil_ratio)
        add(test, None, "tank_oil_density_kg_m3", train.tank_oil_density_kg_m3)
    return stream.getvalue().encode("utf-8")


def _range(values: tuple[float, float] | None) -> str:
    if values is None:
        return "matched"
    low, high = values
    return f"{low:.1f} %" if low == high else f"{low:.1f} to {high:.1f} %"


def _render_accuracy() -> None:
    st.subheader("How close is it to real laboratory reports?")
    st.dataframe(
        {
            "Quantity": [row.label for row in ACCURACY.values()],
            "Oils": [str(row.oils) for row in ACCURACY.values()],
            "Error, no tuning": [_range(row.published) for row in ACCURACY.values()],
            "Error, bubble point matched": [
                _range(row.matched) for row in ACCURACY.values()
            ],
        },
        hide_index=True,
        width="stretch",
    )
    st.caption(ACCURACY_NOTE)


def render_reservoir_oil() -> None:
    st.header("Reservoir oil")
    st.caption(INTRODUCTION)
    render_learn_panel("reservoir_oil")
    units = unit_preferences()
    case = _controls(units)
    state = session()
    if st.button(ACTION_LABEL, type="primary", icon=":material/play_arrow:"):
        state.pop(RESULT_KEY, None)
        state.pop(FAILURE_KEY, None)
        with st.spinner("Calculating the laboratory tests…"):
            try:
                state[RESULT_KEY] = calculate_report(case)
            except (OilInputError, OilCalculationError) as error:
                state[FAILURE_KEY] = f"No result: {error}"
            except Exception:  # noqa: BLE001 - a safe application boundary
                LOGGER.exception("Unexpected failure in the reservoir-oil tests")
                state[FAILURE_KEY] = OIL_ACTION_FAILURE
    report = cast(OilReport | None, state.get(RESULT_KEY))
    failure = state.get(FAILURE_KEY)
    if failure:
        st.error(str(failure), icon=":material/error:")
    elif report is None:
        st.info(f"No result yet. Press {ACTION_LABEL} above.")
    else:
        if report.case != case:
            st.warning(
                "The inputs changed. The results below belong to the earlier inputs; "
                f"press {ACTION_LABEL} to update them.",
                icon=":material/history:",
            )
        shown = report.case.oil
        reference = None if shown == OWN_OIL else reference_oils()[shown]
        st.subheader(_name(shown))
        _metrics(report, units)
        _charts(report, reference, units)
        _separator_table(report, reference, units)
        _tables(report, units)
    _render_accuracy()
    st.caption(LIMITS)
