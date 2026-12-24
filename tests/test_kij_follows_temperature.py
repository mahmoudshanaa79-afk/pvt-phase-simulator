"""kij that follows temperature: PPR78Interactions through every solver."""

from __future__ import annotations

import numpy as np
import pytest

from pvt_phase_simulator.component_database import get_component
from pvt_phase_simulator.eos.critical_point import solve_mixture_critical_point
from pvt_phase_simulator.eos.derivatives import (
    calculate_fixed_root_mixture_fugacity_derivatives,
)
from pvt_phase_simulator.eos.flash import calculate_two_phase_flash
from pvt_phase_simulator.eos.mixing_rules import (
    calculate_peng_robinson_mixture_parameters,
    resolve_binary_interaction_temperature_derivatives,
    resolve_binary_interactions,
)
from pvt_phase_simulator.eos.peng_robinson import calculate_compressibility_roots
from pvt_phase_simulator.eos.phase_envelope import (
    EnvelopeBranchKind,
    EnvelopeContinuationSettings,
    trace_phase_envelope_branch,
)
from pvt_phase_simulator.eos.predictive_kij import (
    PPR78Interactions,
    calculate_ppr78_kij,
    calculate_ppr78_kij_temperature_derivative,
    predict_binary_interactions,
)
from pvt_phase_simulator.eos.pseudo_arclength import (
    _active_newton_mixture,
    _state_from_saturation,
    evaluate_saturation_continuation_system,
)
from pvt_phase_simulator.eos.saturation_pressure import (
    SaturationKind,
    calculate_saturation_pressure,
)
from pvt_phase_simulator.fluid_models import (
    CARBON_DIOXIDE,
    HYDROGEN_SULFIDE,
    METHANE,
    NITROGEN,
    PROPANE,
    FluidMixture,
    MixtureComponent,
)

GAS = FluidMixture(
    (
        MixtureComponent(METHANE, 0.6),
        MixtureComponent(CARBON_DIOXIDE, 0.3),
        MixtureComponent(PROPANE, 0.1),
    )
)
MODEL = PPR78Interactions.for_mixture(GAS)


def test_values_are_the_single_temperature_prediction() -> None:
    for temperature in (220.0, 263.4, 330.0):
        assert dict(MODEL.values_at(temperature)) == predict_binary_interactions(
            GAS, temperature
        )
    assert ("Methane", "Propane") not in MODEL.values_at(250.0)


def test_mappings_are_cached_and_read_only() -> None:
    assert MODEL.values_at(250.0) is MODEL.values_at(250.0)
    with pytest.raises(TypeError):
        MODEL.values_at(250.0)[("Methane", "Carbon dioxide")] = 0.0  # type: ignore[index]


def test_a_mapping_passes_through_resolution_unchanged() -> None:
    fixed = {("Methane", "Propane"): 0.01, ("Propane", "Methane"): 0.01}
    assert resolve_binary_interactions(fixed, 250.0) is fixed
    assert resolve_binary_interactions(None, 250.0) is None
    assert resolve_binary_interaction_temperature_derivatives(fixed, 250.0) is None
    with pytest.raises(ValueError):
        resolve_binary_interactions(MODEL, -1.0)


@pytest.mark.parametrize(
    ("first", "second"),
    (
        (CARBON_DIOXIDE, METHANE),
        (HYDROGEN_SULFIDE, METHANE),
        (CARBON_DIOXIDE, PROPANE),
        (NITROGEN, get_component("isobutane")),
        (HYDROGEN_SULFIDE, NITROGEN),
    ),
)
@pytest.mark.parametrize("temperature", (220.0, 300.0, 400.0))
def test_the_slope_is_the_derivative_of_the_prediction(
    first, second, temperature: float
) -> None:
    step = 1e-2
    numerical = (
        calculate_ppr78_kij(first, second, temperature + step)
        - calculate_ppr78_kij(first, second, temperature - step)
    ) / (2.0 * step)
    exact = calculate_ppr78_kij_temperature_derivative(first, second, temperature)
    assert exact == pytest.approx(numerical, rel=1e-6, abs=1e-12)


def test_a_one_temperature_solver_uses_the_values_at_its_temperature() -> None:
    fixed = MODEL.values_at(240.0)
    with_model = calculate_saturation_pressure(
        GAS, 240.0, SaturationKind.BUBBLE_POINT, binary_interactions=MODEL
    )
    with_values = calculate_saturation_pressure(
        GAS, 240.0, SaturationKind.BUBBLE_POINT, binary_interactions=fixed
    )
    assert with_model.pressure_pa == with_values.pressure_pa
    assert with_model.binary_interactions == with_values.binary_interactions
    flash = calculate_two_phase_flash(GAS, 240.0, 4e6, MODEL)
    assert flash == calculate_two_phase_flash(GAS, 240.0, 4e6, fixed)


def test_every_envelope_point_records_the_values_at_its_own_temperature() -> None:
    branch = trace_phase_envelope_branch(
        GAS,
        EnvelopeBranchKind.BUBBLE,
        EnvelopeContinuationSettings(260.0, 4.0, maximum_points=5),
        222.0,
        binary_interactions=MODEL,
    )
    assert len(branch.points) == 5
    temperatures = {point.temperature_k for point in branch.points}
    assert len(temperatures) == 5
    for point in branch.points:
        result = point.saturation_result
        stored = {(a, b): value for a, b, value in result.binary_interactions}
        expected = MODEL.values_at(result.temperature_k)
        assert stored == {key: expected[key] for key in stored}
        assert stored
    start = calculate_peng_robinson_mixture_parameters(GAS, 222.0, 1e6, MODEL)
    assert branch.binary_interactions == start.binary_interactions


def _continuation_state() -> np.ndarray:
    result = calculate_saturation_pressure(
        GAS, 235.0, SaturationKind.BUBBLE_POINT, binary_interactions=MODEL
    )
    _, active = _active_newton_mixture(GAS)
    return np.array(_state_from_saturation(result, active))


def test_the_arclength_temperature_column_includes_the_kij_slope() -> None:
    state = _continuation_state()

    def residuals(shift: float, interactions: object) -> np.ndarray:
        moved = state.copy()
        moved[-1] += shift
        evaluation = evaluate_saturation_continuation_system(
            GAS, EnvelopeBranchKind.BUBBLE, moved, binary_interactions=interactions
        )
        return np.array(evaluation.residuals)

    step = 1e-6
    numerical = (residuals(step, MODEL) - residuals(-step, MODEL)) / (2.0 * step)
    evaluation = evaluate_saturation_continuation_system(
        GAS, EnvelopeBranchKind.BUBBLE, state, binary_interactions=MODEL
    )
    exact = np.array([row[-1] for row in evaluation.jacobian])
    np.testing.assert_allclose(exact, numerical, rtol=1e-6, atol=1e-9)
    frozen = evaluate_saturation_continuation_system(
        GAS,
        EnvelopeBranchKind.BUBBLE,
        state,
        binary_interactions=MODEL.values_at(float(np.exp(state[-1]))),
    )
    assert np.max(np.abs(np.array([row[-1] for row in frozen.jacobian]) - exact)) > 1e-3


def _vapour_parameters():  # type: ignore[no-untyped-def]
    values = MODEL.values_at(250.0)
    parameters = calculate_peng_robinson_mixture_parameters(GAS, 250.0, 3e6, values)
    root = max(calculate_compressibility_roots(parameters.A_mix, parameters.B_mix))
    return values, parameters, root


def test_without_a_slope_the_derivatives_are_unchanged() -> None:
    values, parameters, root = _vapour_parameters()
    plain = calculate_fixed_root_mixture_fugacity_derivatives(parameters, root, values)
    zero = calculate_fixed_root_mixture_fugacity_derivatives(
        parameters,
        root,
        values,
        binary_interaction_temperature_derivatives=dict.fromkeys(values, 0.0),
    )
    assert plain == zero


@pytest.mark.parametrize(
    ("slopes", "message"),
    (
        ({("Methane", "Carbon dioxide"): 1e-4}, "symmetric"),
        ({("Methane", "Water"): 1e-4, ("Water", "Methane"): 1e-4}, "no kij slope"),
        ({("Methane", "Methane"): 1e-4}, "no kij slope"),
        (
            {
                ("Methane", "Propane"): float("nan"),
                ("Propane", "Methane"): float("nan"),
            },
            "finite",
        ),
    ),
)
def test_bad_slopes_are_refused(
    slopes: dict[tuple[str, str], float], message: str
) -> None:
    values, parameters, root = _vapour_parameters()
    with pytest.raises(ValueError, match=message):
        calculate_fixed_root_mixture_fugacity_derivatives(
            parameters,
            root,
            values,
            binary_interaction_temperature_derivatives=slopes,
        )


def test_the_critical_point_is_consistent_with_kij_at_its_temperature() -> None:
    moving = solve_mixture_critical_point(GAS, 250.0, 8e6, MODEL)
    assert moving.temperature_k is not None and moving.pressure_pa is not None
    frozen = solve_mixture_critical_point(
        GAS, 250.0, 8e6, MODEL.values_at(moving.temperature_k)
    )
    assert frozen.temperature_k == pytest.approx(moving.temperature_k, rel=1e-7)
    assert frozen.pressure_pa == pytest.approx(moving.pressure_pa, rel=1e-6)


def test_duplicate_or_unknown_components_are_refused() -> None:
    with pytest.raises(ValueError, match="distinct"):
        PPR78Interactions((METHANE, METHANE))


def test_fixed_hydrocarbon_values_join_the_predicted_ones() -> None:
    model = PPR78Interactions.for_mixture(GAS, (("Methane", "Propane", 0.0021),))
    values = model.values_at(250.0)
    assert values[("Propane", "Methane")] == values[("Methane", "Propane")] == 0.0021
    assert (
        values[("Methane", "Carbon dioxide")]
        == MODEL.values_at(250.0)[("Methane", "Carbon dioxide")]
    )
    assert ("Methane", "Propane") not in model.temperature_derivatives_at(250.0)
    assert model.values_at(250.0) is model.values_at(250.0)


@pytest.mark.parametrize(
    "fixed",
    (
        (("Methane", "Carbon dioxide", 0.1),),
        (("Methane", "Ethane", 0.0),),
        (("Methane", "Methane", 0.0),),
        (("Methane", "Propane", 0.0), ("Propane", "Methane", 0.0)),
        (("Methane", "Propane", float("inf")),),
    ),
)
def test_bad_fixed_values_are_refused(
    fixed: tuple[tuple[str, str, float], ...],
) -> None:
    with pytest.raises(ValueError):
        PPR78Interactions.for_mixture(GAS, fixed)
