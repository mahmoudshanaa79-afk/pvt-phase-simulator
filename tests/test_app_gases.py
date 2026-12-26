"""CO2, N2 and H2S as optional app components.

A case without them must stay exactly the case without gases; a case with them
must reach the engine with fitted or PPR78 kij for the gas pairs, refuse solid-CO2
temperatures, and carry the accuracy note.
"""

from __future__ import annotations

import json
from pathlib import Path
from statistics import fmean, median

import pytest
from streamlit.testing.v1 import AppTest

from pvt_phase_simulator.eos.fitted_kij import FittedGasInteractions
from pvt_phase_simulator.eos.flash import calculate_two_phase_flash
from pvt_phase_simulator.eos.predictive_kij import PPR78Interactions
from pvt_phase_simulator_ui import adapters, case_files
from pvt_phase_simulator_ui.adapters import (
    InputValidationError,
    validate_scientific_inputs,
)
from pvt_phase_simulator_ui.exports import build_export_document
from pvt_phase_simulator_ui.model_scope import load_model_scope
from pvt_phase_simulator_ui.reports import export_engineering_report_html
from pvt_phase_simulator_ui.state import initialize_session
from tools import run_fitted_kij_study as study
from tools.run_gas_study import read

ROOT = Path(__file__).resolve().parents[1]
#: A sour gas: methane, ethane, propane, no butanes, CO2, N2, H2S.
SOUR = (80.0, 5.0, 2.0, 0.0, 0.0, 8.0, 2.0, 3.0)


def test_zero_gases_are_exactly_the_case_without_gases() -> None:
    three = validate_scientific_inputs((50.0, 0.0, 50.0), 300.0, 5.0)
    eight = validate_scientific_inputs((50.0, 0.0, 50.0, 0, 0, 0, 0, 0), 300.0, 5.0)
    assert eight == three
    five = validate_scientific_inputs((50.0, 0.0, 40.0, 10.0, 0.0), 300.0, 5.0)
    assert (
        validate_scientific_inputs((50.0, 0.0, 40.0, 10.0, 0, 0, 0, 0), 300.0, 5.0)
        == five
    )
    assert not eight.uses_gases and eight.binary_interactions() is None


def test_gases_reach_the_engine_in_order_with_their_kij() -> None:
    inputs = validate_scientific_inputs(SOUR, 280.0, 5.0, kij=(0.0, 0.0021, 0.0))
    assert inputs.uses_gases and not inputs.uses_butanes
    # Absent components (the butanes here) are not sent; the order is kept.
    present = tuple(
        component
        for component, value in zip(adapters.ALL_COMPONENTS, SOUR, strict=True)
        if value > 0.0
    )
    assert len(present) == 6
    assert inputs.component_names == tuple(component.name for component in present)
    model = inputs.binary_interactions()
    assert model == FittedGasInteractions(
        PPR78Interactions(present, (("Methane", "Propane", 0.0021),))
    )
    assert inputs.binary_interaction_assumption == (
        "user-supplied kij: C1–C2 = +0, C1–C3 = +0.0021, C2–C3 = +0; "
        "gas pairs: fitted kij, or predicted PPR78 kij(T)"
    )
    plain = validate_scientific_inputs(SOUR, 280.0, 5.0)
    assert plain.binary_interaction_assumption == (
        "kij = 0 for hydrocarbon pairs; "
        "gas pairs: fitted kij, or predicted PPR78 kij(T)"
    )
    assert not plain.uses_kij


def test_the_app_flash_is_the_engine_flash_with_the_gas_kij() -> None:
    inputs = validate_scientific_inputs(SOUR, 240.0, 5.0)
    expected = calculate_two_phase_flash(
        inputs.mixture(),
        240.0,
        5.0e6,
        FittedGasInteractions.for_mixture(inputs.mixture()),
    )
    assert (
        calculate_two_phase_flash(
            inputs.mixture(), 240.0, 5.0e6, inputs.binary_interactions()
        )
        == expected
    )


def test_carbon_dioxide_below_the_limit_is_refused_at_the_input() -> None:
    with pytest.raises(InputValidationError, match="at least 216.6 K"):
        validate_scientific_inputs(SOUR, 216.5, 5.0)
    assert validate_scientific_inputs(SOUR, 216.6, 5.0).minimum_model_temperature_k == (
        216.6
    )
    nitrogen = (90.0, 0, 0, 0, 0, 0, 10.0, 0)
    cold = validate_scientific_inputs(nitrogen, 100.0, 1.0)
    assert cold.minimum_model_temperature_k == 0.0


@pytest.mark.parametrize("count", (6, 7, 9))
def test_other_component_counts_are_refused(count: int) -> None:
    with pytest.raises(InputValidationError, match="are required"):
        validate_scientific_inputs((100.0,) + (0.0,) * (count - 1), 300.0, 5.0)


def test_the_accuracy_note_matches_the_study() -> None:
    points = study.two_component_points(ROOT)
    rows = read(ROOT / study.RESULTS)
    three = read(ROOT / study.THREE_POINTS)
    three_rows = read(ROOT / study.THREE_RESULTS)

    def shared(some, results, names):
        every = {name: study.errors(some, results, name) for name in names}
        common = set.intersection(*(set(values) for values in every.values()))
        return [every["unseen_paper"][point] for point in sorted(common)]

    note = adapters.GAS_NOTE
    pairs = {(p["component_1"], p["component_2"]) for p in points}
    fitted = len(study.fitted_pairs())
    assert f"Of the {len(pairs)} pairs with CO2, N2 or H2S, {fitted} use a kij" in note
    assert f"the other {len(pairs) - fitted} use a predicted kij" in note
    sizes = shared(points, rows, study.CHOICES)
    assert (
        f"Tested on {len(points)} measured two-component bubble pressures, each "
        "with its own paper left out of the fit, the error is "
        f"{fmean(sizes):.1f} % on average (median {median(sizes):.1f} %)"
    ) in note
    triple = shared(three, three_rows, study.THREE_CHOICES)
    assert f"on {len(three)} three-component states it is {fmean(triple):.1f} %" in note
    unsolved = sum(not row["unseen_paper_kpa"] for row in rows)
    # tests/test_fitted_kij_study.py solves each of them again, and reads the reason.
    assert f"{unsolved} of the {len(rows)} states have no converged" in note
    cold = {
        p["point_id"]
        for p in points
        if (p["component_1"], p["component_2"]) == ("nitrogen", "propane")
        and float(p["temperature_k"]) < 200.0
    }
    shipped = study.errors(points, rows, "engine")
    weakest = fmean(shipped[name] for name in cold if name in shipped)
    assert f"N2 + propane below 200 K ({weakest:.0f} %)" in note


def _state(**changes: float) -> dict:
    state: dict = {}
    initialize_session(state)
    state.update(changes)
    return state


def _sour_state() -> dict:
    keys = case_files.COMPOSITION_KEYS
    return _state(**dict(zip(keys, SOUR, strict=True)), temperature_k=280.0)


def test_a_case_without_gases_keeps_its_version_and_bytes() -> None:
    old = _state()
    for key in ("carbon_dioxide_pct", "nitrogen_pct", "hydrogen_sulfide_pct"):
        del old[key]
    payload = case_files.serialize_case(case_files.case_from_state(_state()))
    assert payload == case_files.serialize_case(case_files.case_from_state(old))
    assert json.loads(payload)["schema_version"] == "1.0.0"


def test_a_gas_case_round_trips() -> None:
    payload = case_files.serialize_case(case_files.case_from_state(_sour_state()))
    document = json.loads(payload)
    assert document["schema_version"] == "1.3.0"
    assert [item["name"] for item in document["inputs"]["components"]] == list(
        adapters.ALL_COMPONENT_NAMES
    )
    assert "binary_interactions" in document["inputs"]
    case = case_files.load_case(payload)
    assert case.inputs.composition_mol_percent == SOUR
    restored = _state()
    case_files.apply_case_to_state(case, restored)
    assert restored["hydrogen_sulfide_pct"] == 3.0
    plain = case_files.load_case(
        case_files.serialize_case(case_files.case_from_state(_state()))
    )
    case_files.apply_case_to_state(plain, restored)
    assert restored["carbon_dioxide_pct"] == restored["hydrogen_sulfide_pct"] == 0.0


def test_an_older_version_cannot_carry_a_gas() -> None:
    document = json.loads(
        case_files.serialize_case(case_files.case_from_state(_sour_state()))
    )
    document["schema_version"] = "1.2.0"
    with pytest.raises(case_files.CaseFileError):
        case_files.load_case(json.dumps(document))


def test_the_report_carries_the_gas_note_only_for_a_gas_case() -> None:
    scope = load_model_scope(ROOT)
    for values, gases in ((SOUR, True), ((50.0, 0.0, 50.0), False)):
        inputs = validate_scientific_inputs(values, 280.0, 5.0)
        report = export_engineering_report_html(
            build_export_document(inputs), scope=scope
        ).decode("utf-8")
        assert (adapters.GAS_NOTE in report) is gases
        assert ("no interaction parameter is fitted to this case" in report) is gases
        assert "non-predictive" not in report
        # A gas case without butanes is not a butane case.
        assert adapters.BUTANE_NOTE not in report


def test_the_app_runs_a_gas_case_and_shows_the_note() -> None:
    app = AppTest.from_file(ROOT / "streamlit_app.py", default_timeout=180).run()
    assert adapters.GAS_NOTE not in [item.value for item in app.warning]
    for key, value in zip(case_files.COMPOSITION_KEYS, SOUR, strict=True):
        app.number_input(key=key).set_value(value)
    next(item for item in app.button if item.label == "RUN FLASH").click()
    app.run()
    assert not app.exception
    assert adapters.GAS_NOTE in [item.value for item in app.warning]
    assert (
        "Peng-Robinson EOS - 6 verified components - kij = 0 for hydrocarbon "
        "pairs; gas pairs: fitted kij, or predicted PPR78 kij(T)"
    ) in [item.value for item in app.caption]
    metrics = {item.label: item.value for item in app.metric}
    assert metrics["Interactions"] == "Fitted or PPR78 for gas pairs"
    table = next(
        item.value
        for item in app.dataframe
        if "Hydrogen sulfide" in list(item.value.columns)
    )
    assert table.loc["Feed"].tolist() == pytest.approx([v for v in SOUR if v > 0.0])
    for page in ("phase_envelope", "critical_point", "engineering_sweeps"):
        app.switch_page(f"src/pvt_phase_simulator_ui/pages/{page}.py").run()
        assert not app.exception, page
