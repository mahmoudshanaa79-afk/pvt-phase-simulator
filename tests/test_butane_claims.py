"""Every butane number in the documents and the app matches the record."""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from pvt_phase_simulator_ui.adapters import (
    load_module17_records,
    validation_error_by_system,
)
from pvt_phase_simulator_ui.model_scope import (
    load_model_scope,
    validation_dataset_sentence,
)

ROOT = Path(__file__).resolve().parents[1]
RECORD = ROOT / "docs/validation/module17_vle_validation.csv"
SUMMARY = ROOT / "docs/validation/module17_vle_validation_summary.json"
SYSTEMS = {
    "ch4_ic4": ("CH4+iC4", "methane + isobutane"),
    "ch4_nc4": ("CH4+nC4", "methane + n-butane"),
}


def _flat(name: str) -> str:
    return " ".join((ROOT / name).read_text(encoding="utf-8").split())


VALIDATION = _flat("docs/EXPERIMENTAL_VALIDATION.md")


def _system(system: str) -> dict:
    systems = json.loads(SUMMARY.read_text(encoding="utf-8"))["systems"]
    return next(item for item in systems if item["system_id"] == system)


def _rows(system: str) -> list[dict[str, str]]:
    with RECORD.open(encoding="utf-8", newline="") as stream:
        return [row for row in csv.DictReader(stream) if row["system_id"] == system]


@pytest.mark.parametrize("system", SYSTEMS)
def test_the_validation_tables(system: str) -> None:
    label = SYSTEMS[system][0]
    summary = _system(system)
    bubble = summary["production_selected_bubble_metrics"]
    dew = summary["production_selected_dew_metrics"]
    branch = summary["dew_branch_diagnostics"]
    nearest = branch["nearest_available_root_all_states"]
    fugacity = summary["experimental_state_fugacity_residual"]
    count = bubble["source_count"]
    quotes = (
        f"| {label} bubble | {count} / {bubble['success_count']} / "
        f"{bubble['failure_count']} | {bubble['pressure_aard_percent']:.6f} | "
        f"{bubble['pressure_rms_relative_percent']:.6f} | "
        f"{bubble['pressure_bias_percent']:.6f} | "
        f"{bubble['pressure_maximum_absolute_relative_percent']:.6f} | "
        f"{bubble['composition_mean_absolute_component_error']:.8f} / "
        f"{bubble['composition_maximum_absolute_component_error']:.8f} |",
        f"| {label} production-selected dew | {count} / {dew['success_count']} / "
        f"{dew['failure_count']} |",
        f"{nearest['aard_percent']:.6f}% for {label} ({nearest['count']} states",
        f"{fugacity['mean']:.8f}/{fugacity['rms']:.8f}/{fugacity['maximum']:.8f} "
        f"for {label}",
        f"{label} {bubble['pressure_within_one_uncertainty_count']}/{count}",
    )
    for quoted in quotes:
        assert quoted in VALIDATION, quoted
    assert dew["success_count"] == 0


def test_the_uncertainty_and_bias_sentences() -> None:
    ic4, nc4 = (_system(s)["production_selected_bubble_metrics"] for s in SYSTEMS)
    assert (
        f"CH4+iC4 {ic4['pressure_within_one_uncertainty_count']}/17 within 1U and "
        f"{ic4['pressure_within_two_uncertainties_count']}/17 within 2U; CH4+nC4 "
        f"{nc4['pressure_within_one_uncertainty_count']}/19 and "
        f"{nc4['pressure_within_two_uncertainties_count']}/19"
    ) in VALIDATION
    assert (
        f"{ic4['composition_within_one_uncertainty_count']}/17 and "
        f"{ic4['composition_within_two_uncertainties_count']}/17 for CH4+iC4"
    ) in VALIDATION
    assert nc4["composition_within_one_uncertainty_count"] == 19
    low = [
        sum(float(row["bubble_pressure_relative_error"]) < 0 for row in _rows(system))
        for system in SYSTEMS
    ]
    assert f"all {low[0]} CH4+iC4 states and at {low[1]} of 19" in VALIDATION


def test_the_dew_reasons_and_root_counts() -> None:
    rows = [row for system in SYSTEMS for row in _rows(system)]
    reasons = Counter(row["dew_failure_reason"] for row in rows)
    assert sum(reasons.values()) == 36
    for reason, count in reasons.items():
        assert f"{count} states" in VALIDATION
        assert f"*{reason}*" in VALIDATION
    missing = [
        row["source_point_id"][-3:]
        for row in rows
        if "No " in row["dew_failure_reason"]
    ]
    assert f"(CH4+nC4 {' and '.join(missing)})" in VALIDATION
    cells = []
    for system in SYSTEMS:
        branch = _system(system)["dew_branch_diagnostics"]
        cells.append(
            f"{branch['zero_root_state_count']} / {branch['single_root_state_count']}"
            f" / {branch['multiple_root_state_count']}"
        )
    assert f"| Zero / one / multiple roots | {cells[0]} | {cells[1]} |" in VALIDATION


def test_the_artifact_hashes_are_current() -> None:
    for path in (
        RECORD,
        SUMMARY,
        ROOT / "data/experimental/may_2015_butanes_vle.csv",
    ):
        digest = hashlib.sha256(path.read_bytes()).hexdigest().upper()
        assert f"`{digest}`" in VALIDATION, path.name


@pytest.mark.parametrize("system", SYSTEMS)
def test_the_summary_pages(system: str) -> None:
    label, name = SYSTEMS[system]
    bubble = _system(system)["production_selected_bubble_metrics"]
    aard = f"{bubble['pressure_aard_percent']:.2f} % AARD"
    count = bubble["source_count"]
    assert (
        f"| {name} | {aard}, {count} of {count} states | 0 of {count} states |"
    ) in _flat("README.md")
    assert (
        f"| {name} | {aard} at {count} of {count} states | 0 of {count} states |"
    ) in _flat("docs/STATE_OF_OPENPHASE.md")
    assert f"{label}: {aard}, {count} of {count} states" in _flat(
        "docs/PROJECT_STATUS.md"
    )


def test_the_validation_page_says_the_butanes_are_validation_only() -> None:
    assert validation_dataset_sentence(load_model_scope(ROOT)) == (
        "Existing experimental dataset: 76 measured VLE states of Methane + Ethane, "
        "Methane + Propane, Methane + Isobutane and Methane + n-Butane. Isobutane "
        "and n-Butane are here for validation only; you cannot choose them in the "
        "app."
    )


@pytest.mark.parametrize("direction", ("bubble", "dew"))
def test_the_per_system_table_matches_the_protected_summary(direction: str) -> None:
    rows = validation_error_by_system(load_module17_records(ROOT), direction)
    systems = json.loads(SUMMARY.read_text(encoding="utf-8"))["systems"]
    assert [row[0] for row in rows] == [item["system_id"] for item in systems]
    for (_, states, converged, aard, bias, worst), item in zip(
        rows, systems, strict=True
    ):
        metrics = item[f"production_selected_{direction}_metrics"]
        assert (states, converged) == (
            metrics["source_count"],
            metrics["success_count"],
        )
        for shown, key in (
            (aard, "pressure_aard_percent"),
            (bias, "pressure_bias_percent"),
            (worst, "pressure_maximum_absolute_relative_percent"),
        ):
            recorded = metrics[key]
            assert shown == (
                None if recorded is None else pytest.approx(recorded, rel=1e-9)
            )
    with pytest.raises(ValueError, match="direction"):
        validation_error_by_system((), "flash")


@pytest.mark.parametrize("direction", ("bubble", "dew"))
def test_the_validation_page_shows_the_table(direction: str) -> None:
    app = AppTest.from_file(ROOT / "streamlit_app.py", default_timeout=60).run()
    app.switch_page("src/pvt_phase_simulator_ui/pages/validation.py").run()
    app.session_state["validation_direction"] = direction
    app.run()
    assert not app.exception
    table = next(
        item.value for item in app.dataframe if "Worst error (%)" in item.value
    )
    assert list(table["System"]) == [
        "Methane + Ethane",
        "Methane + Propane",
        "Methane + Isobutane",
        "Methane + n-Butane",
    ]
    if direction == "dew":
        assert table["Average error, AARD (%)"].isna().tolist()[2:] == [True, True]
    else:
        assert table["Average error, AARD (%)"].tolist() == [1.02, 1.01, 3.42, 3.55]
