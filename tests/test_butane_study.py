"""The butane study's committed files agree with each other and the engine.

The full study takes many minutes, so the suite checks instead that its kij = 0
rows are the protected record, that the fit follows from the committed grid,
that the report re-renders from the files, and that a sample reproduces.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from tools import run_butane_study as butanes
from tools import run_kij_study as study

ROOT = Path(__file__).resolve().parents[1]
RECORD = ROOT / "docs/validation/module17_vle_validation.csv"


def _rows(path: str | Path) -> list[dict[str, str]]:
    with (ROOT / path).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _fits() -> dict:
    return json.loads((ROOT / butanes.FIT_FILE).read_text(encoding="utf-8"))["fits"]


def _states(system: str) -> list[study.State]:
    return [state for state in butanes.states(ROOT) if state.system_id == system]


def test_the_study_uses_the_verified_table_5_constants() -> None:
    heavy = {state.heavy for state in butanes.states(ROOT)}
    assert heavy == set(study.VERIFIED_BUTANES)
    for name in heavy:
        component = study.heavy_component(name)
        assert component.provenance is not None
        assert component != study.heavy_component(study.VERIFIED_BUTANES[name])


def test_kij_zero_is_the_validation_record() -> None:
    record = {row["source_point_id"]: row for row in _rows(RECORD)}
    bubble = [r for r in _rows(butanes.BUBBLE_FILE) if float(r["kij"]) == 0.0]
    dew = [r for r in _rows(butanes.DEW_FILE) if float(r["kij"]) == 0.0]
    assert len(bubble) == len(dew) == 36
    for row in bubble:
        assert float(row["percent_error"]) == pytest.approx(
            float(record[row["point_id"]]["bubble_pressure_percent_error"]), rel=1e-9
        )
    for row in dew:
        reference = record[row["source_point_id"]]
        assert row["dew_failure_reason"] == reference["dew_failure_reason"]
        assert (row["dew_category"] == "converged") == (
            reference["dew_status"] == "converged"
        )


@pytest.mark.parametrize("system", butanes.SYSTEMS)
def test_the_fit_follows_from_the_grid_and_reproduces(system: str) -> None:
    grid: study.BubbleGrid = {
        (row["point_id"], float(row["kij"])): (
            row["category"],
            float(row["percent_error"]) if row["percent_error"] else None,
        )
        for row in _rows(butanes.BUBBLE_FILE)
        if row["system_id"] == system
    }
    fit = _fits()[system]
    states = _states(system)
    for key, value in study.fit_from_grid(states, grid).items():
        assert fit[key] == value, key
    fixed = [state for state in states if state.point_id in fit["common_point_ids"]]
    assert study.fixed_set_aard(fixed, fit["optimum"]) == pytest.approx(
        fit["aard_at_optimum"], rel=1e-9
    )


def test_the_report_renders_from_the_committed_files() -> None:
    assert butanes.render(ROOT) == (ROOT / butanes.REPORT_FILE).read_text(
        encoding="utf-8"
    )
