"""Isobutane and n-butane as optional app components (plan step 5 (a)).

A case without them must stay exactly the three-component case; a case with
them must reach the engine, the files and the exports in the right order, with
the accuracy note beside it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from pvt_phase_simulator.eos.critical_point import solve_mixture_critical_point
from pvt_phase_simulator.eos.flash import calculate_two_phase_flash
from pvt_phase_simulator.experimental_validation import COMPONENT_OBJECTS
from pvt_phase_simulator.fluid_models import METHANE, FluidMixture, MixtureComponent
from pvt_phase_simulator_ui import adapters, case_files
from pvt_phase_simulator_ui.adapters import (
    InputValidationError,
    validate_scientific_inputs,
)
from pvt_phase_simulator_ui.exports import build_export_document
from pvt_phase_simulator_ui.model_scope import load_model_scope
from pvt_phase_simulator_ui.reports import export_engineering_report_html
from pvt_phase_simulator_ui.state import initialize_session
from pvt_phase_simulator_ui.volume_translation_view import phase_volume_rows

ROOT = Path(__file__).resolve().parents[1]
SUMMARY = ROOT / "docs/validation/module17_vle_validation_summary.json"
FIVE = (60.0, 0.0, 0.0, 10.0, 30.0)


def test_zero_butanes_are_exactly_the_three_component_case() -> None:
    three = validate_scientific_inputs((50.0, 0.0, 50.0), 300.0, 5.0)
    five = validate_scientific_inputs((50.0, 0.0, 50.0, 0.0, 0.0), 300.0, 5.0)
    assert five == three
    assert five.signature == three.signature
    assert five.component_names == ("Methane", "Ethane", "Propane")
    assert not five.uses_butanes


def test_butanes_reach_the_engine_in_order() -> None:
    inputs = validate_scientific_inputs(FIVE, 300.0, 5.0, kij=(0.0, 0.01, 0.0))
    assert inputs.uses_butanes
    assert inputs.component_names == adapters.ALL_COMPONENT_NAMES[:5]
    mixture = inputs.mixture()
    assert [item.component for item in mixture.components] == list(
        adapters.ALL_COMPONENTS[:5]
    )
    assert [item.mole_fraction for item in mixture.components] == [
        0.6,
        0.0,
        0.0,
        0.1,
        0.3,
    ]
    # The only kij entered is for a pair that is absent, so none is used.
    assert inputs.binary_interactions() is None


def test_the_flash_equals_the_engine_on_the_plain_binary() -> None:
    inputs = validate_scientific_inputs((60.0, 0.0, 0.0, 0.0, 40.0), 300.0, 5.0)
    app = calculate_two_phase_flash(
        inputs.mixture(), inputs.temperature_k, inputs.pressure_pa
    )
    binary = calculate_two_phase_flash(
        FluidMixture(
            (
                MixtureComponent(METHANE, 0.6),
                MixtureComponent(COMPONENT_OBJECTS["n_butane"], 0.4),
            )
        ),
        300.0,
        5.0e6,
    )
    assert app.phase_state == binary.phase_state
    assert app.phase_state.value == "two_phase"
    assert app.vapor_fraction == pytest.approx(binary.vapor_fraction, rel=1e-8)
    assert app.vapor_phase is not None and binary.vapor_phase is not None
    assert app.vapor_phase.composition[4] == pytest.approx(
        binary.vapor_phase.composition[1], rel=1e-8
    )


@pytest.mark.parametrize(
    ("temperature_k", "pressure_pa", "status"),
    ((340.0, 11.0e6, "converged"), (300.0, 5.0e6, "line_search_failed")),
)
def test_absent_components_do_not_change_the_critical_solver(
    temperature_k: float, pressure_pa: float, status: str
) -> None:
    """A distant start fails, and is reported so, with or without the zeros."""

    inputs = validate_scientific_inputs(FIVE, 300.0, 5.0)
    plain = FluidMixture(
        tuple(item for item in inputs.mixture().components if item.mole_fraction > 0.0)
    )
    with_zeros = solve_mixture_critical_point(
        inputs.mixture(), temperature_k, pressure_pa
    )
    without = solve_mixture_critical_point(plain, temperature_k, pressure_pa)
    assert with_zeros.status.value == without.status.value == status
    assert with_zeros.temperature_k == pytest.approx(without.temperature_k, rel=1e-9)
    assert with_zeros.pressure_pa == pytest.approx(without.pressure_pa, rel=1e-9)


def test_a_user_kij_says_that_the_butane_pairs_stay_at_zero() -> None:
    inputs = validate_scientific_inputs(
        (50.0, 0.0, 40.0, 0.0, 10.0), 300.0, 5.0, kij=(0.0, 0.0021, 0.0)
    )
    assert inputs.binary_interaction_assumption == (
        "user-supplied kij: C1–C3 = +0.0021, butane pairs = 0"
    )


@pytest.mark.parametrize("values", (FIVE[:4], (*FIVE, 0.0)))
def test_other_component_counts_are_refused(values: tuple[float, ...]) -> None:
    with pytest.raises(InputValidationError, match="are required"):
        validate_scientific_inputs(values, 300.0, 5.0)


def test_the_accuracy_note_matches_the_record() -> None:
    systems = {
        item["system_id"]: item
        for item in json.loads(SUMMARY.read_text(encoding="utf-8"))["systems"]
    }
    aard = {
        key: value["production_selected_bubble_metrics"]["pressure_aard_percent"]
        for key, value in systems.items()
    }
    note = adapters.BUTANE_NOTE
    assert f"{aard['ch4_ic4']:.1f} % (isobutane)" in note
    assert f"{aard['ch4_nc4']:.1f} % (n-butane)" in note
    assert f"{aard['ch4_c2']:.1f}" == f"{aard['ch4_c3']:.1f}" == "1.0"
    dew = [
        systems[key]["production_selected_dew_metrics"]
        for key in ("ch4_ic4", "ch4_nc4")
    ]
    assert sum(item["source_count"] for item in dew) == 36
    assert sum(item["success_count"] for item in dew) == 0
    assert "None of the 36" in note


# --- case files -----------------------------------------------------------------


def _state(**changes: float) -> dict:
    state: dict = {}
    initialize_session(state)
    state.update(changes)
    return state


def test_a_case_without_butanes_keeps_its_version_and_bytes() -> None:
    old = _state()
    del old["isobutane_pct"], old["n_butane_pct"]
    payload = case_files.serialize_case(case_files.case_from_state(_state()))
    assert payload == case_files.serialize_case(case_files.case_from_state(old))
    document = json.loads(payload)
    assert document["schema_version"] == "1.0.0"
    assert len(document["inputs"]["components"]) == 3


def test_a_butane_case_round_trips() -> None:
    state = _state(
        methane_pct=60.0, propane_pct=0.0, isobutane_pct=10.0, n_butane_pct=30.0
    )
    payload = case_files.serialize_case(case_files.case_from_state(state))
    document = json.loads(payload)
    assert document["schema_version"] == "1.2.0"
    assert [item["name"] for item in document["inputs"]["components"]] == list(
        adapters.ALL_COMPONENT_NAMES[:5]
    )
    restored = _state()
    case = case_files.load_case(payload)
    case_files.apply_case_to_state(case, restored)
    assert case.inputs.composition_mol_percent == FIVE
    assert (restored["isobutane_pct"], restored["n_butane_pct"]) == (10.0, 30.0)
    # Loading a three-component case afterwards clears the butanes.
    plain = case_files.load_case(
        case_files.serialize_case(case_files.case_from_state(_state()))
    )
    case_files.apply_case_to_state(plain, restored)
    assert (restored["isobutane_pct"], restored["n_butane_pct"]) == (0.0, 0.0)


def test_an_old_version_cannot_carry_a_butane() -> None:
    state = _state(methane_pct=60.0, propane_pct=0.0, n_butane_pct=40.0)
    document = json.loads(case_files.serialize_case(case_files.case_from_state(state)))
    document["schema_version"] = "1.1.0"
    with pytest.raises(case_files.CaseFileError, match="not a supported component"):
        case_files.load_case(json.dumps(document))


# --- exports and pages ----------------------------------------------------------


def test_exports_name_every_component() -> None:
    inputs = validate_scientific_inputs(FIVE, 300.0, 5.0)
    document = build_export_document(inputs)
    components = document["case"]["components"]  # type: ignore[index]
    assert [item["name"] for item in components] == list(
        adapters.ALL_COMPONENT_NAMES[:5]
    )
    assert [item["composition_mol_percent"] for item in components] == list(FIVE)


def test_the_report_carries_the_note_only_for_a_butane_case() -> None:
    scope = load_model_scope(ROOT)
    for values, expected in ((FIVE, True), ((50.0, 0.0, 50.0), False)):
        inputs = validate_scientific_inputs(values, 300.0, 5.0)
        report = export_engineering_report_html(
            build_export_document(inputs), scope=scope
        ).decode("utf-8")
        assert (adapters.BUTANE_NOTE in report) is expected


def test_volume_translation_says_it_has_no_butane_shift() -> None:
    inputs = validate_scientific_inputs(FIVE, 300.0, 5.0)
    result = calculate_two_phase_flash(inputs.mixture(), 300.0, 5.0e6)
    with pytest.raises(ValueError, match="no volume shift is available"):
        phase_volume_rows(result)


def test_the_app_runs_a_butane_case_and_shows_the_note() -> None:
    app = AppTest.from_file(ROOT / "streamlit_app.py", default_timeout=120).run()
    assert adapters.BUTANE_NOTE not in [item.value for item in app.warning]
    for key, value in (
        ("methane_pct", 60.0),
        ("propane_pct", 0.0),
        ("isobutane_pct", 10.0),
        ("n_butane_pct", 30.0),
    ):
        app.number_input(key=key).set_value(value)
    next(item for item in app.button if item.label == "RUN FLASH").click()
    app.run()
    assert not app.exception
    assert adapters.BUTANE_NOTE in [item.value for item in app.warning]
    assert "Peng-Robinson EOS - 5 verified components - kij = 0" in [
        item.value for item in app.caption
    ]
    table = next(
        item.value for item in app.dataframe if "n-Butane" in list(item.value.columns)
    )
    assert list(table.columns) == list(adapters.ALL_COMPONENT_NAMES[:5])
    assert table.loc["Feed"].tolist() == pytest.approx(list(FIVE))
    for page in (
        "phase_envelope",
        "critical_point",
        "engineering_sweeps",
        "diagnostics",
    ):
        app.switch_page(f"src/pvt_phase_simulator_ui/pages/{page}.py").run()
        assert not app.exception, page
