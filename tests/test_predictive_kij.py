"""PPR78 kij for CO2, N2 and H2S pairs, and the refusal of solid-CO2 states."""

from __future__ import annotations

import csv
import json
from decimal import Decimal
from itertools import combinations
from math import sqrt
from pathlib import Path

import pytest

from pvt_phase_simulator.component_database import get_component
from pvt_phase_simulator.eos.critical_point import solve_mixture_critical_point
from pvt_phase_simulator.eos.flash import calculate_two_phase_flash
from pvt_phase_simulator.eos.mixing_rules import (
    CARBON_DIOXIDE_MINIMUM_TEMPERATURE_K,
    CARBON_DIOXIDE_NAME,
    SolidCarbonDioxideError,
    calculate_peng_robinson_mixture_parameters,
)
from pvt_phase_simulator.eos.phase_envelope import (
    EnvelopeBranchKind,
    EnvelopeContinuationSettings,
    trace_phase_envelope_branch,
)
from pvt_phase_simulator.eos.phase_stability import analyze_mixture_phase_stability
from pvt_phase_simulator.eos.predictive_kij import (
    COMPONENT_GROUPS,
    GROUP_CONSTANTS_MPA,
    PREDICTED_KIJ_COMPONENTS,
    calculate_ppr78_kij,
    predict_binary_interactions,
)
from pvt_phase_simulator.eos.saturation_pressure import (
    SaturationKind,
    calculate_saturation_pressure,
)
from pvt_phase_simulator.fluid_models import (
    CARBON_DIOXIDE,
    ETHANE,
    HYDROGEN_SULFIDE,
    METHANE,
    NITROGEN,
    PROPANE,
    Component,
    FluidMixture,
    MixtureComponent,
)

ROOT = Path(__file__).resolve().parents[1]
HYDROCARBONS = tuple(
    get_component(name)
    for name in ("methane", "ethane", "propane", "isobutane", "n_butane")
)
GASES = (CARBON_DIOXIDE, NITROGEN, HYDROGEN_SULFIDE)


def mixture(*parts: tuple[Component, float]) -> FluidMixture:
    return FluidMixture(tuple(MixtureComponent(item, x) for item, x in parts))


def test_the_database_holds_the_recorded_table_values_exactly() -> None:
    values = json.loads(
        (ROOT / "data" / "gases_table5_values.json").read_text(encoding="utf-8")
    )["components"]
    with (ROOT / "data" / "component_properties.csv").open(
        encoding="utf-8", newline=""
    ) as source:
        rows = {(r["component_id"], r["property"]): r for r in csv.DictReader(source)}
    assert set(values) == {"carbon_dioxide", "nitrogen", "hydrogen_sulfide"}
    for name, printed in values.items():
        expected = {
            "critical_temperature": Decimal(printed["critical_temperature_k"]),
            "critical_pressure": Decimal(printed["critical_pressure_kpa"]) * 1000,
            "acentric_factor": Decimal(printed["acentric_factor"]),
        }
        for name_of_property, value in expected.items():
            row = rows[(name, name_of_property)]
            assert Decimal(row["value"]) == value
            assert printed["cas"] in row["property_source_identity"]


def test_every_gas_pair_has_every_constant_it_needs() -> None:
    needed = set()
    for gas in PREDICTED_KIJ_COMPONENTS:
        for other in set(COMPONENT_GROUPS) - {gas}:
            groups = set(COMPONENT_GROUPS[gas]) | set(COMPONENT_GROUPS[other])
            needed |= {frozenset(pair) for pair in combinations(groups, 2)}
    assert needed == set(GROUP_CONSTANTS_MPA)


def test_the_constants_agree_with_the_authors_open_chapter() -> None:
    # Table 1 of https://www.intechopen.com/chapters/45945, printed to four
    # significant figures; the thesis table used in the engine has two decimals.
    chapter = {
        ("CO2", "CH4"): (137.3, 194.2),
        ("CO2", "C2H6"): (135.5, 239.5),
        ("N2", "CH4"): (37.90, 37.20),
        ("N2", "C2H6"): (61.59, 84.92),
        ("N2", "CO2"): (98.42, 221.4),
        ("H2S", "CH4"): (181.2, 288.9),
        ("H2S", "C2H6"): (157.2, 217.1),
        ("H2S", "CO2"): (134.9, 201.4),
        ("H2S", "N2"): (319.5, 550.1),
    }
    for pair, printed in chapter.items():
        assert GROUP_CONSTANTS_MPA[frozenset(pair)] == pytest.approx(
            printed, rel=5e-4, abs=0.006
        )


def _pure(component: Component, temperature: float) -> tuple[float, float]:
    """a(T) and b written out again, independently of the engine's functions."""

    gas_constant = 8.31446261815324
    critical = component.critical_temperature_k
    omega = component.acentric_factor
    kappa = 0.37464 + 1.54226 * omega - 0.26992 * omega**2
    alpha = (1.0 + kappa * (1.0 - sqrt(temperature / critical))) ** 2
    pressure = component.critical_pressure_pa
    return (
        0.45724 * (gas_constant * critical) ** 2 / pressure * alpha,
        0.07780 * gas_constant * critical / pressure,
    )


@pytest.mark.parametrize("temperature", (150.0, 230.0, 298.15, 340.0))
def test_kij_matches_the_published_formula_written_out_by_hand(
    temperature: float,
) -> None:
    def energy(first: str, second: str) -> float:
        a_kl, b_kl = GROUP_CONSTANTS_MPA[frozenset((first, second))]
        return 1e6 * a_kl * (298.15 / temperature) ** (b_kl / a_kl - 1.0)

    def kij(first: Component, second: Component, interaction: float) -> float:
        (a_1, b_1), (a_2, b_2) = (_pure(c, temperature) for c in (first, second))
        difference = sqrt(a_1) / b_1 - sqrt(a_2) / b_2
        return (interaction - difference**2) / (2.0 * sqrt(a_1 * a_2) / (b_1 * b_2))

    # One group each: the double sum is the group energy itself.
    assert calculate_ppr78_kij(HYDROGEN_SULFIDE, METHANE, temperature) == pytest.approx(
        kij(HYDROGEN_SULFIDE, METHANE, energy("H2S", "CH4")), rel=1e-10
    )
    # Propane is 2/3 CH3 and 1/3 CH2.
    propane = (
        2.0 / 3.0 * energy("CO2", "CH3")
        + 1.0 / 3.0 * energy("CO2", "CH2")
        - 2.0 / 9.0 * energy("CH3", "CH2")
    )
    assert calculate_ppr78_kij(CARBON_DIOXIDE, PROPANE, temperature) == pytest.approx(
        kij(CARBON_DIOXIDE, PROPANE, propane), rel=1e-10
    )


def test_the_mapping_is_symmetric_and_leaves_hydrocarbon_pairs_out() -> None:
    fluid = mixture(
        (METHANE, 0.6), (ETHANE, 0.1), (CARBON_DIOXIDE, 0.2), (NITROGEN, 0.1)
    )
    mapping = predict_binary_interactions(fluid, 260.0)
    assert len(mapping) == 2 * 5
    for (first, second), value in mapping.items():
        assert mapping[(second, first)] == value
        assert {first, second} & PREDICTED_KIJ_COMPONENTS
    parameters = calculate_peng_robinson_mixture_parameters(fluid, 260.0, 5e6, mapping)
    assert parameters.defaulted_binary_interaction_pairs == (("Ethane", "Methane"),)


def test_a_mixture_without_these_gases_gets_no_prediction() -> None:
    fluid = mixture(*((component, 0.2) for component in HYDROCARBONS))
    assert predict_binary_interactions(fluid, 300.0) == {}
    with pytest.raises(ValueError, match="validated kij = 0"):
        calculate_ppr78_kij(METHANE, PROPANE, 300.0)


def test_kij_changes_with_temperature_so_a_mapping_has_one_temperature() -> None:
    cold = calculate_ppr78_kij(HYDROGEN_SULFIDE, METHANE, 190.0)
    warm = calculate_ppr78_kij(HYDROGEN_SULFIDE, METHANE, 344.0)
    assert cold - warm > 0.02


@pytest.mark.parametrize("bad", (0.0, -1.0, float("nan")))
def test_the_temperature_must_be_positive(bad: float) -> None:
    with pytest.raises(ValueError):
        calculate_ppr78_kij(NITROGEN, METHANE, bad)


# --- solid CO2 -------------------------------------------------------------------


def _saturation(fluid: FluidMixture, temperature: float) -> object:
    return calculate_saturation_pressure(fluid, temperature, SaturationKind.DEW_POINT)


def _flash(fluid: FluidMixture, temperature: float) -> object:
    return calculate_two_phase_flash(fluid, temperature, 5e6)


def _stability(fluid: FluidMixture, temperature: float) -> object:
    return analyze_mixture_phase_stability(fluid, temperature, 5e6)


@pytest.mark.parametrize("solver", (_flash, _saturation, _stability))
@pytest.mark.parametrize("carbon_dioxide", (1e-6, 0.2, 1.0))
def test_every_solver_refuses_a_carbon_dioxide_mixture_below_the_limit(
    solver, carbon_dioxide: float
) -> None:
    fluid = mixture((METHANE, 1.0 - carbon_dioxide), (CARBON_DIOXIDE, carbon_dioxide))
    with pytest.raises(SolidCarbonDioxideError, match="solid CO2 can form"):
        solver(fluid, 216.59)


def test_the_limit_is_the_pure_triple_point_rounded_up() -> None:
    # Triple point of pure CO2 (Span & Wagner): 216.592 K.
    assert 216.592 < CARBON_DIOXIDE_MINIMUM_TEMPERATURE_K <= 216.6
    assert CARBON_DIOXIDE_NAME == CARBON_DIOXIDE.name
    fluid = mixture((METHANE, 0.8), (CARBON_DIOXIDE, 0.2))
    limit = CARBON_DIOXIDE_MINIMUM_TEMPERATURE_K
    calculate_peng_robinson_mixture_parameters(fluid, limit, 1e6)


def test_mixtures_without_carbon_dioxide_are_not_restricted() -> None:
    absent = mixture((METHANE, 1.0), (CARBON_DIOXIDE, 0.0))
    cold = mixture((METHANE, 0.8), (NITROGEN, 0.2))
    for fluid in (absent, cold):
        calculate_peng_robinson_mixture_parameters(fluid, 120.0, 1e5)


def test_a_cooling_envelope_stops_above_the_limit_and_keeps_its_points() -> None:
    fluid = mixture((METHANE, 0.6), (CARBON_DIOXIDE, 0.4))
    branch = trace_phase_envelope_branch(
        fluid,
        EnvelopeBranchKind.DEW,
        EnvelopeContinuationSettings(205.0, -3.0),
        228.0,
        binary_interactions=predict_binary_interactions(fluid, 228.0),
    )
    temperatures = [point.temperature_k for point in branch.points]
    assert len(temperatures) >= 3
    assert min(temperatures) >= CARBON_DIOXIDE_MINIMUM_TEMPERATURE_K


def test_the_critical_point_solver_reports_the_refusal() -> None:
    fluid = mixture((METHANE, 0.6), (CARBON_DIOXIDE, 0.4))
    result = solve_mixture_critical_point(fluid, 210.0, 6e6)
    assert result.temperature_k is None
    assert "solid CO2" in (result.termination_reason or "")


# --- pure gases -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "temperature", "reference_pa", "error_percent"),
    # Saturation pressures from the CoolProp 6.6.0 reference equations, and the
    # difference of this engine from them: a record of accuracy, not a target.
    (
        ("carbon_dioxide", 220.0, 599130.449, -0.53),
        ("carbon_dioxide", 250.0, 1785044.243, -0.79),
        ("carbon_dioxide", 280.0, 4160739.119, -0.02),
        ("carbon_dioxide", 300.0, 6713078.063, 0.21),
        ("nitrogen", 80.0, 136871.774, 0.92),
        ("nitrogen", 100.0, 778274.982, 0.30),
        ("nitrogen", 115.0, 1937041.265, 0.57),
        ("nitrogen", 124.0, 3056177.35, 0.32),
        ("hydrogen_sulfide", 200.0, 50340.07, 3.62),
        ("hydrogen_sulfide", 250.0, 489338.295, 0.22),
        ("hydrogen_sulfide", 300.0, 2110257.627, -0.01),
        ("hydrogen_sulfide", 360.0, 7171266.519, 0.58),
    ),
)
def test_pure_gas_saturation_pressure_against_reference_equations(
    name: str, temperature: float, reference_pa: float, error_percent: float
) -> None:
    result = calculate_saturation_pressure(
        mixture((get_component(name), 1.0)), temperature, SaturationKind.BUBBLE_POINT
    )
    assert result.pressure_pa is not None
    difference = 100.0 * (result.pressure_pa / reference_pa - 1.0)
    assert difference == pytest.approx(error_percent, abs=0.02)
