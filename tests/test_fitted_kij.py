"""FittedGasInteractions: fitted kij where listed, PPR78 for every other gas pair."""

from __future__ import annotations

from itertools import combinations

import pytest

from pvt_phase_simulator.component_database import get_component
from pvt_phase_simulator.eos.critical_point import solve_mixture_critical_point
from pvt_phase_simulator.eos.fitted_kij import (
    FITTED_KIJ,
    HANDOVER_TEMPERATURES_K,
    FittedGasInteractions,
    fitted_weight,
    fitted_weight_temperature_derivative,
)
from pvt_phase_simulator.eos.phase_envelope import (
    EnvelopeBranchKind,
    EnvelopeContinuationSettings,
    trace_phase_envelope_branch,
)
from pvt_phase_simulator.eos.predictive_kij import (
    COMPONENT_GROUPS,
    PREDICTED_KIJ_COMPONENTS,
    PPR78Interactions,
)
from pvt_phase_simulator.eos.saturation_pressure import (
    SaturationKind,
    calculate_saturation_pressure,
)
from pvt_phase_simulator.fluid_models import (
    ETHANE,
    HYDROGEN_SULFIDE,
    METHANE,
    NITROGEN,
    PROPANE,
    FluidMixture,
    MixtureComponent,
)

EIGHT = tuple(
    get_component(name)
    for name in (
        "methane",
        "ethane",
        "propane",
        "isobutane",
        "n_butane",
        "carbon_dioxide",
        "nitrogen",
        "hydrogen_sulfide",
    )
)
EVERYTHING = FluidMixture(tuple(MixtureComponent(c, 0.125) for c in EIGHT))
MODEL = FittedGasInteractions.for_mixture(EVERYTHING)
#: No CO2, so it may be cooled through the hand-over range.
COLD_GAS = FluidMixture(
    (
        MixtureComponent(METHANE, 0.70),
        MixtureComponent(ETHANE, 0.15),
        MixtureComponent(PROPANE, 0.05),
        MixtureComponent(NITROGEN, 0.10),
    )
)


def test_every_listed_pair_is_a_known_gas_pair() -> None:
    assert FITTED_KIJ
    for pair, value in FITTED_KIJ.items():
        assert len(pair) == 2 and pair <= set(COMPONENT_GROUPS)
        assert pair & PREDICTED_KIJ_COMPONENTS
        assert -0.1 < value < 0.3


@pytest.mark.parametrize("temperature", (200.0, 260.0, 298.15, 450.0))
def test_warm_values_are_the_fitted_or_the_predicted_ones(temperature: float) -> None:
    values = MODEL.values_at(temperature)
    predicted = MODEL.predicted.values_at(temperature)
    slopes = MODEL.temperature_derivatives_at(temperature)
    predicted_slopes = MODEL.predicted.temperature_derivatives_at(temperature)
    assert set(values) == set(predicted)
    for pair in predicted:
        fitted = FITTED_KIJ.get(frozenset(pair))
        if fitted is None:
            assert values[pair] == predicted[pair]
            assert slopes[pair] == predicted_slopes[pair]
        else:
            assert values[pair] == fitted
            assert slopes[pair] == 0.0


def test_hydrocarbon_pairs_are_never_given_a_value() -> None:
    values = MODEL.values_at(300.0)
    for first, second in combinations(EIGHT[:5], 2):
        assert (first.name, second.name) not in values


@pytest.mark.parametrize("temperature", (90.0, 150.0, 170.0))
def test_cold_values_are_the_prediction(temperature: float) -> None:
    assert MODEL.values_at(temperature) == MODEL.predicted.values_at(temperature)
    assert MODEL.temperature_derivatives_at(
        temperature
    ) == MODEL.predicted.temperature_derivatives_at(temperature)


def test_the_hand_over_is_smooth_and_monotonic() -> None:
    low, high = HANDOVER_TEMPERATURES_K
    assert fitted_weight(low) == 0.0 and fitted_weight(high) == 1.0
    assert fitted_weight((low + high) / 2.0) == pytest.approx(0.5, abs=1e-15)
    weights = [fitted_weight(low + n * (high - low) / 60) for n in range(61)]
    assert weights == sorted(weights)
    for edge in (low, high):
        assert fitted_weight_temperature_derivative(edge) == 0.0


@pytest.mark.parametrize("temperature", (160.0, 171.0, 180.0, 185.0, 199.0, 240.0))
def test_the_slope_is_the_derivative_of_the_value(temperature: float) -> None:
    step = 1e-3
    above = MODEL.values_at(temperature + step)
    below = MODEL.values_at(temperature - step)
    slopes = MODEL.temperature_derivatives_at(temperature)
    for pair, slope in slopes.items():
        numerical = (above[pair] - below[pair]) / (2.0 * step)
        assert slope == pytest.approx(numerical, rel=1e-5, abs=1e-10)


@pytest.mark.parametrize("temperature", (0.0, -1.0, float("nan"), float("inf")))
def test_bad_temperatures_are_refused(temperature: float) -> None:
    for call in (
        MODEL.values_at,
        MODEL.temperature_derivatives_at,
        fitted_weight,
        fitted_weight_temperature_derivative,
    ):
        with pytest.raises(ValueError):
            call(temperature)


def test_a_fixed_hydrocarbon_value_is_kept_and_a_gas_one_refused() -> None:
    model = FittedGasInteractions.for_mixture(
        COLD_GAS, (("Methane", "Propane", 0.0021),)
    )
    assert model.values_at(250.0)[("Propane", "Methane")] == 0.0021
    with pytest.raises(ValueError, match="cannot be fixed"):
        FittedGasInteractions.for_mixture(COLD_GAS, (("Methane", "Nitrogen", 0.03),))


def test_a_mixture_without_a_listed_pair_is_exactly_ppr78() -> None:
    mixture = FluidMixture(
        (
            MixtureComponent(METHANE, 0.6),
            MixtureComponent(HYDROGEN_SULFIDE, 0.4),
        )
    )
    results = [
        calculate_saturation_pressure(
            mixture, 260.0, SaturationKind.BUBBLE_POINT, binary_interactions=model
        )
        for model in (
            FittedGasInteractions.for_mixture(mixture),
            PPR78Interactions.for_mixture(mixture),
        )
    ]
    assert results[0] == results[1]


def test_the_envelope_crosses_the_hand_over_with_the_kij_of_each_point() -> None:
    model = FittedGasInteractions.for_mixture(COLD_GAS)
    branch = trace_phase_envelope_branch(
        COLD_GAS,
        EnvelopeBranchKind.BUBBLE,
        EnvelopeContinuationSettings(205.0, 5.0),
        165.0,
        binary_interactions=model,
    )
    temperatures = [point.temperature_k for point in branch.points]
    assert min(temperatures) < 170.0 and max(temperatures) > 200.0
    inside = [p for p in branch.points if 170.0 < p.temperature_k < 200.0]
    assert len(inside) >= 2
    for point in (inside[0], inside[-1]):
        alone = calculate_saturation_pressure(
            COLD_GAS,
            point.temperature_k,
            SaturationKind.BUBBLE_POINT,
            binary_interactions=model.values_at(point.temperature_k),
        )
        assert alone.pressure_pa == pytest.approx(point.pressure_pa, rel=1e-6)


def test_the_critical_point_uses_the_kij_at_its_own_temperature() -> None:
    model = FittedGasInteractions.for_mixture(COLD_GAS)
    moving = solve_mixture_critical_point(COLD_GAS, 220.0, 7e6, model)
    assert moving.temperature_k is not None and moving.pressure_pa is not None
    fixed = solve_mixture_critical_point(
        COLD_GAS, 220.0, 7e6, model.values_at(moving.temperature_k)
    )
    assert fixed.temperature_k == pytest.approx(moving.temperature_k, rel=1e-7)
    assert fixed.pressure_pa == pytest.approx(moving.pressure_pa, rel=1e-6)
