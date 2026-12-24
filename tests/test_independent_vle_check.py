"""Checks for the independent VLE check, tools/run_independent_vle_check.py."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from tools import run_independent_vle_check as check
from tools.run_ppr78_study import fitted_kij

ROOT = Path(__file__).resolve().parents[1]


def _points() -> list[check.Point]:
    return check.read_points(ROOT)


def _dataset(
    number: int,
    source: check.Source,
    prop: tuple[str, str, str, int | None],
    values: list[tuple[float, float, float, float | None]],
) -> dict[str, Any]:
    """A minimal ThermoML dataset; values are (T, x_light, property, U)."""

    light = min(source.compounds)
    method_id: dict[str, Any] = {
        "PropertyGroup": {"Group": {"ePropName": prop[0], "eMethodName": prop[1]}}
    }
    if prop[3] is not None:
        method_id["RegNum"] = {"nOrgNum": prop[3]}
    rows = []
    for t, x, v, u in values:
        value: dict[str, Any] = {"nPropValue": v}
        if u is not None:
            value["CombinedUncertainty"] = {"nCombExpandUncertValue": u}
        rows.append(
            {
                "VariableValue": [
                    {"nVarNumber": 1, "nVarValue": x},
                    {"nVarNumber": 2, "nVarValue": t},
                ],
                "PropertyValue": [value],
            }
        )
    return {
        "nPureOrMixtureDataNumber": number,
        "Component": [{"RegNum": {"nOrgNum": n}} for n in source.compounds],
        "Property": [
            {"Property-MethodID": method_id, "PropPhaseID": {"ePropPhase": prop[2]}}
        ],
        "Variable": [
            {
                "nVarNumber": 1,
                "VariableID": {
                    "VariableType": {"eComponentComposition": "Mole fraction"},
                    "RegNum": {"nOrgNum": light},
                },
                "VarPhaseID": {"eVarPhase": "Liquid"},
            },
            {
                "nVarNumber": 2,
                "VariableID": {"VariableType": {"eTemperature": "Temperature, K"}},
                "VarPhaseID": {"eVarPhase": "Liquid"},
            },
        ],
        "NumValues": rows,
    }


def _document(source: check.Source, *, reverse_vapour: bool = False) -> dict[str, Any]:
    own = [p for p in _points() if p.source_id == source.source_id]
    pressure_rows = sorted(own, key=lambda p: p.pressure_row)
    vapour_rows = sorted(own, key=lambda p: p.vapour_row)
    if reverse_vapour:
        vapour_rows.reverse()
    light = min(source.compounds)
    return {
        "Citation": {
            "sDOI": source.doi,
            "sTitle": source.title,
            "sAuthor": list(source.authors),
        },
        "Compound": [
            {"RegNum": {"nOrgNum": n}, "sStandardInChIKey": check.INCHIKEYS[name]}
            for n, name in source.compounds.items()
        ],
        "PureOrMixtureData": [
            _dataset(
                source.pressure_dataset,
                source,
                (check.PRESSURE_PROPERTY, source.pressure_method, "Liquid", None),
                [
                    (p.temperature_k, p.liquid_light, p.pressure_kpa, p.pressure_u_kpa)
                    for p in pressure_rows
                ],
            ),
            _dataset(
                source.vapour_dataset,
                source,
                ("Mole fraction", source.vapour_method, "Gas", light),
                [
                    (p.temperature_k, p.liquid_light, p.vapour_light, p.vapour_light_u)
                    for p in vapour_rows
                ],
            ),
        ],
    }


@pytest.mark.parametrize("source", check.SOURCES, ids=lambda s: s.source_id)
def test_the_extractor_reproduces_the_committed_points(source: check.Source) -> None:
    extracted = check.extract(source, _document(source))
    committed = [p for p in _points() if p.source_id == source.source_id]
    assert [asdict(p) for p in extracted] == [asdict(p) for p in committed]


@pytest.mark.parametrize("source", check.SOURCES, ids=lambda s: s.source_id)
def test_vapour_rows_are_paired_by_state_not_by_position(source: check.Source) -> None:
    extracted = check.extract(source, _document(source, reverse_vapour=True))
    committed = [p for p in _points() if p.source_id == source.source_id]
    for new, old in zip(extracted, committed, strict=True):
        new_fields, old_fields = asdict(new), asdict(old)
        new_row, old_row = new_fields.pop("vapour_row"), old_fields.pop("vapour_row")
        assert new_fields == old_fields
        assert new_row == source.row_count + 1 - old_row


def test_a_composition_of_the_wrong_compound_is_rejected() -> None:
    source = check.SOURCES[0]
    document = _document(source)
    variable = document["PureOrMixtureData"][0]["Variable"][0]
    variable["VariableID"]["RegNum"]["nOrgNum"] = max(source.compounds)
    with pytest.raises(ValueError, match="independent variable"):
        check.extract(source, document)


def test_a_different_record_is_rejected() -> None:
    document = _document(check.SOURCES[0])
    with pytest.raises(ValueError, match="citation"):
        check.extract(check.SOURCES[1], document)


def test_the_committed_points_match_the_records() -> None:
    points = _points()
    for source in check.SOURCES:
        own = [p for p in points if p.source_id == source.source_id]
        assert len(own) == source.row_count
        assert all(p.system_id == source.system_id for p in own)
    assert sum(not p.pure_end for p in points) == 60 + 70 + 36
    for point in points:
        assert point.pure_end == (point.liquid_light in (0.0, 1.0))


def test_the_manifest_matches_the_points_and_the_sources() -> None:
    manifest = json.loads((ROOT / check.MANIFEST_FILE).read_text(encoding="utf-8"))
    digest = hashlib.sha256((ROOT / check.POINTS_FILE).read_bytes()).hexdigest()
    assert manifest["points_csv_sha256"] == digest.upper()
    assert manifest["raw_snapshot_retained"] is False
    assert manifest == check.manifest(ROOT)


def test_the_report_is_rendered_from_the_committed_states() -> None:
    assert (ROOT / check.REPORT_FILE).read_text(encoding="utf-8") == check.render(ROOT)


def test_the_committed_states_cover_every_point_and_model() -> None:
    fitted = fitted_kij(ROOT)
    rows = check.read_csv(ROOT / check.STATES_FILE)
    expected = {(p.point_id, m) for p in _points() for m in check.models_for(p, fitted)}
    assert len(rows) == len(expected)
    assert {(r["point_id"], r["model"]) for r in rows} == expected


def test_the_kij_column_is_the_stated_model() -> None:
    fitted = fitted_kij(ROOT)
    points = {p.point_id: p for p in _points()}
    for row in check.read_csv(ROOT / check.STATES_FILE):
        expected = check.model_kij(points[row["point_id"]], row["model"], fitted)
        assert float(row["kij"]) == expected


@pytest.mark.parametrize("model", check.MODELS)
def test_a_sample_of_states_resolves_to_the_committed_numbers(model: str) -> None:
    fitted = fitted_kij(ROOT)
    points = {p.point_id: p for p in _points()}
    rows = [r for r in check.read_csv(ROOT / check.STATES_FILE) if r["model"] == model]
    for row in rows[::11]:
        point = points[row["point_id"]]
        fresh = check.solve(point, model, check.model_kij(point, model, fitted))
        assert fresh.status == row["status"]
        assert fresh.predicted_pressure_pa == pytest.approx(
            float(row["predicted_pressure_pa"]), rel=1e-9
        )


def test_every_state_converged_under_every_model() -> None:
    rows = check.read_csv(ROOT / check.STATES_FILE)
    assert all(r["status"] == "converged" for r in rows)


def test_raoult_yardstick_uses_the_records_own_pure_pressures() -> None:
    """A hand-checkable case: one propane + n-butane state at 293.15 K."""

    points = _points()
    pure = {
        p.liquid_light: p.pressure_kpa
        for p in points
        if p.source_id == "seong2008" and p.pure_end and p.temperature_k == 293.15
    }
    assert pure == {1.0: 833.0, 0.0: 208.0}
    yardstick = check.raoult(points, check.read_csv(ROOT / check.STATES_FILE))
    assert yardstick["han2012"]["n"] == 0
    assert yardstick["seong2008"]["n"] == 70
    assert yardstick["lim2004"]["n"] == 36
