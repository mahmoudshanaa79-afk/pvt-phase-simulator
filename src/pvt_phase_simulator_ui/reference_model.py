"""Bubble and dew pressures from GERG-2008-type equations, through CoolProp.

A second, independent model beside the Peng-Robinson engine. Each pure component
uses its own reference equation of state and each pair the mixture parameters
CoolProp holds for it, which are those of GERG-2008 except for CO2 + N2. The model
has far more fitted parameters than Peng-Robinson. That does not make it closer to
every measurement: see ``docs/investigations/reference_model_study.md``.

CoolProp supplies the equations; the search is done here. CoolProp's own mixture
search often fails at higher pressures, and near a critical point it sometimes
returns a "vapour" that is the liquid again. ``_search`` repeats two steps until
nothing changes: solve the density of each phase, then correct the pressure and
the new phase from the ratio of the fugacity coefficients. It is started

1. from the Peng-Robinson answer, when there is one;
2. otherwise from a cold temperature, where Wilson's estimate is good, and then
   warmed up in small steps to the temperature asked for;
3. for a dew pressure, from Wilson's estimate at the temperature asked for;
4. and CoolProp's own search is used only when all of these find nothing.

An answer is accepted only when

- both phases, recalculated from their densities, have the same pressure and
  fugacities, and
- the mixture itself is stable there: no trial phase started from several
  different compositions would lower its energy (Michelsen's tangent-plane test).
  Equal fugacities alone also hold at false boundaries inside the two-phase
  region; and
- temperature and pressure are inside the normal range of validity of GERG-2008.

A gas can have two dew pressures at one temperature: liquid appears at the lower
one and disappears again at the upper one. Only the lower one is reported; an
upper one, recognised by the gas splitting just below it, is refused.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import StrEnum
from math import exp, isfinite, log
from typing import Any, Final

import CoolProp.CoolProp as CoolProp  # type: ignore[import-untyped]

from pvt_phase_simulator.eos.saturation_pressure import (
    SaturationKind,
    SaturationPressureResult,
    SaturationStatus,
)
from pvt_phase_simulator.fluid_models import Component, FluidMixture

MODEL_NAME: Final = "GERG-2008 (CoolProp)"
GAS_CONSTANT: Final = 8.31446261815324

#: CoolProp's name of every component of this project.
FLUID_NAMES: Final = {
    "Methane": "Methane",
    "Ethane": "Ethane",
    "Propane": "Propane",
    "Isobutane": "IsoButane",
    "n-Butane": "n-Butane",
    "Carbon dioxide": "CarbonDioxide",
    "Nitrogen": "Nitrogen",
    "Hydrogen sulfide": "HydrogenSulfide",
}

#: The three searches, as named in ``ReferenceBoundary.reason``.
FROM_PENG_ROBINSON: Final = "Started from Peng-Robinson"
FROM_COLD: Final = "Warmed up from a cold start"
FROM_WILSON: Final = "Started from Wilson's estimate"
FROM_COOLPROP: Final = "CoolProp search"

#: Largest accepted relative difference (0.01 %) between the two phases, in the
#: fugacity of any component and in pressure. A liquid's pressure recalculated
#: from its density carries rounding of up to about 1e-5 at very low pressures.
EQUILIBRIUM_TOLERANCE: Final = 1.0e-4
#: Two phases with compositions closer than this are the same phase. CoolProp's
#: own search needs the wider limit: its false answers differ by a few 0.001.
SAME_PHASE_DIFFERENCE: Final = 1.0e-3
COOLPROP_SAME_PHASE_DIFFERENCE: Final = 1.0e-2

#: Normal range of validity of GERG-2008 (Kunz and Wagner, 2012).
TEMPERATURE_RANGE_K: Final = (90.0, 450.0)
MAXIMUM_PRESSURE_PA: Final = 35.0e6
#: A gas that splits this far below its dew pressure is at its upper dew pressure.
BELOW_DEW: Final = 0.98

SEARCH_ITERATIONS: Final = 3000
WARM_UP_ITERATIONS: Final = 1000
WARM_UP_SEARCHES: Final = 200
WARM_UP_FIRST_STEP_K: Final = 1.0
#: ln(pressure) may differ this much from the value expected one step ahead. More
#: means that the search has jumped to another boundary.
WARM_UP_JUMP: Final = 0.4
WARM_UP_STEP_K: Final = 4.0
WARM_UP_MINIMUM_STEP_K: Final = 0.05
SEARCH_TOLERANCE: Final = 1.0e-9
STABILITY_ITERATIONS: Final = 300
STABILITY_TOLERANCE: Final = 1.0e-8
DENSITY_ITERATIONS: Final = 60
DENSITY_TOLERANCE: Final = 1.0e-11

type _Composition = tuple[float, ...]


class ReferenceStatus(StrEnum):
    CONVERGED = "converged"
    NOT_FOUND = "not_found"
    NOT_CERTIFIED = "not_certified"


@dataclass(frozen=True, slots=True)
class ReferenceBoundary:
    """One bubble or dew pressure, or the reason there is none."""

    kind: SaturationKind
    temperature_k: float
    status: ReferenceStatus
    reason: str
    pressure_pa: float | None = None
    incipient_composition: _Composition | None = None
    equilibrium_residual: float | None = None


@dataclass(frozen=True, slots=True)
class _Phases:
    pressure_pa: float
    liquid: _Composition
    vapour: _Composition
    liquid_density: float
    vapour_density: float

    @property
    def difference(self) -> float:
        return max(abs(x - y) for x, y in zip(self.liquid, self.vapour, strict=True))


class _SearchError(Exception):
    """No answer, with the reason."""


def _state(names: tuple[str, ...], phase: int | None = None) -> Any:
    state = CoolProp.AbstractState("HEOS", "&".join(names))
    if phase is not None:
        state.specify_phase(phase)
    return state


def _set_composition(state: Any, composition: _Composition) -> None:
    if len(composition) > 1:
        state.set_mole_fractions(list(composition))


def _solve_density(
    state: Any, temperature_k: float, pressure_pa: float, start: float, liquid: bool
) -> float:
    """The density (mol/m3) at which ``state`` has this pressure, near ``start``."""

    density = start
    for _ in range(DENSITY_ITERATIONS):
        state.update(CoolProp.DmolarT_INPUTS, density, temperature_k)
        slope = state.first_partial_deriv(CoolProp.iP, CoolProp.iDmolar, CoolProp.iT)
        if slope <= 0.0:  # Between the two phases: move back to the right side.
            density *= 1.04 if liquid else 0.96
            continue
        step = (pressure_pa - state.p()) / slope
        step = max(-0.15 * density, min(0.15 * density, step))
        density += step
        if abs(step) < DENSITY_TOLERANCE * density:
            state.update(CoolProp.DmolarT_INPUTS, density, temperature_k)
            return float(density)
    raise _SearchError("no density of one phase was found")


def _search(
    names: tuple[str, ...],
    feed: _Composition,
    temperature_k: float,
    kind: SaturationKind,
    start: _Phases,
    iterations: int = SEARCH_ITERATIONS,
) -> _Phases:
    bubble = kind is SaturationKind.BUBBLE_POINT
    liquid_state = _state(names, CoolProp.iphase_liquid)
    vapour_state = _state(names, CoolProp.iphase_gas)
    pressure = start.pressure_pa
    densities = start.liquid_density, start.vapour_density
    new = start.vapour if bubble else start.liquid
    for _ in range(iterations):
        liquid, vapour = (feed, new) if bubble else (new, feed)
        _set_composition(liquid_state, liquid)
        _set_composition(vapour_state, vapour)
        densities = (
            _solve_density(liquid_state, temperature_k, pressure, densities[0], True),
            _solve_density(vapour_state, temperature_k, pressure, densities[1], False),
        )
        # K = y/x = phi(liquid) / phi(vapour); the new phase is feed * K or feed / K.
        ratios = [
            liquid_state.fugacity_coefficient(n) / vapour_state.fugacity_coefficient(n)
            for n in range(len(feed))
        ]
        amounts = [
            fraction * ratio if bubble else fraction / ratio
            for fraction, ratio in zip(feed, ratios, strict=True)
        ]
        total = sum(amounts)
        corrected = tuple(amount / total for amount in amounts)
        change = abs(log(total)) + max(
            abs(a - b) for a, b in zip(corrected, new, strict=True)
        )
        new = corrected
        step = 0.7 * max(-0.1, min(0.1, log(total)))
        pressure *= exp(step if bubble else -step)
        if change < SEARCH_TOLERANCE:
            liquid, vapour = (feed, new) if bubble else (new, feed)
            return _Phases(pressure, liquid, vapour, *densities)
    raise _SearchError("the search did not settle")


def _wilson_volatility(
    components: tuple[Component, ...], temperature_k: float
) -> list[float]:
    """Wilson's K-value of every component, times pressure (Pa)."""

    return [
        c.critical_pressure_pa
        * exp(
            5.373
            * (1.0 + c.acentric_factor)
            * (1.0 - c.critical_temperature_k / temperature_k)
        )
        for c in components
    ]


def _cold_liquid_density(
    components: tuple[Component, ...], composition: _Composition
) -> float:
    """A cold liquid fills about 1.2 times its Peng-Robinson co-volume (0.0778)."""

    return 1.0 / sum(
        x * 0.095 * GAS_CONSTANT * c.critical_temperature_k / c.critical_pressure_pa
        for x, c in zip(composition, components, strict=True)
    )


def _wilson_start(
    components: tuple[Component, ...],
    feed: _Composition,
    temperature_k: float,
    kind: SaturationKind,
) -> _Phases:
    """Wilson's estimate of the two phases; good at low pressures."""

    volatility = _wilson_volatility(components, temperature_k)
    if kind is SaturationKind.BUBBLE_POINT:
        pressure = sum(x * v for x, v in zip(feed, volatility, strict=True))
        liquid = feed
        vapour = tuple(x * v / pressure for x, v in zip(feed, volatility, strict=True))
    else:
        pressure = 1.0 / sum(y / v for y, v in zip(feed, volatility, strict=True))
        liquid = tuple(y * pressure / v for y, v in zip(feed, volatility, strict=True))
        vapour = feed
    return _Phases(
        pressure,
        liquid,
        vapour,
        _cold_liquid_density(components, liquid),
        pressure / (GAS_CONSTANT * temperature_k),
    )


def _cold_temperature(components: tuple[Component, ...], feed: _Composition) -> float:
    """A temperature well below critical."""

    pseudo_critical = sum(
        x * c.critical_temperature_k for x, c in zip(feed, components, strict=True)
    )
    heaviest = max(c.critical_temperature_k for c in components)
    return max(0.55 * pseudo_critical, 0.45 * heaviest)


def _extrapolate(
    before: tuple[float, _Phases], last: tuple[float, _Phases], temperature_k: float
) -> _Phases:
    """Pressure and vapour density carried on along the boundary."""

    step = (temperature_k - last[0]) / (last[0] - before[0])
    old, new = before[1], last[1]
    return replace(
        new,
        pressure_pa=new.pressure_pa * (new.pressure_pa / old.pressure_pa) ** step,
        vapour_density=new.vapour_density
        * (new.vapour_density / old.vapour_density) ** step,
    )


def _warm_up(
    names: tuple[str, ...],
    components: tuple[Component, ...],
    feed: _Composition,
    temperature_k: float,
    kind: SaturationKind,
) -> _Phases:
    """Follow the boundary from a cold temperature up to ``temperature_k``."""

    cold = _cold_temperature(components, feed)
    if cold >= temperature_k:
        raise _SearchError("the temperature is below the cold start")
    estimate = _wilson_start(components, feed, cold, kind)
    current = cold, _search(names, feed, cold, kind, estimate, WARM_UP_ITERATIONS)
    before: tuple[float, _Phases] | None = None
    step = WARM_UP_FIRST_STEP_K
    for _ in range(WARM_UP_SEARCHES):
        if current[0] >= temperature_k:
            return current[1]
        target = min(temperature_k, current[0] + step)
        try:
            guess = (
                current[1] if before is None else _extrapolate(before, current, target)
            )
            found = _search(names, feed, target, kind, guess, WARM_UP_ITERATIONS)
            if found.difference < SAME_PHASE_DIFFERENCE:
                raise _SearchError("the two phases became the same phase")
            if abs(log(found.pressure_pa / guess.pressure_pa)) > WARM_UP_JUMP:
                raise _SearchError("the search jumped to another boundary")
        except (_SearchError, ValueError, ArithmeticError) as error:
            step /= 2.0
            if step < WARM_UP_MINIMUM_STEP_K:
                raise _SearchError(
                    f"the boundary could not be followed past {current[0]:.1f} K"
                ) from error
            continue
        before, current = current, (target, found)
        step = min(WARM_UP_STEP_K, 1.5 * step)
    raise _SearchError("following the boundary took too many steps")


def _coolprop_search(
    names: tuple[str, ...],
    feed: _Composition,
    temperature_k: float,
    kind: SaturationKind,
) -> _Phases:
    state = _state(names)
    _set_composition(state, feed)
    quality = 0.0 if kind is SaturationKind.BUBBLE_POINT else 1.0
    state.update(CoolProp.QT_INPUTS, quality, temperature_k)
    single = len(names) == 1
    return _Phases(
        float(state.p()),
        feed if single else tuple(map(float, state.mole_fractions_liquid())),
        feed if single else tuple(map(float, state.mole_fractions_vapor())),
        float(state.saturated_liquid_keyed_output(CoolProp.iDmolar)),
        float(state.saturated_vapor_keyed_output(CoolProp.iDmolar)),
    )


def _logarithms(
    names: tuple[str, ...],
    composition: _Composition,
    temperature_k: float,
    density: float,
    phase: int,
) -> list[float]:
    """ln(pressure) and ln(fugacity) of one phase, from temperature and density."""

    state = _state(names, phase)
    _set_composition(state, composition)
    state.update(CoolProp.DmolarT_INPUTS, density, temperature_k)
    pressure = float(state.p())
    return [
        log(pressure),
        *(
            log(fraction * state.fugacity_coefficient(index) * pressure)
            for index, fraction in enumerate(composition)
        ),
    ]


def _equilibrium_residual(
    names: tuple[str, ...], temperature_k: float, phases: _Phases
) -> float:
    """Largest relative mismatch in pressure or fugacity between the phases."""

    first = _logarithms(
        names,
        phases.liquid,
        temperature_k,
        phases.liquid_density,
        CoolProp.iphase_liquid,
    )
    second = _logarithms(
        names, phases.vapour, temperature_k, phases.vapour_density, CoolProp.iphase_gas
    )
    return max(
        abs(second[0] - log(phases.pressure_pa)),
        *(abs(a - b) for a, b in zip(first, second, strict=True)),
    )


def _splits(
    names: tuple[str, ...],
    components: tuple[Component, ...],
    feed: _Composition,
    temperature_k: float,
    pressure: float,
    density: float,
    dense_feed: bool,
) -> bool:
    """Whether another phase would lower the energy of this single phase."""

    parent = _state(
        names, CoolProp.iphase_liquid if dense_feed else CoolProp.iphase_gas
    )
    _set_composition(parent, feed)
    parent.update(CoolProp.DmolarT_INPUTS, density, temperature_k)
    feed_terms = [
        fraction * parent.fugacity_coefficient(n) for n, fraction in enumerate(feed)
    ]
    ratios = [v / pressure for v in _wilson_volatility(components, temperature_k)]
    count = len(feed)
    trials: list[tuple[bool, list[float]]] = [
        (False, [x * k for x, k in zip(feed, ratios, strict=True)]),
        (True, [x / k for x, k in zip(feed, ratios, strict=True)]),
    ]
    # One dense trial rich in each component, for a second liquid.
    trials += [
        (True, [0.9 if n == rich else 0.1 / (count - 1) for n in range(count)])
        for rich in range(count)
    ]
    for dense, amounts in trials:
        total = sum(amounts)
        trial = tuple(amount / total for amount in amounts)
        state = _state(names, CoolProp.iphase_liquid if dense else CoolProp.iphase_gas)
        trial_density = (
            _cold_liquid_density(components, trial)
            if dense
            else pressure / (GAS_CONSTANT * temperature_k)
        )
        for _ in range(STABILITY_ITERATIONS):
            _set_composition(state, trial)
            try:
                trial_density = _solve_density(
                    state, temperature_k, pressure, trial_density, dense
                )
                amounts = [
                    term / state.fugacity_coefficient(n)
                    for n, term in enumerate(feed_terms)
                ]
            except (_SearchError, ValueError, ArithmeticError):
                break  # No phase of this kind from this start.
            total = sum(amounts)
            corrected = tuple(amount / total for amount in amounts)
            change = max(abs(a - b) for a, b in zip(corrected, trial, strict=True))
            trial = corrected
            if change < STABILITY_TOLERANCE:
                apart = max(abs(a - b) for a, b in zip(trial, feed, strict=True))
                if (
                    apart > SAME_PHASE_DIFFERENCE
                    and total > 1.0 + EQUILIBRIUM_TOLERANCE
                ):
                    return True
                break
    return False


def _splits_another_way(
    names: tuple[str, ...],
    components: tuple[Component, ...],
    temperature_k: float,
    kind: SaturationKind,
    phases: _Phases,
) -> bool:
    """Whether the mixture at this boundary would rather form another phase."""

    bubble = kind is SaturationKind.BUBBLE_POINT
    return _splits(
        names,
        components,
        phases.liquid if bubble else phases.vapour,
        temperature_k,
        phases.pressure_pa,
        phases.liquid_density if bubble else phases.vapour_density,
        bubble,
    )


def _is_upper_dew(
    names: tuple[str, ...],
    components: tuple[Component, ...],
    temperature_k: float,
    phases: _Phases,
) -> bool:
    """Whether the gas also splits just below this dew pressure."""

    pressure = BELOW_DEW * phases.pressure_pa
    gas = _state(names, CoolProp.iphase_gas)
    _set_composition(gas, phases.vapour)
    density = _solve_density(
        gas, temperature_k, pressure, phases.vapour_density, liquid=False
    )
    return _splits(
        names, components, phases.vapour, temperature_k, pressure, density, False
    )


def _start(
    result: SaturationPressureResult | None, kind: SaturationKind
) -> _Phases | None:
    """The two phases of a converged Peng-Robinson answer."""

    if (
        result is None
        or result.saturation_kind is not kind
        or result.status is not SaturationStatus.CONVERGED
        or result.pressure_pa is None
        or result.parent_phase is None
        or result.incipient_phase is None
    ):
        return None
    densities = []
    for phase in (result.parent_phase, result.incipient_phase):
        z = phase.root_selection.selected_compressibility_factor
        if z is None:
            return None
        densities.append(result.pressure_pa / (z * GAS_CONSTANT * result.temperature_k))
    kept = [n for n, x in enumerate(result.parent_composition) if x > 0.0]
    compositions = [
        tuple(composition[n] for n in kept)
        for composition in (result.parent_composition, result.incipient_composition)
    ]
    if kind is SaturationKind.DEW_POINT:
        densities.reverse()
        compositions.reverse()
    return _Phases(
        result.pressure_pa, compositions[0], compositions[1], densities[0], densities[1]
    )


def calculate_reference_boundary(
    mixture: FluidMixture,
    temperature_k: float,
    kind: SaturationKind,
    peng_robinson: SaturationPressureResult | None = None,
) -> ReferenceBoundary:
    """The bubble or dew pressure of ``mixture`` at ``temperature_k``.

    ``peng_robinson`` is the engine's answer for the same mixture, temperature and
    kind. It only starts the search; without it fewer states are solved.
    """

    present = [item for item in mixture.components if item.mole_fraction > 0.0]
    names = tuple(FLUID_NAMES[item.component.name] for item in present)
    feed = tuple(item.mole_fraction for item in present)
    start = _start(peng_robinson, kind)
    status, reasons = ReferenceStatus.NOT_FOUND, []
    if not TEMPERATURE_RANGE_K[0] <= temperature_k <= TEMPERATURE_RANGE_K[1]:
        return ReferenceBoundary(
            kind,
            temperature_k,
            status,
            "GERG-2008 is made for {:g} to {:g} K.".format(*TEMPERATURE_RANGE_K),
        )
    searches: list[tuple[str, float, Callable[[], _Phases]]] = []
    components = tuple(item.component for item in present)
    if len(names) > 1:
        if start is not None:
            searches.append(
                (
                    FROM_PENG_ROBINSON,
                    SAME_PHASE_DIFFERENCE,
                    lambda: _search(names, feed, temperature_k, kind, start),
                )
            )
        searches.append(
            (
                FROM_COLD,
                SAME_PHASE_DIFFERENCE,
                lambda: _warm_up(names, components, feed, temperature_k, kind),
            )
        )
        if kind is SaturationKind.DEW_POINT:
            searches.append(
                (
                    FROM_WILSON,
                    SAME_PHASE_DIFFERENCE,
                    lambda: _search(
                        names,
                        feed,
                        temperature_k,
                        kind,
                        _wilson_start(components, feed, temperature_k, kind),
                    ),
                )
            )
    searches.append(
        (
            FROM_COOLPROP,
            COOLPROP_SAME_PHASE_DIFFERENCE,
            lambda: _coolprop_search(names, feed, temperature_k, kind),
        )
    )
    for label, limit, search in searches:
        try:
            phases = search()
            numbers = (
                phases.pressure_pa,
                phases.liquid_density,
                phases.vapour_density,
                *phases.liquid,
                *phases.vapour,
            )
            if not all(isfinite(value) and value > 0.0 for value in numbers):
                raise _SearchError("no usable numbers")
            status = ReferenceStatus.NOT_CERTIFIED
            if len(names) > 1 and phases.difference < limit:
                raise _SearchError("the two phases found are the same phase")
            residual = _equilibrium_residual(names, temperature_k, phases)
            if not residual <= EQUILIBRIUM_TOLERANCE:
                raise _SearchError(
                    "the two phases found are not in equilibrium "
                    f"(largest mismatch {100.0 * residual:.3g} %)"
                )
            if len(names) > 1 and _splits_another_way(
                names, components, temperature_k, kind, phases
            ):
                raise _SearchError(
                    "the mixture would form another phase before this pressure"
                )
            if phases.pressure_pa > MAXIMUM_PRESSURE_PA:
                raise _SearchError(
                    f"the pressure found ({phases.pressure_pa / 1e6:.0f} MPa) is above "
                    f"the {MAXIMUM_PRESSURE_PA / 1e6:g} MPa GERG-2008 is made for"
                )
            if (
                len(names) > 1
                and kind is SaturationKind.DEW_POINT
                and _is_upper_dew(names, components, temperature_k, phases)
            ):
                raise _SearchError(
                    "this is an upper dew pressure: the gas also splits below it"
                )
        except (
            _SearchError,
            ValueError,
            RuntimeError,
            TypeError,
            ArithmeticError,
        ) as error:
            # CoolProp follows this with the internal numbers of its last attempt.
            reasons.append(f"{label}: {str(error).split(' for T=')[0]}")
            continue
        return ReferenceBoundary(
            kind,
            temperature_k,
            ReferenceStatus.CONVERGED,
            f"{label}: both phases are in equilibrium and the mixture is stable.",
            phases.pressure_pa,
            phases.vapour if kind is SaturationKind.BUBBLE_POINT else phases.liquid,
            residual,
        )
    return ReferenceBoundary(kind, temperature_k, status, "; ".join(reasons))
