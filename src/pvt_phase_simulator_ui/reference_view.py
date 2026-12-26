"""The Second Model page: GERG-2008 beside the Peng-Robinson result.

``reference_model`` needs CoolProp, which has ready-made packages for Python 3.12
only, so it is imported inside the action. Without it this page says so and the
rest of the application is unaffected.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from importlib.util import find_spec
from typing import TYPE_CHECKING, Final, cast

import streamlit as st

from pvt_phase_simulator.eos.saturation_pressure import (
    SaturationKind,
    SaturationPressureResult,
    SaturationStatus,
)
from pvt_phase_simulator_ui.adapters import ScientificInputs
from pvt_phase_simulator_ui.context import session, unit_preferences
from pvt_phase_simulator_ui.learn import render_learn_panel
from pvt_phase_simulator_ui.state import (
    begin_result_attempt,
    failure_with_engine_reason,
    get_result,
    store_result,
    store_result_action_failure,
)
from pvt_phase_simulator_ui.units import UnitPreferences, pressure_from_pa
from pvt_phase_simulator_ui.views import (
    _action_inputs,
    _action_requirement,
    _calculate_operating_saturation,
    _kij_result_note,
    _show_action_failure,
    _stale,
)

if TYPE_CHECKING:
    from pvt_phase_simulator_ui.reference_model import ReferenceBoundary

LOGGER = logging.getLogger(__name__)

RESULT_NAME: Final = "reference"
ACTION_LABEL: Final = "COMPARE BOTH MODELS"
REFERENCE_ACTION_FAILURE: Final = (
    "The comparison stopped unexpectedly and did not return a result. Any earlier "
    "comparison was removed so it cannot be mistaken for the current calculation."
)
REFERENCE_UNAVAILABLE: Final = (
    "GERG-2008 is not available here because the CoolProp package is not "
    "installed. Every other page works without it."
)
INTRODUCTION: Final = (
    "Peng–Robinson is a short equation. GERG-2008 is a much longer one, made for "
    "natural gases and fitted to thousands of measurements. This page calculates "
    "the bubble and dew pressure of your mixture with both, at your temperature, to "
    "show how much the choice of model matters. Neither model is always closer to "
    "measurements: see the table below. Every other page uses Peng–Robinson only."
)


@dataclass(frozen=True, slots=True)
class Accuracy:
    """One row of the accuracy table: average errors in percent."""

    label: str
    peng_robinson: float
    gerg: float
    peng_robinson_unsolved: int
    gerg_unsolved: int
    states: int


#: tests/test_reference_model_study.py checks every number against
#: docs/investigations/reference_model_study.csv.
ACCURACY: Final[dict[str, Accuracy]] = {
    "two": Accuracy(
        "CO2, N2 or H2S with one other component: bubble",
        4.4,
        2.9,
        19,
        26,
        1521,
    ),
    "three": Accuracy(
        "Three-component mixtures with CO2: bubble",
        3.7,
        4.7,
        0,
        2,
        234,
    ),
    "two_dew": Accuracy(
        "CO2, N2 or H2S with one other component: dew",
        7.7,
        8.5,
        343,
        61,
        1139,
    ),
    "three_dew": Accuracy(
        "Three-component mixtures with CO2: dew",
        9.5,
        10.0,
        104,
        1,
        234,
    ),
    "hydrocarbon": Accuracy(
        "Methane + ethane or propane: bubble",
        1.0,
        1.5,
        0,
        0,
        40,
    ),
    "butane": Accuracy(
        "Methane + isobutane or n-butane: bubble",
        3.5,
        6.1,
        0,
        0,
        36,
    ),
}
ACCURACY_SUMMARY: Final = (
    "**GERG-2008** finds a dew pressure more often. It is closer on average for bubble "
    "pressures of two components when one of them is CO2, N2 or H2S. "
    "**Peng–Robinson** is closer on average for the other sets, and clearly so for "
    "methane + n-butane."
)
ACCURACY_NOTE: Final = (
    "PR is Peng–Robinson. Errors are average sizes on the states both models solve. "
    "Peng–Robinson bubble pressures of gas mixtures were tested with each paper "
    "left out of the kij fit. GERG-2008 may have been fitted to some of these "
    "measurements by its authors, so its numbers can be flattering. Dew pressures "
    "react strongly to tiny composition errors, so a few states dominate those "
    "averages. Details: "
    "docs/investigations/reference_model_study.md."
)


@dataclass(frozen=True, slots=True)
class ReferenceComparison:
    """Bubble then dew, with both models, for one submitted case."""

    peng_robinson: tuple[SaturationPressureResult, SaturationPressureResult]
    gerg: tuple[ReferenceBoundary, ReferenceBoundary]


def reference_model_available() -> bool:
    return find_spec("CoolProp") is not None


def calculate_comparison(inputs: ScientificInputs) -> ReferenceComparison:
    from pvt_phase_simulator_ui.reference_model import calculate_reference_boundary

    mixture = inputs.mixture()
    bubble, dew = _calculate_operating_saturation(inputs)
    return ReferenceComparison(
        (bubble, dew),
        (
            calculate_reference_boundary(
                mixture, inputs.temperature_k, SaturationKind.BUBBLE_POINT, bubble
            ),
            calculate_reference_boundary(
                mixture, inputs.temperature_k, SaturationKind.DEW_POINT, dew
            ),
        ),
    )


def _pressure_text(pressure_pa: float | None, units: UnitPreferences) -> str:
    if pressure_pa is None:
        return "No answer"
    return f"{pressure_from_pa(pressure_pa, units.pressure):.5g} {units.pressure.value}"


def _render_boundary(
    title: str,
    meaning: str,
    ours: SaturationPressureResult,
    reference: ReferenceBoundary,
    units: UnitPreferences,
) -> None:
    solved = ours.status is SaturationStatus.CONVERGED
    pressure = ours.pressure_pa if solved else None
    with st.container(border=True):
        st.subheader(title)
        st.caption(meaning)
        first, second, third = st.columns(3)
        first.metric("Peng–Robinson", _pressure_text(pressure, units))
        second.metric("GERG-2008", _pressure_text(reference.pressure_pa, units))
        if pressure is not None and reference.pressure_pa is not None:
            change = 100.0 * (reference.pressure_pa / pressure - 1.0)
            third.metric("GERG-2008 is", f"{change:+.1f} %")
        else:
            third.metric("GERG-2008 is", "–")
        if pressure is None:
            st.caption(
                "Peng–Robinson reports no pressure: "
                f"{ours.failure_reason or ours.status.value}"
            )
        if reference.pressure_pa is None:
            st.caption(f"GERG-2008 reports no pressure: {reference.reason}")


def _render_accuracy() -> None:
    st.subheader("How close is each model to measurements?")
    st.markdown(ACCURACY_SUMMARY)
    st.dataframe(
        {
            "Measured states": [row.label for row in ACCURACY.values()],
            "Error (PR)": [f"{row.peng_robinson:.1f} %" for row in ACCURACY.values()],
            "Error (GERG)": [f"{row.gerg:.1f} %" for row in ACCURACY.values()],
            "No answer (PR)": [
                f"{row.peng_robinson_unsolved} of {row.states}"
                for row in ACCURACY.values()
            ],
            "No answer (GERG)": [
                f"{row.gerg_unsolved} of {row.states}" for row in ACCURACY.values()
            ],
        },
        hide_index=True,
        width="stretch",
    )
    st.caption(ACCURACY_NOTE)


def render_reference_model(inputs: ScientificInputs | None) -> None:
    st.header("Second model (GERG-2008)")
    st.caption(INTRODUCTION)
    render_learn_panel("second_model")
    if not reference_model_available():
        st.warning(REFERENCE_UNAVAILABLE, icon=":material/info:")
        _render_accuracy()
        return
    action_inputs = _action_inputs(inputs)
    run = st.button(
        ACTION_LABEL,
        type="primary",
        disabled=action_inputs is None,
        icon=":material/play_arrow:",
    )
    _action_requirement(action_inputs)
    if run:
        assert action_inputs is not None
        begin_result_attempt(session(), RESULT_NAME)
        with st.status(
            "Calculating with both models; several components can take a minute…"
        ) as status:
            try:
                store_result(
                    session(),
                    RESULT_NAME,
                    calculate_comparison(action_inputs),
                    action_inputs,
                )
                status.update(label="Comparison complete", state="complete")
            except Exception as error:  # noqa: BLE001 - a safe application boundary
                LOGGER.exception("Unexpected failure in the GERG-2008 comparison")
                store_result_action_failure(
                    session(),
                    RESULT_NAME,
                    failure_with_engine_reason(REFERENCE_ACTION_FAILURE, error),
                )
                status.update(label="Comparison failed", state="error")
    raw = get_result(session(), RESULT_NAME)
    if raw is None:
        if not _show_action_failure(RESULT_NAME):
            st.info(f"No comparison yet. Press {ACTION_LABEL} above.")
    else:
        comparison = cast(ReferenceComparison, raw)
        _stale(RESULT_NAME, inputs)
        _kij_result_note(RESULT_NAME)
        units = unit_preferences()
        for title, meaning, ours, reference in (
            (
                "Bubble pressure",
                "Where the first gas bubble appears when a liquid is let down in "
                "pressure.",
                comparison.peng_robinson[0],
                comparison.gerg[0],
            ),
            (
                "Dew pressure",
                "Where the first drop of liquid appears when a gas is compressed. "
                "Close to critical, a gas can have two dew pressures: Peng–Robinson "
                "then reports none, and GERG-2008 shows the lower one.",
                comparison.peng_robinson[1],
                comparison.gerg[1],
            ),
        ):
            _render_boundary(title, meaning, ours, reference, units)
        st.caption(
            "A GERG-2008 pressure is shown only when both phases agree in pressure "
            "and fugacity to 0.01 %, the mixture passes a stability test, and the "
            "state is inside the range the model is made for (90 to 450 K, up to "
            "35 MPa). Near a critical point there may be no answer. "
            "These values are not part of the reports or exports."
        )
    _render_accuracy()
