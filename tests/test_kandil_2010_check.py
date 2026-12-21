"""Checks for the Kandil et al. (2010) check, tools/run_kandil_2010_check.py."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from tools import run_kandil_2010_check as check
from tools.run_ppr78_study import fitted_kij

ROOT = Path(__file__).resolve().parents[1]


def _points() -> list[check.Point]:
    return check.read_points(ROOT)


def _variable(number: int, name: str, compound: int | None) -> dict[str, Any]:
    kind = "eTemperature" if name.startswith("Temperature") else "eComponentComposition"
    variable_id: dict[str, Any] = {"VariableType": {kind: name}}
    if compound is not None:
        variable_id["RegNum"] = {"nOrgNum": compound}
    return {
        "nVarNumber": number,
        "VariableID": variable_id,
        "VarPhaseID": {"eVarPhase": "Liquid"},
    }


def _dataset(
    number: int,
    prop: tuple[str, str, str, int | None],
    order: tuple[str, str],
    values: list[tuple[float, float, float, float]],
) -> dict[str, Any]:
    """A minimal ThermoML dataset; values are (T, x_iC4, property, U)."""

    method_id: dict[str, Any] = {
        "PropertyGroup": {"Group": {"ePropName": prop[0], "eMethodName": prop[1]}}
    }
    if prop[3] is not None:
        method_id["RegNum"] = {"nOrgNum": prop[3]}
    numbers = {name: i for i, name in enumerate(order, start=1)}
    return {
        "nPureOrMixtureDataNumber": number,
        "Component": [{"RegNum": {"nOrgNum": 1}}, {"RegNum": {"nOrgNum": 2}}],
        "Property": [
            {"Property-MethodID": method_id, "PropPhaseID": {"ePropPhase": prop[2]}}
        ],
        "Variable": [
            _variable(
                numbers[name],
                "Temperature, K" if name == "T" else "Mole fraction",
                None if name == "T" else check.ISOBUTANE_NUMBER,
            )
            for name in order
        ],
        "NumValues": [
            {
                "VariableValue": [
                    {"nVarNumber": numbers["T"], "nVarValue": t},
                    {"nVarNumber": numbers["x"], "nVarValue": x},
                ],
                "PropertyValue": [
                    {
                        "nPropValue": v,
                        "CombinedUncertainty": {"nCombExpandUncertValue": u},
                    }
                ],
            }
            for t, x, v, u in values
        ],
    }


def _document_from_committed_points(*, reverse_vapour: bool = False) -> dict[str, Any]:
    """Rebuild a ThermoML-shaped record holding the committed numbers."""

    by_set: dict[int, list[check.Point]] = {}
    for point in sorted(_points(), key=lambda p: p.pressure_row):
        by_set.setdefault(point.pressure_dataset, []).append(point)

    def x(point: check.Point) -> float:
        return round(1.0 - point.liquid_methane, 10)

    vapour_rows = [
        (p.temperature_k, x(p), p.vapor_isobutane, p.vapor_isobutane_u)
        for p in sorted(by_set[2], key=lambda p: p.vapor_row or 0)
    ]
    if reverse_vapour:
        vapour_rows.reverse()
    return {
        "Citation": {
            "sDOI": check.EXPECTED_DOI,
            "sTitle": check.EXPECTED_TITLE,
            "sAuthor": list(check.EXPECTED_AUTHORS),
        },
        "Compound": [
            {
                "RegNum": {"nOrgNum": number},
                "sCommonName": [name],
                "sStandardInChIKey": key,
            }
            for number, (name, key) in check.EXPECTED_COMPOUNDS.items()
        ],
        "PureOrMixtureData": [
            _dataset(
                1,
                check.PRESSURE_PROPERTY,
                ("T", "x"),
                [
                    (p.temperature_k, x(p), p.pressure_kpa, p.pressure_u_kpa)
                    for p in by_set[1]
                ],
            ),
            _dataset(
                2,
                check.PRESSURE_PROPERTY,
                ("x", "T"),
                [
                    (p.temperature_k, x(p), p.pressure_kpa, p.pressure_u_kpa)
                    for p in by_set[2]
                ],
            ),
            _dataset(3, check.VAPOUR_PROPERTY, ("x", "T"), vapour_rows),  # type: ignore[arg-type]
        ],
    }


def test_the_extractor_reproduces_the_committed_points() -> None:
    extracted = check.extract(_document_from_committed_points())
    assert [asdict(p) for p in extracted] == [asdict(p) for p in _points()]


def test_vapour_rows_are_paired_by_state_not_by_position() -> None:
    """Reversed vapour rows: the same values reach the same states; only the
    recorded source row number follows the new order."""

    extracted = check.extract(_document_from_committed_points(reverse_vapour=True))
    committed = _points()
    assert len(extracted) == len(committed)
    for new, old in zip(extracted, committed, strict=True):
        new_fields, old_fields = asdict(new), asdict(old)
        new_row, old_row = new_fields.pop("vapor_row"), old_fields.pop("vapor_row")
        assert new_fields == old_fields
        if old_row is not None:
            assert new_row == 8 - old_row


def test_a_composition_of_the_wrong_compound_is_rejected() -> None:
    document = _document_from_committed_points()
    variable = document["PureOrMixtureData"][0]["Variable"][1]
    variable["VariableID"]["RegNum"]["nOrgNum"] = check.METHANE_NUMBER
    with pytest.raises(ValueError, match="independent variable"):
        check.extract(document)


def test_a_different_record_is_rejected() -> None:
    document = _document_from_committed_points()
    document["Citation"]["sDOI"] = "10.1021/acs.jced.5b00610"
    with pytest.raises(ValueError, match="Kandil"):
        check.extract(document)


def test_the_committed_points_are_the_paper_states() -> None:
    points = _points()
    assert len(points) == 10
    assert sum(p.vapor_isobutane is not None for p in points) == 7
    assert min(p.temperature_k for p in points) == 151.4
    assert max(p.temperature_k for p in points) == 251.4
    for point in points:
        assert point.pressure_pa == point.pressure_kpa * 1000.0
        assert 0.0 < point.liquid_methane < 1.0
        assert (point.vapor_isobutane is None) == (point.vapor_dataset is None)


def test_the_manifest_matches_the_points_and_the_source() -> None:
    manifest = json.loads((ROOT / check.MANIFEST_FILE).read_text(encoding="utf-8"))
    points_bytes = (ROOT / check.POINTS_FILE).read_bytes()
    assert (
        manifest["points_csv_sha256"]
        == hashlib.sha256(points_bytes).hexdigest().upper()
    )
    assert manifest["raw_json_sha256"] == check.SOURCE_SHA256
    assert manifest["raw_json_bytes"] == check.SOURCE_BYTES
    assert manifest["raw_snapshot_retained"] is False
    assert manifest["point_count"] == 10
    assert manifest == check.manifest(ROOT)


def test_the_report_is_rendered_from_the_committed_states() -> None:
    assert (ROOT / check.REPORT_FILE).read_text(encoding="utf-8") == check.render(ROOT)


def test_the_committed_states_cover_every_point_and_model() -> None:
    rows = check.read_csv(ROOT / check.STATES_FILE)
    assert len(rows) == 10 * len(check.MODELS)
    assert {(r["point_id"], r["model"]) for r in rows} == {
        (p.point_id, m) for p in _points() for m in check.MODELS
    }


def test_the_kij_column_is_the_stated_model() -> None:
    fitted = fitted_kij(ROOT)[check.SYSTEM]
    assert fitted == 0.012
    points = {p.point_id: p for p in _points()}
    for row in check.read_csv(ROOT / check.STATES_FILE):
        expected = check.model_kij(points[row["point_id"]], row["model"], fitted)
        assert float(row["kij"]) == expected


@pytest.mark.parametrize("model", check.MODELS)
def test_a_sample_of_states_resolves_to_the_committed_numbers(model: str) -> None:
    fitted = fitted_kij(ROOT)[check.SYSTEM]
    points = {p.point_id: p for p in _points()}
    rows = [r for r in check.read_csv(ROOT / check.STATES_FILE) if r["model"] == model]
    for row in rows[::3]:
        point = points[row["point_id"]]
        fresh = check.solve(point, model, check.model_kij(point, model, fitted))
        assert fresh.status == row["status"]
        assert fresh.predicted_pressure_pa == pytest.approx(
            float(row["predicted_pressure_pa"]), rel=1e-9
        )


def test_the_needed_kij_reproduces_the_measured_pressure() -> None:
    points = {p.point_id: p for p in _points()}
    needs = check.read_csv(ROOT / check.NEEDED_FILE)
    for need in needs[::4]:
        point = points[need["point_id"]]
        pressure = check.bubble(point, float(need["kij_best"]))[2]
        assert pressure == pytest.approx(point.pressure_pa, rel=1e-4)


def test_the_cold_states_need_far_more_kij_than_the_rest() -> None:
    """The finding the report states: a constant kij cannot fix the cold states."""

    needs = check.read_csv(ROOT / check.NEEDED_FILE)
    cold = [float(n["kij_best"]) for n in needs if float(n["temperature_k"]) < 180.0]
    warm = [float(n["kij_best"]) for n in needs if float(n["temperature_k"]) >= 180.0]
    assert len(cold) == 3 and len(warm) == 7
    assert min(cold) > 0.06
    assert max(warm) < 0.016
