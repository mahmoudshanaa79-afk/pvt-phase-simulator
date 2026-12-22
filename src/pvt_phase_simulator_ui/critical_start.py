"""Automatic starting points for the engine's mixture critical-point solver.

The engine's critical solver converges only from a start close to the answer. The
two branches of the phase envelope meet at the critical point, so the end of a
branch traced up to the engine's near-critical guard is a good start. This module
only *chooses starts for and calls* existing engine functions; it implements no
numerical method and does not alter any engine result.

Rules kept on purpose:

* The engine alone certifies a critical point. A traced branch end is only a start.
* Every attempt is recorded with the engine's own reasons, failed ones included.
* The search is bounded: at most six envelope starts, then the submitted state.
* The submitted state is the last start, so when every envelope start fails the
  result is exactly the one the solver gives from the submitted state.

The branch order, start temperatures and tracer settings are those measured in
``docs/investigations/coolprop_verification.md``; a test keeps them equal.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from pvt_phase_simulator.eos.critical_point import (
    CriticalPointStatus,
    MixtureCriticalPointResult,
    solve_mixture_critical_point,
)
from pvt_phase_simulator.eos.mixing_rules import BinaryInteractionInput
from pvt_phase_simulator.eos.phase_envelope import EnvelopeBranchKind
from pvt_phase_simulator.eos.pseudo_arclength import (
    PseudoArclengthSettings,
    trace_pseudo_arclength_branch,
)
from pvt_phase_simulator.fluid_models import FluidMixture

BRANCHES: Final = (EnvelopeBranchKind.DEW, EnvelopeBranchKind.BUBBLE)
#: Trace starts, as fractions of the mole-fraction average of the component
#: critical temperatures (Kay's rule).
START_FRACTIONS: Final = (0.8, 0.7, 0.6)
TRACE_SETTINGS: Final = PseudoArclengthSettings(
    initial_temperature_step_k=2.0, maximum_points=400
)
#: A start is kept this far above a mixture's lowest allowed temperature: the
#: tracer works in ln T, where a start at the limit itself rounds below it.
MINIMUM_TEMPERATURE_MARGIN_K: Final = 0.5
SUBMITTED_STATE: Final = "Submitted state"
SUBMITTED_SOURCE: Final = "streamlit_user_conditions"
ENVELOPE_SOURCE: Final = "streamlit_envelope_start"


@dataclass(frozen=True, slots=True)
class CriticalStartAttempt:
    """One start: how its trace ended and what the critical solver answered.

    ``solver_status`` is ``None`` when no solve was possible from this start.
    """

    start: str
    trace_outcome: str
    start_temperature_k: float | None
    start_pressure_pa: float | None
    solver_status: str | None
    reason: str


@dataclass(frozen=True, slots=True)
class CriticalPointSearch:
    """The engine result that is reported, and every attempt that led to it."""

    result: MixtureCriticalPointResult
    attempts: tuple[CriticalStartAttempt, ...]


def _kay_temperature_k(mixture: FluidMixture) -> float:
    return sum(
        item.mole_fraction * item.component.critical_temperature_k
        for item in mixture.components
    )


def start_temperatures_k(
    mixture: FluidMixture, minimum_temperature_k: float = 0.0
) -> tuple[float, ...]:
    """Trace starts, none below the engine's limit for this mixture.

    The engine refuses CO2 mixtures below 216.6 K, which is above every
    fraction of the average critical temperature for most methane + CO2
    mixtures. Such a start is raised to just above the limit, once.
    """

    kay = _kay_temperature_k(mixture)
    lowest = (
        minimum_temperature_k + MINIMUM_TEMPERATURE_MARGIN_K
        if minimum_temperature_k > 0.0
        else 0.0
    )
    return tuple(
        dict.fromkeys(max(fraction * kay, lowest) for fraction in START_FRACTIONS)
    )


def find_critical_point(
    mixture: FluidMixture,
    temperature_k: float,
    pressure_pa: float,
    binary_interactions: BinaryInteractionInput | None = None,
    minimum_temperature_k: float = 0.0,
) -> CriticalPointSearch:
    """Solve from envelope starts, then from the submitted state.

    ``minimum_temperature_k`` is the lowest temperature the engine accepts for
    this mixture, or 0 when it has none.
    """

    attempts: list[CriticalStartAttempt] = []

    def solve(
        start: str, outcome: str, start_t: float, start_p: float, source: str
    ) -> MixtureCriticalPointResult:
        result = solve_mixture_critical_point(
            mixture,
            start_t,
            start_p,
            binary_interactions=binary_interactions,
            initialization_source=source,
        )
        attempts.append(
            CriticalStartAttempt(
                start,
                outcome,
                start_t,
                start_p,
                result.status.value,
                result.termination_reason,
            )
        )
        return result

    active = sum(item.mole_fraction > 0.0 for item in mixture.components)
    if active >= 2:  # a pure component has no mixture envelope to follow
        starts = start_temperatures_k(mixture, minimum_temperature_k)
        for branch in BRANCHES:
            for trace_start in starts:
                start = f"{branch.value.capitalize()} curve from {trace_start:.1f} K"
                outcome = "start_rejected"
                try:
                    trace = trace_pseudo_arclength_branch(
                        mixture,
                        branch,
                        TRACE_SETTINGS,
                        trace_start,
                        binary_interactions,
                    )
                    outcome = trace.termination_reason.value
                    if not trace.points:
                        attempts.append(
                            CriticalStartAttempt(
                                start,
                                outcome,
                                None,
                                None,
                                None,
                                trace.termination_message,
                            )
                        )
                        continue
                    end = trace.points[-1]
                    result = solve(
                        start,
                        outcome,
                        end.temperature_k,
                        end.pressure_pa,
                        ENVELOPE_SOURCE,
                    )
                except ValueError as error:
                    # The engine rejected this start; record why and try the next.
                    attempts.append(
                        CriticalStartAttempt(
                            start, outcome, None, None, None, str(error)
                        )
                    )
                    continue
                if result.status is CriticalPointStatus.CONVERGED:
                    return CriticalPointSearch(result, tuple(attempts))
    result = solve(
        SUBMITTED_STATE, "not_traced", temperature_k, pressure_pa, SUBMITTED_SOURCE
    )
    return CriticalPointSearch(result, tuple(attempts))
