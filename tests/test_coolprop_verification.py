"""Checks for the CoolProp verification, tools/run_coolprop_verification.py.

CoolProp is not needed here: its answers are committed in
docs/investigations/coolprop_pr_reference.csv (generated offline by
tools/generate_coolprop_pr_reference.py); these tests re-solve the engine side.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from pvt_phase_simulator.experimental_validation import COMPONENT_OBJECTS
from tools import run_coolprop_verification as verification

ROOT = Path(__file__).resolve().parents[1]


def _rows() -> list[dict[str, str]]:
    return verification.read_results(ROOT)


def _provenance() -> dict[str, object]:
    path = ROOT / verification.PROVENANCE_FILE
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_the_report_is_rendered_from_the_committed_results() -> None:
    report = (ROOT / verification.REPORT_FILE).read_text(encoding="utf-8")
    assert report == verification.render(ROOT)


def test_the_reference_was_made_with_the_current_constants() -> None:
    provenance = _provenance()
    data = (ROOT / "data" / "component_properties.csv").read_bytes()
    assert provenance["component_properties_sha256"] == (
        hashlib.sha256(data).hexdigest().upper()
    )
    constants = provenance["constants_used"]
    assert isinstance(constants, dict)
    for name, values in constants.items():
        component = COMPONENT_OBJECTS[name]
        assert values["critical_temperature"] == component.critical_temperature_k
        assert values["critical_pressure"] == component.critical_pressure_pa
        assert values["acentric_factor"] == component.acentric_factor
    assert provenance["kij"] == 0.0


def test_every_case_has_every_start() -> None:
    cases = verification.read_cases(ROOT)
    expected = {
        (case.case_id, start)
        for case in cases
        for start in (
            verification.STARTS if case.kind == "critical" else ("production",)
        )
    }
    rows = _rows()
    assert len(rows) == len(expected)
    assert {(r["case_id"], r["start"]) for r in rows} == expected


def test_every_converged_engine_answer_matches_coolprop() -> None:
    """The verification claim: when the engine answers, it is CoolProp's answer."""

    compared = [r for r in _rows() if r["pressure_relative_difference"]]
    assert len(compared) == 13 + 7 + 45 + 155 + 147
    for row in compared:
        assert abs(float(row["pressure_relative_difference"])) < 1e-6, row["case_id"]
        if row["temperature_difference_k"]:
            assert abs(float(row["temperature_difference_k"])) < 1e-4, row["case_id"]


def test_the_envelope_start_beats_the_simple_starts() -> None:
    rows = [r for r in _rows() if r["kind"] == "critical"]

    def solved(start: str) -> int:
        return sum(1 for r in rows if r["start"] == start and r["engine_pressure_pa"])

    assert (solved("near"), solved("kay"), solved("envelope")) == (13, 7, 45)
    still_failing = {
        r["case_id"]
        for r in rows
        if r["start"] == "envelope" and not r["engine_pressure_pa"]
    }
    # Only mixtures of the most similar molecules remain unsolved.
    assert all(
        "isobutane+n_butane" in case or "propane+isobutane" in case
        for case in still_failing
    )


def test_every_unsolved_saturation_case_lies_below_the_pressure_floor() -> None:
    failed = [
        r
        for r in _rows()
        if r["kind"] in ("bubble", "dew")
        and r["reference_status"] == "converged"
        and not r["engine_pressure_pa"]
    ]
    assert len(failed) == 9
    for row in failed:
        assert float(row["reference_pressure_pa"]) < (
            verification.SATURATION_PRESSURE_FLOOR_PA
        )
        assert row["engine_status"] == "not_found"


def _check_resolve(row: dict[str, str]) -> None:
    case = next(c for c in verification.read_cases(ROOT) if c.case_id == row["case_id"])
    if case.kind == "critical":
        fresh = verification.solve_critical(case, row["start"])
    else:
        fresh = verification.solve_saturation(case)
    assert fresh.engine_status == row["engine_status"]
    if row["engine_pressure_pa"]:
        assert fresh.engine_pressure_pa == pytest.approx(
            float(row["engine_pressure_pa"]), rel=1e-9
        )
    else:
        assert fresh.engine_pressure_pa is None


@pytest.mark.parametrize("kind", ["bubble", "dew"])
def test_a_sample_of_saturation_cases_resolves_to_the_committed_numbers(
    kind: str,
) -> None:
    rows = [r for r in _rows() if r["kind"] == kind]
    for row in rows[::13]:
        _check_resolve(row)


@pytest.mark.parametrize("start", verification.STARTS)
def test_a_sample_of_critical_cases_resolves_to_the_committed_numbers(
    start: str,
) -> None:
    rows = [r for r in _rows() if r["kind"] == "critical" and r["start"] == start]
    for row in rows[::9]:
        _check_resolve(row)
