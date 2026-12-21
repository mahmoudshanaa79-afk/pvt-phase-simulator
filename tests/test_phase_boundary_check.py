"""Checks for the phase-boundary check, tools/run_phase_boundary_check.py."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from pvt_phase_simulator.eos.saturation_pressure import (
    SaturationKind,
    calculate_saturation_pressure,
)
from tools import run_phase_boundary_check as check
from tools.run_coolprop_verification import solve_critical

ROOT = Path(__file__).resolve().parents[1]


def _results() -> dict[str, Any]:
    return json.loads((ROOT / check.RESULTS_FILE).read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _critical_document() -> dict[str, Any]:
    """A ThermoML-shaped record rebuilt from the committed critical points."""

    data = check.measurements(ROOT)["critical_points"]

    def dataset(
        number: int,
        prop: str,
        method: str,
        components: list[int],
        rows: list[dict[str, Any]],
        composition: bool,
    ) -> dict[str, Any]:
        out: dict[str, Any] = {
            "nPureOrMixtureDataNumber": number,
            "Component": [{"RegNum": {"nOrgNum": c}} for c in components],
            "Property": [
                {
                    "Property-MethodID": {
                        "PropertyGroup": {
                            "Criticals": {"ePropName": prop, "eMethodName": method}
                        }
                    },
                    "PropPhaseID": {"ePropPhase": "Liquid"},
                }
            ],
            "NumValues": rows,
        }
        if composition:
            out["Variable"] = [
                {
                    "nVarNumber": 1,
                    "VariableID": {
                        "VariableType": {"eComponentComposition": "Mole fraction"},
                        "RegNum": {"nOrgNum": 2},
                    },
                    "VarPhaseID": {"eVarPhase": "Liquid"},
                }
            ]
        return out

    def row(value: float, u: float, x: float | None = None) -> dict[str, Any]:
        item: dict[str, Any] = {
            "PropertyValue": [
                {
                    "nPropValue": value,
                    "CombinedUncertainty": {"nCombExpandUncertValue": u},
                }
            ]
        }
        item["VariableValue"] = [] if x is None else [{"nVarNumber": 1, "nVarValue": x}]
        return item

    tc, pc = "Critical temperature, K", "Critical pressure, kPa"
    visual, direct = "Visual observation in a stirred cell", "Direct measurement"
    points = data["methane_propane"]
    ethane = data["ethane"]
    return {
        "Citation": {
            "sDOI": check.CRITICAL_SOURCE["doi"],
            "sTitle": check.CRITICAL_SOURCE["title"],
            "sAuthor": list(check.CRITICAL_SOURCE["authors"]),
        },
        "Compound": [
            {"RegNum": {"nOrgNum": n}, "sStandardInChIKey": check.INCHIKEYS[name]}
            for n, name in check.CRITICAL_SOURCE["compounds"].items()
        ],
        "PureOrMixtureData": [
            dataset(
                1,
                tc,
                visual,
                [1],
                [row(ethane["temperature_k"], ethane["temperature_u_k"])],
                False,
            ),
            dataset(
                3,
                pc,
                direct,
                [1],
                [row(ethane["pressure_kpa"], ethane["pressure_u_kpa"])],
                False,
            ),
            dataset(
                11,
                tc,
                visual,
                [2, 3],
                [
                    row(
                        p["temperature_k"],
                        p["temperature_u_k"],
                        p["methane_mole_fraction"],
                    )
                    for p in reversed(points)
                ],
                True,
            ),
            dataset(
                12,
                pc,
                direct,
                [2, 3],
                [
                    row(
                        p["pressure_kpa"],
                        p["pressure_u_kpa"],
                        p["methane_mole_fraction"],
                    )
                    for p in points
                ],
                True,
            ),
        ],
    }


def test_the_critical_extractor_reproduces_the_committed_values() -> None:
    """Temperatures and pressures listed in opposite orders still pair by x."""

    extracted = check.extract_critical(_critical_document())
    assert extracted == check.measurements(ROOT)["critical_points"]


def test_a_critical_composition_of_the_wrong_compound_is_rejected() -> None:
    document = _critical_document()
    document["PureOrMixtureData"][2]["Variable"][0]["VariableID"]["RegNum"][
        "nOrgNum"
    ] = 3
    with pytest.raises(ValueError, match="methane fraction"):
        check.extract_critical(document)


def test_the_measurements_match_the_papers() -> None:
    data = check.measurements(ROOT)
    assert [
        p["methane_mole_fraction"] for p in data["critical_points"]["methane_propane"]
    ] == [
        0.8344,
        0.724,
        0.5762,
    ]
    feed = data["natural_gas_dew_curve"]["feed"]
    assert feed == {"methane": 0.95039, "ethane": 0.03961, "propane": 0.01}
    assert len(data["natural_gas_dew_curve"]["points"]) == 7
    assert data["raw_snapshot_retained"] is False
    assert {s["doi"] for s in data["sources"]} == {
        check.CRITICAL_SOURCE["doi"],
        check.DEW_SOURCE["doi"],
    }


def test_the_report_is_rendered_from_the_committed_results() -> None:
    assert (ROOT / check.REPORT_FILE).read_text(encoding="utf-8") == check.render(ROOT)


def test_the_critical_points_resolve_to_the_committed_numbers() -> None:
    for committed in _results()["critical_points"]:
        case = check.critical_case(committed["methane_mole_fraction"])
        for start in ("envelope", "kay"):
            fresh = solve_critical(case, start)
            assert fresh.engine_status == committed[start]["status"]
            if committed[start]["temperature_k"] is None:
                assert fresh.engine_temperature_k is None
            else:
                assert fresh.engine_temperature_k == pytest.approx(
                    committed[start]["temperature_k"], rel=1e-9
                )


def test_the_production_dew_solver_reports_what_the_results_say() -> None:
    feed = check.natural_gas_feed(ROOT)
    for committed in _results()["production_dew_solver"]:
        fresh = calculate_saturation_pressure(
            feed, committed["temperature_k"], SaturationKind.DEW_POINT
        )
        assert fresh.status.value == committed["status"]
        assert sorted({d.code for d in fresh.diagnostics}) == committed["codes"]


def test_the_dew_ambiguity_is_where_the_measurements_show_two_branches() -> None:
    """Every inconclusive temperature has two PR dew pressures, and the measured
    points there sit on both branches of the curve."""

    curve = check.read_trace(ROOT)
    for committed in _results()["production_dew_solver"]:
        roots = check.crossings_at_temperature(curve, committed["temperature_k"])
        if "MULTIPLE_SATURATION_ROOTS" in committed["codes"]:
            assert committed["status"] == "inconclusive"
            assert len(roots) == 2
    pressures = [
        p["pressure_kpa"]
        for p in check.measurements(ROOT)["natural_gas_dew_curve"]["points"]
    ]
    top = check.cricondentherm(curve)[1] / 1e3
    assert any(p < top for p in pressures) and any(p > top for p in pressures)


def test_beyond_the_pr_cricondentherm_the_solver_finds_no_dew_point() -> None:
    curve = check.read_trace(ROOT)
    warmest = check.cricondentherm(curve)[0]
    beyond = [
        c for c in _results()["production_dew_solver"] if c["temperature_k"] > warmest
    ]
    assert len(beyond) == 2
    assert all(c["status"] == "not_found" and c["pressure_pa"] is None for c in beyond)


def test_crossings_are_interpolated_between_traced_points() -> None:
    curve = [(200.0, 1.0e6), (210.0, 3.0e6), (205.0, 5.0e6)]
    assert check.crossings_at_temperature(curve, 205.0) == [2.0e6]
    assert check.crossings_at_temperature(curve, 207.5) == [2.5e6, 4.0e6]
    assert check.crossings_at_pressure(curve, 4.0e6) == [207.5]
    assert check.cricondentherm(curve) == (210.0, 3.0e6)
