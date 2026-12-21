"""The committed CO2, N2 and H2S study is reproduced by the engine."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from pvt_phase_simulator.component_database import get_component
from pvt_phase_simulator.eos.predictive_kij import predict_binary_interactions
from pvt_phase_simulator.eos.saturation_pressure import (
    SaturationKind,
    calculate_saturation_pressure,
)
from pvt_phase_simulator.fluid_models import FluidMixture, MixtureComponent
from tools import run_gas_study as study

ROOT = Path(__file__).resolve().parents[1]
POINTS = study.read(ROOT / study.POINTS)
RESULTS = study.read(ROOT / study.RESULTS)
MANIFEST = json.loads((ROOT / study.MANIFEST).read_text(encoding="utf-8"))
BY_KEY = {(row["point_id"], row["model"]): row for row in RESULTS}


def test_the_points_file_is_the_one_the_manifest_hashed() -> None:
    digest = hashlib.sha256((ROOT / study.POINTS).read_bytes()).hexdigest().upper()
    assert digest == MANIFEST["points_csv_sha256"]
    counts = {s["source_id"]: s["mixture_points"] for s in MANIFEST["sources"]}
    assert sum(counts.values()) == len(POINTS) == 801
    for source, count in counts.items():
        assert sum(p["source_id"] == source for p in POINTS) == count


def test_every_point_is_a_gas_pair_strictly_inside_the_composition_range() -> None:
    for point in POINTS:
        assert point["component_1"] in study.GASES
        assert point["component_1"] != point["component_2"]
        assert 0.0 < float(point["liquid_fraction_1"]) < 1.0


def test_every_point_has_one_result_per_model() -> None:
    assert len(RESULTS) == len(POINTS) * len(study.MODELS)
    assert set(BY_KEY) == {
        (point["point_id"], model) for point in POINTS for model in study.MODELS
    }


def test_the_report_is_rendered_from_the_committed_files() -> None:
    report = (ROOT / study.REPORT).read_text(encoding="utf-8")
    assert report == study.render(POINTS, RESULTS, MANIFEST)


SAMPLE = POINTS[:: len(POINTS) // 24]


@pytest.mark.parametrize("point", SAMPLE, ids=[p["point_id"] for p in SAMPLE])
def test_a_sample_of_states_resolves_to_the_committed_numbers(
    point: dict[str, str],
) -> None:
    for model in study.MODELS:
        assert study.solve(point, model) == BY_KEY[(point["point_id"], model)]


def test_the_worst_methane_hydrogen_sulfide_state_is_a_second_liquid() -> None:
    point = next(p for p in POINTS if p["point_id"] == "coquelet2014_004")
    first = float(point["liquid_fraction_1"])
    mixture = FluidMixture(
        (
            MixtureComponent(get_component("hydrogen_sulfide"), first),
            MixtureComponent(get_component("methane"), 1.0 - first),
        )
    )
    temperature = float(point["temperature_k"])
    result = calculate_saturation_pressure(
        mixture,
        temperature,
        SaturationKind.BUBBLE_POINT,
        binary_interactions=predict_binary_interactions(mixture, temperature),
    )
    assert result.pressure_pa is not None
    assert result.pressure_pa / 1e3 / float(point["pressure_kpa"]) > 1.7
    assert result.incipient_phase is not None
    density = result.incipient_phase.root_selection.selected_compressibility_factor
    assert density is not None
    assert density < 0.25


def test_the_readme_figures_are_the_reports() -> None:
    readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    errors = study.errors_by_model(POINTS, BY_KEY)
    common = sorted(set(errors["zero"]) & set(errors["ppr78"]))
    sizes = sorted(abs(errors["ppr78"][name]) for name in common)
    average = sum(sizes) / len(sizes)
    middle = (sizes[len(sizes) // 2] + sizes[(len(sizes) - 1) // 2]) / 2
    assert f"Against {len(POINTS)} measured bubble pressures" in readme
    assert f"typical error is {middle:.0f} % (median)" in readme
    assert f"{average:.1f} % on average" in readme
