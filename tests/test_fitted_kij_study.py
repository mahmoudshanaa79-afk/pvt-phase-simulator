"""The fitted kij and its errors on unseen data follow from the committed data."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from statistics import fmean, median

import numpy as np
import pytest

from pvt_phase_simulator.component_database import get_component
from pvt_phase_simulator.eos.fitted_kij import FITTED_KIJ
from pvt_phase_simulator.eos.saturation_pressure import (
    SaturationKind,
    calculate_saturation_pressure,
)
from pvt_phase_simulator.fluid_models import FluidMixture, MixtureComponent
from tools import run_fitted_kij_study as study
from tools.fast_bubble import bubble_pressures_kpa
from tools.run_gas_study import read

ROOT = Path(__file__).resolve().parents[1]
POINTS = study.two_component_points(ROOT)
ROWS = read(ROOT / study.RESULTS)
THREE_POINTS = read(ROOT / study.THREE_POINTS)
THREE_ROWS = read(ROOT / study.THREE_RESULTS)
MANIFEST = json.loads((ROOT / study.MANIFEST).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def rule() -> study.Rule:
    return study.Rule(tuple(POINTS))


def test_the_point_files_are_the_ones_the_manifest_hashed() -> None:
    for name, record in MANIFEST["points"].items():
        content = (ROOT / name).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(content).hexdigest().upper() == record["sha256"]
        assert len(read(ROOT / name)) == record["rows"]
    library = read(ROOT / study.LIBRARY_POINTS)
    for source in MANIFEST["sources"]:
        name = source["source_id"]
        assert source["two_component_points"] == sum(
            p["source_id"] == name for p in library
        )
        assert source["three_component_points"] == sum(
            p["source_id"] == name for p in THREE_POINTS
        )


def test_the_points_are_distinct_and_physical() -> None:
    names = [p["point_id"] for p in POINTS + THREE_POINTS]
    assert len(set(names)) == len(names)
    for point in POINTS:
        assert 0.0 < float(point["liquid_fraction_1"]) < 1.0
        assert float(point["pressure_kpa"]) > 0.0
    for point in THREE_POINTS:
        for phase in ("liquid", "vapour"):
            total = sum(float(point[f"{phase}_fraction_{n}"]) for n in (1, 2, 3))
            assert total == pytest.approx(1.0, abs=0.0051)


def test_the_engine_holds_exactly_the_values_the_rule_gives(rule: study.Rule) -> None:
    fitted = {
        frozenset(get_component(name).name for name in pair): value
        for pair, value in study.fitted_values(rule).items()
    }
    assert fitted == dict(FITTED_KIJ)


def test_every_scored_kij_is_the_one_the_rule_gives(rule: study.Rule) -> None:
    for points, rows, expected in (
        (POINTS, ROWS, study.two_component_kij(rule)),
        (THREE_POINTS, THREE_ROWS, study.three_component_kij(rule, THREE_POINTS)),
    ):
        assert [row["point_id"] for row in rows] == [p["point_id"] for p in points]
        for row, choices in zip(rows, expected, strict=True):
            for name, kij in choices.items():
                assert row[f"{name}_kij"] == " ".join(f"{value:.6f}" for value in kij)


def test_no_state_is_scored_with_a_kij_that_has_seen_its_paper(
    rule: study.Rule,
) -> None:
    """Changing a paper's pressures must not move the kij used to test it."""

    target = "yucelen1999"
    pair = ("nitrogen", "propane")
    index = rule.states_of(pair)
    papers = np.array([POINTS[n]["source_id"] for n in index])
    out = papers == target
    assert out.any() and not out.all()
    changed = [
        {**point, "pressure_kpa": str(1.5 * float(point["pressure_kpa"]))}
        if point["source_id"] == target
        else point
        for point in (POINTS[n] for n in index)
    ]
    altered = study.Rule(tuple(changed))
    keep = np.flatnonzero(~out)
    assert altered.choose(keep) == rule.choose(index[~out])


def test_the_fast_solver_agrees_with_the_production_solver() -> None:
    """Every committed engine pressure, against the solver used for fitting."""

    for name in ("ppr78", "engine"):
        kij = np.array([float(row[f"{name}_kij"]) for row in ROWS])
        fast = bubble_pressures_kpa(POINTS, np.arange(len(POINTS)), kij)
        engine = np.array(
            [
                float(row[f"{name}_kpa"]) if row[f"{name}_kpa"] else np.nan
                for row in ROWS
            ]
        )
        both = np.isfinite(fast) & np.isfinite(engine)
        assert both.sum() >= 0.97 * np.isfinite(engine).sum()
        difference = np.abs(fast[both] / engine[both] - 1.0)
        assert np.mean(difference < 1e-5) > 0.99


SAMPLE = range(0, len(POINTS), len(POINTS) // 12)


@pytest.mark.parametrize("number", SAMPLE, ids=lambda n: POINTS[n]["point_id"])
def test_a_sample_of_states_resolves_to_the_committed_numbers(number: int) -> None:
    point, row = POINTS[number], ROWS[number]
    first = float(point["liquid_fraction_1"])
    status, pressure, vapour = study._solve(
        (
            (point["component_1"], point["component_2"]),
            (first, 1.0 - first),
            float(point["temperature_k"]),
            (float(row["engine_kij"]),),
        )
    )
    assert status == row["engine_status"]
    assert pressure == row["engine_kpa"]
    assert vapour[0] == row["engine_vapour"]


UNSOLVED = {
    f"{point['point_id']}-{choice}": (point, row, choice)
    for point, row in zip(POINTS, ROWS, strict=True)
    for choice in ("unseen_paper", "engine")
    if row[f"{choice}_status"] != "converged"
}
#: 0.013 mol % before the model's critical point, and a state with several roots.
OTHER_REASONS = {"ahmad2014_021", "lobo2006_005"}


def test_nearly_all_unsolved_states_are_beyond_the_critical_point() -> None:
    """The counts that the README, the changelog and the app rest on."""

    for choice, unsolved in (("unseen_paper", 19), ("engine", 17)):
        names = {p["point_id"] for p, _, c in UNSOLVED.values() if c == choice}
        assert len(names) == unsolved and names > OTHER_REASONS


@pytest.mark.parametrize("name", UNSOLVED)
def test_an_unsolved_state_carries_its_reason(name: str) -> None:
    point, row, choice = UNSOLVED[name]
    components = [get_component(point[f"component_{n}"]) for n in (1, 2)]
    first = float(point["liquid_fraction_1"])
    kij = float(row[f"{choice}_kij"])
    one, two = (component.name for component in components)
    result = calculate_saturation_pressure(
        FluidMixture(
            (
                MixtureComponent(components[0], first),
                MixtureComponent(components[1], 1.0 - first),
            )
        ),
        float(point["temperature_k"]),
        SaturationKind.BUBBLE_POINT,
        binary_interactions={(one, two): kij, (two, one): kij},
    )
    assert result.status.value == row[f"{choice}_status"]
    codes = {item.code for item in result.diagnostics}
    beyond = "SATURATION_BEYOND_CRITICAL_POINT" in codes
    assert beyond is (point["point_id"] not in OTHER_REASONS)
    if point["point_id"] == "lobo2006_005":
        assert "MULTIPLE_SATURATION_ROOTS" in codes


def test_the_report_is_rendered_from_the_committed_files() -> None:
    report = (ROOT / study.REPORT).read_text(encoding="utf-8")
    assert report == study.render(POINTS, ROWS, THREE_POINTS, THREE_ROWS, MANIFEST)


def test_the_readme_and_status_figures_are_the_reports() -> None:
    two = _shared(POINTS, ROWS, study.CHOICES)
    three = _shared(THREE_POINTS, THREE_ROWS, study.THREE_CHOICES)
    readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    assert f"On {len(POINTS)} measured two-component bubble pressures" in readme
    assert (
        f"the error is {fmean(two['unseen_paper']):.1f} % on average (median "
        f"{median(two['unseen_paper']):.1f} %), against {fmean(two['ppr78']):.1f} % "
        "for PPR78 alone"
    ) in readme
    assert (
        f"on {len(THREE_POINTS)} three-component states it is "
        f"{fmean(three['unseen_paper']):.1f} %, against {fmean(three['ppr78']):.1f} %"
    ) in readme
    status = " ".join(
        (ROOT / "docs" / "PROJECT_STATUS.md").read_text(encoding="utf-8").split()
    )
    assert (
        f"{fmean(two['ppr78']):.2f} -> {fmean(two['unseen_paper']):.2f} % (two "
        f"components) and {fmean(three['ppr78']):.2f} -> "
        f"{fmean(three['unseen_paper']):.2f} % (three components"
    ) in status


def _shared(
    points: list[dict[str, str]], rows: list[dict[str, str]], names: tuple[str, ...]
) -> dict[str, list[float]]:
    every = {name: study.errors(points, rows, name) for name in names}
    common = sorted(set.intersection(*(set(values) for values in every.values())))
    return {name: [every[name][point] for point in common] for name in names}
