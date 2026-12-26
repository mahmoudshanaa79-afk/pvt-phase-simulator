"""Following the bubble-point curve where the pressure search finds nothing (P15)."""

from __future__ import annotations

from itertools import combinations
from math import fsum, log

import numpy as np
import pytest

from pvt_phase_simulator.component_database import get_component
from pvt_phase_simulator.eos import saturation_pressure as module
from pvt_phase_simulator.eos.bubble_curve import (
    BubbleCurve,
    BubbleCurveEnd,
    follow_bubble_curves,
)
from pvt_phase_simulator.eos.critical_point import (
    CriticalPointStatus,
    solve_mixture_critical_point,
)
from pvt_phase_simulator.eos.mixing_rules import (
    BinaryInteractionMapping,
    calculate_mixture_compressibility_roots,
    calculate_peng_robinson_mixture_parameters,
)
from pvt_phase_simulator.eos.mixture_fugacity import (
    calculate_mixture_fugacity_coefficients,
)
from pvt_phase_simulator.eos.phase_stability import PhaseStabilityStatus
from pvt_phase_simulator.eos.saturation_pressure import (
    BEYOND_CRITICAL_DIAGNOSTIC_CODE,
    BUBBLE_CURVE_DIAGNOSTIC_CODE,
    SaturationKind,
    SaturationPressureResult,
    SaturationStatus,
    calculate_saturation_pressure,
)
from pvt_phase_simulator.fluid_models import FluidMixture, MixtureComponent

#: Component ids, liquid mole fractions, temperature (K), kij in pair order.
State = tuple[tuple[str, ...], tuple[float, ...], float, tuple[float, ...]]

#: Measured states of the kij study, close to a critical point, that the pressure
#: search leaves without an answer.
NEAR_CRITICAL: tuple[State, ...] = (
    (("carbon_dioxide", "propane"), (0.682, 0.318), 313.15, (0.128871,)),
    (("carbon_dioxide", "methane"), (0.400637, 0.599363), 238.36, (0.099888,)),
    (("hydrogen_sulfide", "isobutane"), (0.9881, 0.0119), 372.15, (0.02515,)),
    (
        ("nitrogen", "carbon_dioxide", "n_butane"),
        (0.3002, 0.6224, 0.0774),
        270.0,
        (-0.02, 0.097, 0.131),
    ),
)
#: A measured state that lies beyond the critical composition of the model.
BEYOND: State = (("hydrogen_sulfide", "n_butane"), (0.802, 0.198), 376.45, (0.071,))
#: A measured state 0.013 mol % before the critical composition of the model.
ALMOST_CRITICAL: State = (
    ("carbon_dioxide", "methane"),
    (0.974, 0.026),
    302.15,
    (0.11189,),
)
#: Beyond the critical composition, on a curve where rounding used to matter.
JUST_BEYOND: State = (
    ("hydrogen_sulfide", "isobutane"),
    (0.8786, 0.1214),
    371.15,
    (0.048,),
)
#: Ordinary states, far from critical, that the pressure search solves.
ORDINARY: tuple[State, ...] = (
    (("propane", "n_butane"), (0.4, 0.6), 300.0, (0.0,)),
    (("methane", "propane"), (0.3, 0.7), 250.0, (0.0,)),
    (("carbon_dioxide", "n_butane"), (0.5, 0.5), 320.0, (0.131,)),
    (("methane", "ethane", "propane"), (0.2, 0.3, 0.5), 250.0, (0.0, 0.0, 0.0)),
)


def _names(state: State) -> str:
    return "+".join(state[0])


def _setup(state: State) -> tuple[FluidMixture, float, BinaryInteractionMapping]:
    ids, fractions, temperature, kij = state
    components = [get_component(name) for name in ids]
    mixture = FluidMixture(
        tuple(
            MixtureComponent(component, x)
            for component, x in zip(components, fractions, strict=True)
        )
    )
    interactions = {}
    for (one, other), value in zip(combinations(components, 2), kij, strict=True):
        interactions[one.name, other.name] = value
        interactions[other.name, one.name] = value
    return mixture, temperature, interactions


def _bubble(state: State, **options: object) -> SaturationPressureResult:
    mixture, temperature, interactions = _setup(state)
    return calculate_saturation_pressure(
        mixture,
        temperature,
        SaturationKind.BUBBLE_POINT,
        binary_interactions=interactions,
        **options,  # type: ignore[arg-type]
    )


def _curves(state: State) -> tuple[BubbleCurve, ...]:
    mixture, temperature, interactions = _setup(state)
    return follow_bubble_curves(
        calculate_peng_robinson_mixture_parameters(
            mixture, temperature, 1.0e5, interactions
        )
    )


def _codes(result: SaturationPressureResult) -> set[str]:
    return {item.code for item in result.diagnostics}


def _tangent_plane_distance(
    state: State, result: SaturationPressureResult, factor: float
) -> float:
    """Distance of the new phase from the liquid's tangent plane, over RT.

    Negative: the liquid gains by forming this phase. Evaluated from the cubic's
    roots and the fugacities, without the saturation solver.
    """

    mixture, temperature, interactions = _setup(state)
    assert result.pressure_pa is not None
    assert result.parent_phase is not None and result.incipient_phase is not None
    pressure = factor * result.pressure_pa
    total = fsum(result.incipient_composition)
    vapour = [value / total for value in result.incipient_composition]
    vapour[-1] = 1.0 - fsum(vapour[:-1])
    logs = []
    for fractions, phase in (
        (list(state[1]), result.parent_phase),
        (vapour, result.incipient_phase),
    ):
        fluid = FluidMixture(
            tuple(
                MixtureComponent(item.component, x)
                for item, x in zip(mixture.components, fractions, strict=True)
            )
        )
        root = min(
            calculate_mixture_compressibility_roots(
                fluid, temperature, pressure, interactions
            ),
            key=lambda z: abs(z - phase.selected_compressibility_factor),
        )
        coefficients = calculate_mixture_fugacity_coefficients(
            calculate_peng_robinson_mixture_parameters(
                fluid, temperature, pressure, interactions
            ),
            root,
            interactions,
        )
        logs.append(
            [
                log(x) + item.log_fugacity_coefficient
                for x, item in zip(fractions, coefficients, strict=True)
            ]
        )
    return fsum(
        y * (new - old) for y, new, old in zip(vapour, logs[1], logs[0], strict=True)
    )


@pytest.mark.parametrize("state", (*NEAR_CRITICAL, ALMOST_CRITICAL), ids=_names)
def test_a_state_the_search_leaves_open_gets_a_true_bubble_point(state: State) -> None:
    search = _bubble(state, follow_bubble_curve=False)
    assert search.status is not SaturationStatus.CONVERGED
    assert search.pressure_pa is None

    result = _bubble(state)
    assert result.status is SaturationStatus.CONVERGED
    assert BUBBLE_CURVE_DIAGNOSTIC_CODE in _codes(result)
    assert result.maximum_fugacity_equilibrium_residual is not None
    assert result.maximum_fugacity_equilibrium_residual <= 1e-8
    assert fsum(result.incipient_composition) == pytest.approx(1.0, abs=1e-10)
    # Not the trivial solution: the new phase differs from the liquid.
    assert max(abs(log(k)) for k in result.k_values) > 5e-4
    # The liquid splits just below this pressure and does not just above it.
    assert _tangent_plane_distance(state, result, 1.0 - 1e-4) < 0.0
    assert _tangent_plane_distance(state, result, 1.0 + 1e-4) > 0.0
    # The failed search stays on record.
    assert result.evaluation_history[:-1] == search.evaluation_history


@pytest.mark.parametrize("state", ORDINARY, ids=_names)
def test_the_curve_gives_the_answer_of_the_search(state: State) -> None:
    result = _bubble(state)
    assert result.status is SaturationStatus.CONVERGED
    assert BUBBLE_CURVE_DIAGNOSTIC_CODE not in _codes(result)
    found = [point for curve in _curves(state) for point in curve.feed_states]
    assert found
    for point in found:
        assert point.pressure_pa == pytest.approx(result.pressure_pa, rel=1e-8)
        assert np.exp(point.log_k_values) == pytest.approx(result.k_values, rel=1e-7)


@pytest.mark.parametrize(
    ("state", "found"),
    [(NEAR_CRITICAL[1], True), (ALMOST_CRITICAL, True), (JUST_BEYOND, False)],
)
def test_the_result_does_not_depend_on_rounding(state: State, found: bool) -> None:
    """Computers round differently; so do nine temperatures 1e-13 K apart."""

    ids, fractions, temperature, kij = state
    pressures = []
    for last_digits in range(-4, 5):
        shifted = temperature + last_digits * float(np.spacing(temperature))
        curves = [
            curve
            for curve in _curves((ids, fractions, shifted, kij))
            if curve.end is not BubbleCurveEnd.SUPERCRITICAL_START
        ]
        assert all(curve.end is BubbleCurveEnd.CRITICAL_POINT for curve in curves)
        pressures += [at.pressure_pa for curve in curves for at in curve.feed_states]
    assert len(pressures) == (9 if found else 0)
    if found:
        assert max(pressures) == pytest.approx(min(pressures), rel=1e-8)


def test_two_starts_meet_in_the_same_bubble_point() -> None:
    first, second = _curves(ORDINARY[0])
    assert first.end is second.end is BubbleCurveEnd.COMPLETE
    (one,), (other,) = first.feed_states, second.feed_states
    assert one.pressure_pa == pytest.approx(other.pressure_pa, rel=1e-9)


def test_a_curve_ends_at_the_critical_point_the_engine_certifies() -> None:
    mixture, temperature, interactions = _setup(BEYOND)
    curve = next(
        item for item in _curves(BEYOND) if item.end is BubbleCurveEnd.CRITICAL_POINT
    )
    assert curve.last_state is not None
    assert not curve.feed_states
    assert 0.0 < curve.last_state.path_fraction < 1.0
    names = [item.component.name for item in mixture.components]
    fractions = [
        (name == curve.starting_component)
        + curve.last_state.path_fraction * (x - (name == curve.starting_component))
        for name, x in zip(names, BEYOND[1], strict=True)
    ]
    critical = solve_mixture_critical_point(
        FluidMixture(
            tuple(
                MixtureComponent(item.component, x)
                for item, x in zip(mixture.components, fractions, strict=True)
            )
        ),
        temperature,
        curve.last_state.pressure_pa,
        binary_interactions=interactions,
    )
    assert critical.status is CriticalPointStatus.CONVERGED
    assert critical.temperature_k == pytest.approx(temperature, abs=0.01)
    assert critical.pressure_pa == pytest.approx(curve.last_state.pressure_pa, rel=1e-4)


def test_a_state_beyond_the_critical_point_says_so_and_gives_no_pressure() -> None:
    search = _bubble(BEYOND, follow_bubble_curve=False)
    result = _bubble(BEYOND)
    assert BEYOND_CRITICAL_DIAGNOSTIC_CODE not in _codes(search)
    assert BEYOND_CRITICAL_DIAGNOSTIC_CODE in _codes(result)
    assert result.pressure_pa is None
    # The search's own outcome, reason and diagnostics are all kept.
    assert result.status is search.status is SaturationStatus.NOT_FOUND
    assert result.failure_reason == search.failure_reason
    assert result.diagnostics[:-1] == search.diagnostics


def test_a_search_that_saw_several_answers_is_not_settled_by_the_curve() -> None:
    result = _bubble(
        (("hydrogen_sulfide", "ethane"), (0.7345, 0.2655), 182.33, (0.087325,))
    )
    assert result.status is SaturationStatus.INCONCLUSIVE
    assert result.pressure_pa is None
    assert "MULTIPLE_SATURATION_ROOTS" in _codes(result)
    assert not _codes(result) & {
        BUBBLE_CURVE_DIAGNOSTIC_CODE,
        BEYOND_CRITICAL_DIAGNOSTIC_CODE,
    }


def test_the_curve_is_followed_only_after_a_failed_full_bubble_search(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(*_: object) -> None:
        raise AssertionError("the curve must not be followed here")

    monkeypatch.setattr(module, "follow_bubble_curves", refuse)
    assert _bubble(ORDINARY[0]).status is SaturationStatus.CONVERGED
    short = _bubble(NEAR_CRITICAL[0], maximum_inner_iterations=1)
    assert short.status is SaturationStatus.NOT_FOUND
    mixture, temperature, interactions = _setup(BEYOND)
    dew = calculate_saturation_pressure(
        mixture,
        temperature + 60.0,
        SaturationKind.DEW_POINT,
        binary_interactions=interactions,
    )
    assert dew.status is not SaturationStatus.CONVERGED


@pytest.mark.parametrize("fault", ["curve", "newton", "liquid", "range"])
def test_a_doubtful_curve_leaves_the_failed_search_as_it_was(
    fault: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = NEAR_CRITICAL[0]
    options: dict[str, object] = {}
    if fault == "curve":

        def fail(*_: object) -> None:
            raise np.linalg.LinAlgError("no factorisation")

        monkeypatch.setattr(module, "follow_bubble_curves", fail)
    elif fault == "newton":
        monkeypatch.setattr(module, "BUBBLE_CURVE_PRESSURE_FACTOR", 1.0)
    elif fault == "liquid":

        class Unstable:
            status = PhaseStabilityStatus.UNSTABLE

        monkeypatch.setattr(
            module, "analyze_mixture_phase_stability", lambda *_: Unstable()
        )
    else:
        # The bubble point is near 6.29 MPa, above the range asked for.
        options["maximum_pressure_pa"] = 5.0e6
    result = _bubble(state, **options)
    assert result == _bubble(state, follow_bubble_curve=False, **options)
    assert result.status is not SaturationStatus.CONVERGED


def test_an_absent_component_changes_nothing() -> None:
    ids, fractions, temperature, kij = NEAR_CRITICAL[0]
    expected = _bubble(NEAR_CRITICAL[0])
    result = _bubble(
        ((*ids, "ethane"), (*fractions, 0.0), temperature, (*kij, 0.0, 0.0))
    )
    assert result.status is SaturationStatus.CONVERGED
    assert result.pressure_pa == pytest.approx(expected.pressure_pa, rel=1e-10)
    assert result.incipient_composition[2] == 0.0
