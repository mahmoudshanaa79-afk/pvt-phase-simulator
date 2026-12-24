"""Peng–Robinson flash and bubble point for a described reservoir oil.

The equation of state is the one in ``pvt_phase_simulator.eos``; the tests
compare fugacities and flashes of the two. This solver exists for two reasons:

* A real oil has 13 or more components, and the engine then needs many seconds
  for one flash. This one works on arrays.
* The engine tells liquid from vapour by the compressibility factor. For an oil
  with heavy molecules the liquid's Z can be the larger one, and the engine's
  bubble search then rejects the right answer. Here the liquid is the phase with
  the larger mass density.

Nothing is guessed: a calculation that does not converge raises
``OilCalculationError`` with the reason.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from math import exp, log, sqrt
from typing import Final

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import brentq  # type: ignore[import-untyped]

from pvt_phase_simulator.physical_constants import UNIVERSAL_GAS_CONSTANT
from pvt_phase_simulator_oil.characterization import (
    OilComponent,
    interaction_coefficient,
)

Vector = NDArray[np.float64]

_SQRT2: Final = sqrt(2.0)
_ITERATION_LIMIT: Final = 5_000
_TOLERANCE: Final = 1.0e-11
#: Trial phases closer to the feed than this (in ln K) are the feed itself.
_TRIVIAL: Final = 1.0e-4
_UNSTABLE: Final = 1.0e-10
LOWEST_PRESSURE_PA: Final = 1.0e5
HIGHEST_PRESSURE_PA: Final = 1.5e8
_SCAN_POINTS: Final = 80


class OilCalculationError(RuntimeError):
    """The calculation has no trustworthy answer; the message says why."""


@dataclass(frozen=True, slots=True, eq=False)
class PhaseState:
    """One phase: composition, compressibility factor, corrected volume, density."""

    composition: Vector
    compressibility_factor: float
    molar_volume_m3: float
    density_kg_m3: float
    molar_mass_g_mol: float


@dataclass(frozen=True, slots=True, eq=False)
class FlashState:
    """A flash: ``gas`` is None when the oil stays one liquid."""

    gas_fraction: float
    liquid: PhaseState
    gas: PhaseState | None


@dataclass(frozen=True, slots=True, eq=False)
class BubblePoint:
    pressure_pa: float
    liquid: PhaseState
    gas: PhaseState


@dataclass(frozen=True, slots=True, eq=False)
class _Trial:
    excess: float
    composition: Vector
    log_k: Vector


class OilModel:
    """A described oil, ready to calculate."""

    def __init__(
        self, components: Sequence[OilComponent], methane_heavy_kij: float = 0.0
    ) -> None:
        self.components = tuple(components)
        self.methane_heavy_kij = methane_heavy_kij

        def column(values: Sequence[float]) -> Vector:
            return np.asarray(values, dtype=np.float64)

        amounts = column([item.mole_fraction for item in components])
        self.composition: Vector = amounts / amounts.sum()
        self._tc = column([item.critical_temperature_k for item in components])
        self._pc = column([item.critical_pressure_pa for item in components])
        self._omega = column([item.acentric_factor for item in components])
        self._mass = column([item.molar_mass_g_mol for item in components])
        self._shift = column([item.volume_shift_m3_mol for item in components])
        self._b = 0.07780 * UNIVERSAL_GAS_CONSTANT * self._tc / self._pc
        self._one_minus_kij = 1.0 - np.array(
            [
                [interaction_coefficient(a, b, methane_heavy_kij) for b in components]
                for a in components
            ]
        )
        self._attraction_temperature = 0.0
        self._attraction = self._one_minus_kij

    # Equation of state -------------------------------------------------------

    def _attraction_at(self, temperature_k: float) -> Vector:
        if temperature_k != self._attraction_temperature:
            kappa = 0.37464 + 1.54226 * self._omega - 0.26992 * self._omega**2
            alpha = (1.0 + kappa * (1.0 - np.sqrt(temperature_k / self._tc))) ** 2
            root = (
                np.sqrt(0.45724 * alpha / self._pc) * UNIVERSAL_GAS_CONSTANT * self._tc
            )
            self._attraction = np.outer(root, root) * self._one_minus_kij
            self._attraction_temperature = temperature_k
        return self._attraction

    def log_fugacity_coefficients(
        self,
        composition: Vector,
        temperature_k: float,
        pressure_pa: float,
        *,
        liquid: bool = False,
    ) -> tuple[Vector, float]:
        """ln φ and Z at the most stable root, or at the liquid-like root."""

        rt = UNIVERSAL_GAS_CONSTANT * temperature_k
        partial = self._attraction_at(temperature_k) @ composition
        a = float(composition @ partial)
        b = float(composition @ self._b)
        big_a, big_b = a * pressure_pa / rt**2, b * pressure_pa / rt
        roots = _cubic_roots(big_a, big_b)
        ratio = self._b / b
        attraction = big_a / (2.0 * _SQRT2 * big_b) * (2.0 * partial / a - ratio)

        def evaluate(z: float) -> Vector:
            logarithm = log((z + (1.0 + _SQRT2) * big_b) / (z + (1.0 - _SQRT2) * big_b))
            result: Vector = ratio * (z - 1.0) - log(z - big_b) - attraction * logarithm
            return result

        lowest = evaluate(roots[0])
        if liquid or len(roots) == 1:
            return lowest, roots[0]
        highest = evaluate(roots[-1])
        if composition @ lowest <= composition @ highest:
            return lowest, roots[0]
        return highest, roots[-1]

    def phase(
        self,
        composition: Vector,
        temperature_k: float,
        pressure_pa: float,
        *,
        liquid: bool = False,
    ) -> PhaseState:
        """One phase with its volume-corrected molar volume and density."""

        _, z = self.log_fugacity_coefficients(
            composition, temperature_k, pressure_pa, liquid=liquid
        )
        volume = z * UNIVERSAL_GAS_CONSTANT * temperature_k / pressure_pa
        volume -= float(composition @ self._shift)
        if not volume > 0.0:
            raise OilCalculationError("The corrected molar volume is not positive.")
        mass = float(composition @ self._mass)
        return PhaseState(composition, z, volume, mass * 1.0e-3 / volume, mass)

    # Stability and flash -----------------------------------------------------

    def _wilson_log_k(self, temperature_k: float, pressure_pa: float) -> Vector:
        result: Vector = np.log(self._pc / pressure_pa) + 5.373 * (
            1.0 + self._omega
        ) * (1.0 - self._tc / temperature_k)
        return result

    def _trial(
        self,
        feed: Vector,
        temperature_k: float,
        pressure_pa: float,
        start_log_k: Vector,
    ) -> _Trial | None:
        """Follow one trial phase; None if it falls back onto the feed."""

        log_feed = np.log(feed)
        target = (
            log_feed
            + self.log_fugacity_coefficients(feed, temperature_k, pressure_pa)[0]
        )

        def step(log_y: Vector) -> Vector:
            amounts = np.exp(log_y)
            result: Vector = (
                target
                - self.log_fugacity_coefficients(
                    amounts / amounts.sum(), temperature_k, pressure_pa
                )[0]
            )
            return result

        log_y = _iterate(step, log_feed + start_log_k)
        if log_y is None:
            raise OilCalculationError(
                f"The stability check at {pressure_pa / 1e5:.1f} bar did not converge, "
                "so it is not known whether the oil splits there."
            )
        if np.max(np.abs(log_y - log_feed)) < _TRIVIAL:
            return None
        amounts = np.exp(log_y)
        total = float(amounts.sum())
        return _Trial(log(total), amounts / total, log_y - log_feed - log(total))

    def _unstable_trial(
        self, feed: Vector, temperature_k: float, pressure_pa: float
    ) -> _Trial | None:
        """The trial phase that shows the feed splits, or None if it is stable."""

        wilson = self._wilson_log_k(temperature_k, pressure_pa)
        found = [
            trial
            for start in (wilson, -wilson)
            if (trial := self._trial(feed, temperature_k, pressure_pa, start))
            and trial.excess > _UNSTABLE
        ]
        return max(found, key=lambda trial: trial.excess, default=None)

    def flash(
        self, feed: Vector, temperature_k: float, pressure_pa: float
    ) -> FlashState:
        """Split ``feed`` at one temperature and pressure."""

        trial = self._unstable_trial(feed, temperature_k, pressure_pa)
        if trial is None:
            state = self.phase(feed, temperature_k, pressure_pa)
            return FlashState(0.0, state, None)
        other = self.phase(trial.composition, temperature_k, pressure_pa)
        parent = self.phase(feed, temperature_k, pressure_pa)
        lighter = other.density_kg_m3 < parent.density_kg_m3
        start = trial.log_k if lighter else -trial.log_k

        def split(log_k: Vector) -> tuple[float, Vector, Vector]:
            k = np.exp(log_k)
            fraction = _gas_fraction(feed, k)
            x = feed / (1.0 + fraction * (k - 1.0))
            y = k * x
            return fraction, x / x.sum(), y / y.sum()

        def step(log_k: Vector) -> Vector:
            _, x, y = split(log_k)
            result: Vector = (
                self.log_fugacity_coefficients(x, temperature_k, pressure_pa)[0]
                - self.log_fugacity_coefficients(y, temperature_k, pressure_pa)[0]
            )
            return result

        log_k = _iterate(step, start)
        if log_k is None:
            raise OilCalculationError(
                f"The flash at {pressure_pa / 1e5:.1f} bar did not converge."
            )
        fraction, x, y = split(log_k)
        if not 0.0 < fraction < 1.0:
            raise OilCalculationError(
                f"The flash at {pressure_pa / 1e5:.1f} bar left no real second phase."
            )
        liquid = self.phase(x, temperature_k, pressure_pa)
        gas = self.phase(y, temperature_k, pressure_pa)
        if liquid.density_kg_m3 < gas.density_kg_m3:
            liquid, gas, fraction = gas, liquid, 1.0 - fraction
        return FlashState(fraction, liquid, gas)

    # Bubble point ------------------------------------------------------------

    def bubble_point(self, temperature_k: float) -> BubblePoint:
        """The pressure at which the first gas bubble leaves the oil.

        A scan from high pressure finds where the oil first becomes unstable, and
        bisection narrows that pressure to one part in 10¹⁰.
        """

        feed = self.composition
        pressures = np.geomspace(HIGHEST_PRESSURE_PA, LOWEST_PRESSURE_PA, _SCAN_POINTS)
        above = None
        trial = None
        for value in pressures:
            pressure = float(value)
            trial = self._unstable_trial(feed, temperature_k, pressure)
            if trial is not None:
                break
            above = pressure
        if trial is None:
            raise OilCalculationError(
                "The oil stays one phase down to "
                f"{LOWEST_PRESSURE_PA / 1e5:.0f} bar at this temperature."
            )
        if above is None:
            raise OilCalculationError(
                "The oil already splits at "
                f"{HIGHEST_PRESSURE_PA / 1e5:.0f} bar, the highest pressure tried."
            )
        below = pressure
        while above / below - 1.0 > 1.0e-10:
            middle = sqrt(above * below)
            candidate = self._unstable_trial(feed, temperature_k, middle)
            if candidate is None:
                above = middle
            else:
                below, trial = middle, candidate
        pressure = below
        liquid = self.phase(feed, temperature_k, pressure)
        gas = self.phase(trial.composition, temperature_k, pressure)
        if gas.density_kg_m3 >= liquid.density_kg_m3:
            raise OilCalculationError(
                "At this temperature the fluid has a dew point, not a bubble point. "
                "It behaves as a gas condensate, and these black-oil tests do not "
                "apply to it."
            )
        return BubblePoint(pressure, liquid, gas)


def _cubic_roots(big_a: float, big_b: float) -> list[float]:
    """Roots above B of the Peng–Robinson cubic, smallest first."""

    c2 = big_b - 1.0
    c1 = big_a - 3.0 * big_b**2 - 2.0 * big_b
    c0 = big_b**3 + big_b**2 - big_a * big_b
    q = (c2 * c2 - 3.0 * c1) / 9.0
    r = (2.0 * c2**3 - 9.0 * c2 * c1 + 27.0 * c0) / 54.0
    if r * r < q**3:
        angle = float(np.arccos(r / q**1.5))
        size = -2.0 * sqrt(q)
        roots = [
            size * float(np.cos((angle + turn) / 3.0)) - c2 / 3.0
            for turn in (0.0, 2.0 * np.pi, -2.0 * np.pi)
        ]
    else:
        u = -float(np.sign(r)) * (abs(r) + sqrt(max(r * r - q**3, 0.0))) ** (1.0 / 3.0)
        roots = [u + (q / u if u else 0.0) - c2 / 3.0]
    polished = []
    for root in roots:
        for _ in range(3):
            slope = (3.0 * root + 2.0 * c2) * root + c1
            if slope == 0.0:
                break
            root -= (((root + c2) * root + c1) * root + c0) / slope
        if root > big_b:
            polished.append(root)
    if not polished:
        raise OilCalculationError("The equation of state has no physical root.")
    return sorted(polished)


def _gas_fraction(feed: Vector, k: Vector) -> float:
    """The Rachford–Rice root, also outside 0–1 while iterating."""

    if not k.min() < 1.0 < k.max():
        raise OilCalculationError("The two phases became the same while iterating.")
    low = 1.0 / (1.0 - float(k.max()))
    high = 1.0 / (1.0 - float(k.min()))
    margin = 1.0e-12 * (high - low)

    def balance(fraction: float) -> float:
        return float(np.sum(feed * (k - 1.0) / (1.0 + fraction * (k - 1.0))))

    return float(brentq(balance, low + margin, high - margin, xtol=1e-16, rtol=1e-15))


def _iterate(step: Callable[[Vector], Vector], start: Vector) -> Vector | None:
    """Successive substitution, sped up along its slowest direction."""

    current = start
    previous: Vector | None = None
    for count in range(_ITERATION_LIMIT):
        following = step(current)
        change = following - current
        if float(np.max(np.abs(change))) < _TOLERANCE:
            return following
        if previous is not None and count % 6 == 5:
            ratio = float(change @ previous) / float(previous @ previous)
            if 0.0 < ratio < 0.98:
                following = current + change / (1.0 - ratio)
        previous = change
        current = following
    return None


def match_methane_heavy_kij(
    components: Sequence[OilComponent],
    temperature_k: float,
    measured_bubble_pressure_pa: float,
    limits: tuple[float, float] = (-0.05, 0.15),
) -> float:
    """The one methane–C7+ kij that reproduces a measured bubble point."""

    def error(kij: float) -> float:
        point = OilModel(components, kij).bubble_point(temperature_k)
        return log(point.pressure_pa / measured_bubble_pressure_pa)

    low, high = error(limits[0]), error(limits[1])
    if low * high > 0.0:
        reach = sorted(
            measured_bubble_pressure_pa * exp(value) for value in (low, high)
        )
        raise OilCalculationError(
            "One kij cannot reproduce this bubble point: it only reaches "
            f"{reach[0] / 1e5:.0f} to {reach[1] / 1e5:.0f} bar. Check the analysis."
        )
    return float(brentq(error, *limits, xtol=1e-9))
