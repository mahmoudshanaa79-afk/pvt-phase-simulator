"""Regression tests for the bugs found by the December 2026 application check."""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

import plotly.graph_objects as go  # type: ignore[import-untyped]
import pytest
from streamlit.testing.v1 import AppTest

from pvt_phase_simulator.eos.critical_point import solve_mixture_critical_point
from pvt_phase_simulator.eos.fitted_kij import FittedGasInteractions
from pvt_phase_simulator.eos.flash import calculate_two_phase_flash
from pvt_phase_simulator.fluid_models import FluidMixture, MixtureComponent
from pvt_phase_simulator_ui import adapters, critical_start, exports, views
from pvt_phase_simulator_ui.adapters import (
    run_validated_flash,
    validate_scientific_inputs,
)
from pvt_phase_simulator_ui.case_files import COMPOSITION_KEYS
from pvt_phase_simulator_ui.envelope_extension import trace_extended_envelope
from pvt_phase_simulator_ui.volume_translation_view import phase_volume_rows

ROOT = Path(__file__).resolve().parents[1]
ENVELOPE_PAGE = ROOT / "src" / "pvt_phase_simulator_ui" / "pages" / "phase_envelope.py"
#: Methane, ethane, propane, isobutane, n-butane, CO2, N2, H2S in mol %.
SOUR = (80.0, 5.0, 2.0, 0.0, 0.0, 8.0, 2.0, 3.0)
METHANE_CO2 = (60.0, 0.0, 0.0, 0.0, 0.0, 40.0, 0.0, 0.0)
CO2_LIMIT_K = 216.6


def test_absent_components_are_left_out_of_a_gas_case_without_changing_it() -> None:
    inputs = validate_scientific_inputs(SOUR, 230.0, 5.0)
    assert inputs.component_names == (
        "Methane",
        "Ethane",
        "Propane",
        "Carbon dioxide",
        "Nitrogen",
        "Hydrogen sulfide",
    )
    # The input, and so a saved case, still holds all eight amounts.
    assert inputs.composition_mol_percent == SOUR
    everything = FluidMixture(
        tuple(
            MixtureComponent(component, value / 100.0)
            for component, value in zip(adapters.ALL_COMPONENTS, SOUR, strict=True)
        )
    )
    listed = calculate_two_phase_flash(
        everything, 230.0, 5.0e6, FittedGasInteractions.for_mixture(everything)
    )
    sent = calculate_two_phase_flash(
        inputs.mixture(), 230.0, 5.0e6, inputs.binary_interactions()
    )
    assert sent.vapor_fraction == pytest.approx(listed.vapor_fraction, rel=1e-9)
    assert listed.liquid_phase is not None and sent.liquid_phase is not None
    kept = [listed.liquid_phase.composition[i] for i in inputs.component_indices]
    assert sent.liquid_phase.composition == pytest.approx(kept, rel=1e-9)


@pytest.mark.parametrize(
    ("composition", "count"),
    (((50.0, 0.0, 50.0), 3), ((50.0, 0.0, 0.0, 0.0, 50.0), 5)),
)
def test_a_case_without_gases_still_lists_its_zero_amounts(
    composition: tuple[float, ...], count: int
) -> None:
    inputs = validate_scientific_inputs(composition, 300.0, 5.0)
    assert inputs.component_names == adapters.ALL_COMPONENT_NAMES[:count]


def test_exported_components_match_the_exported_phase_compositions() -> None:
    inputs, result = run_validated_flash(SOUR, 230.0, 5.0)
    document = exports.build_export_document(inputs, flash_result=result)
    listed = document["case"]["components"]  # type: ignore[index]
    assert [item["name"] for item in listed] == list(inputs.component_names)
    assert [item["composition_mol_percent"] for item in listed] == [
        value for value in SOUR if value > 0.0
    ]
    assert result.liquid_phase is not None
    assert len(result.liquid_phase.composition) == len(listed)


def test_the_flash_helper_never_drops_the_gas_interactions() -> None:
    inputs, result = run_validated_flash(SOUR, 230.0, 5.0)
    assert result == calculate_two_phase_flash(
        inputs.mixture(), 230.0, 5.0e6, inputs.binary_interactions()
    )
    without = calculate_two_phase_flash(inputs.mixture(), 230.0, 5.0e6)
    assert result.vapor_fraction != without.vapor_fraction


def test_critical_starts_stay_inside_the_carbon_dioxide_limit() -> None:
    inputs = validate_scientific_inputs(METHANE_CO2, 240.0, 5.0)
    mixture = inputs.mixture()
    free = critical_start.start_temperatures_k(mixture)
    limited = critical_start.start_temperatures_k(
        mixture, inputs.minimum_model_temperature_k
    )
    assert len(free) == len(critical_start.START_FRACTIONS)
    assert max(free) < CO2_LIMIT_K  # every former start was refused by the engine
    assert limited == (CO2_LIMIT_K + critical_start.MINIMUM_TEMPERATURE_MARGIN_K,)


def test_the_critical_point_of_methane_and_carbon_dioxide_is_found() -> None:
    inputs = validate_scientific_inputs(METHANE_CO2, 240.0, 5.0)
    search = critical_start.find_critical_point(
        inputs.mixture(),
        inputs.temperature_k,
        inputs.pressure_pa,
        binary_interactions=inputs.binary_interactions(),
        minimum_temperature_k=inputs.minimum_model_temperature_k,
    )
    assert search.result.status.value == "converged"
    assert search.attempts[-1].start != critical_start.SUBMITTED_STATE
    # Solving from the end of either extended branch gives the same point.
    extension = trace_extended_envelope(
        inputs.mixture(),
        inputs.temperature_k,
        inputs.binary_interactions(),
        inputs.minimum_model_temperature_k,
    )
    assert extension.both_reached_critical_region
    for branch in (extension.bubble, extension.dew):
        end = branch.points[-1]
        again = solve_mixture_critical_point(
            inputs.mixture(),
            end.temperature_k,
            end.pressure_pa,
            binary_interactions=inputs.binary_interactions(),
        )
        assert again.status.value == "converged"
        assert again.temperature_k == pytest.approx(
            search.result.temperature_k, abs=1e-3
        )
        assert again.pressure_pa == pytest.approx(search.result.pressure_pa, rel=1e-5)


@pytest.mark.parametrize("operating_temperature_k", (CO2_LIMIT_K, 240.0))
def test_no_extension_start_is_below_the_carbon_dioxide_limit(
    operating_temperature_k: float,
) -> None:
    inputs = validate_scientific_inputs(METHANE_CO2, operating_temperature_k, 5.0)
    extension = trace_extended_envelope(
        inputs.mixture(),
        operating_temperature_k,
        inputs.binary_interactions(),
        inputs.minimum_model_temperature_k,
    )
    for branch in (extension.bubble, extension.dew):
        for attempt in branch.attempts:
            assert attempt.start_temperature_k > CO2_LIMIT_K
            assert attempt.termination_reason != "start_rejected"
    assert extension.dew.reached_critical_region


def test_volume_translation_names_a_component_that_is_present() -> None:
    _, result = run_validated_flash(METHANE_CO2, 240.0, 5.0)
    with pytest.raises(ValueError, match="Carbon dioxide"):
        phase_volume_rows(result)


def test_a_long_component_list_in_a_chart_title_is_wrapped_and_complete() -> None:
    names = "/".join(adapters.ALL_COMPONENT_NAMES)
    figure = go.Figure(layout={"title": {"text": f"Phase Envelope — {names}"}})
    title = views._responsive_title(figure).layout.title.text
    head, detail = title.split("<br>", 1)
    assert head == "Phase Envelope"
    lines = re.sub("</?span[^>]*>", "", detail).split("<br>")
    assert "".join(lines) == names
    assert len(lines) == 2
    assert all(len(line) <= views.TITLE_DETAIL_LINE_LENGTH for line in lines)


def _short_envelope(inputs: adapters.ScientificInputs) -> object:
    settings = views.EnvelopeContinuationSettings(
        target_temperature_k=280.0, initial_temperature_step_k=5.0, maximum_points=2
    )
    return views.calculate_phase_envelope(
        inputs.mixture(), settings, settings, 270.0, 270.0
    )


def _envelope_app(monkeypatch: pytest.MonkeyPatch, envelope: object) -> AppTest:
    monkeypatch.setattr(views, "_calculate_envelope", envelope)
    monkeypatch.setattr(views, "_calculate_extended_envelope", lambda _inputs: None)
    monkeypatch.setattr(views, "_calculate_operating_saturation", lambda _inputs: None)
    app = AppTest.from_file(ROOT / "streamlit_app.py", default_timeout=120).run()
    _press(app, "RUN FLASH")
    app.switch_page(ENVELOPE_PAGE).run()
    _press(app, "RUN PHASE ENVELOPE")
    return app


def _press(app: AppTest, label: str) -> None:
    next(item for item in app.button if item.label == label).click()
    app.run()


def test_a_stale_envelope_does_not_locate_the_new_operating_point(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _envelope_app(monkeypatch, _short_envelope)
    assert any("Operating point:" in item.value for item in app.info)
    for key, value in zip(COMPOSITION_KEYS, (10.0, 0.0, 90.0), strict=False):
        app.number_input(key=key).set_value(value)
    _press(app, "RUN FLASH")
    app.switch_page(ENVELOPE_PAGE).run()
    assert not app.exception
    assert any("Stale result" in item.value for item in app.warning)
    assert not any("Operating point:" in item.value for item in app.info)


def test_an_envelope_without_points_shows_the_solver_reasons(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def empty(inputs: adapters.ScientificInputs) -> object:
        settings = views.EnvelopeContinuationSettings(
            target_temperature_k=1010.0,
            initial_temperature_step_k=5.0,
            maximum_points=2,
        )
        return views.calculate_phase_envelope(
            inputs.mixture(), settings, settings, 1000.0, 1000.0
        )

    app = _envelope_app(monkeypatch, empty)
    result = app.session_state["results"]["envelope"]
    assert not result.bubble_branch.points and not result.dew_branch.points
    assert not app.exception
    assert not app.error  # formerly "the application encountered an unexpected error"
    assert views.EMPTY_ENVELOPE_NOTE in [item.value for item in app.warning]
    details = " ".join(
        str(value) for frame in app.dataframe for value in frame.value.to_numpy().flat
    )
    assert result.bubble_branch.termination_message in details
    assert result.dew_branch.termination_message in details


def test_a_missing_branch_is_explained_above_the_chart_not_over_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def dew_only(inputs: adapters.ScientificInputs) -> object:
        result = _short_envelope(inputs)
        bubble = dataclasses.replace(
            result.bubble_branch,  # type: ignore[attr-defined]
            points=(),
            termination_message="No trustworthy bracket was found.",
        )
        return dataclasses.replace(result, bubble_branch=bubble)  # type: ignore[type-var]

    app = _envelope_app(monkeypatch, dew_only)
    assert not app.exception and not app.error
    notes = [item.value for item in app.warning if "not plotted" in item.value]
    assert len(notes) == 1
    assert notes[0].startswith("Bubble branch not plotted — ")
    assert notes[0].endswith("No trustworthy bracket was found.")
