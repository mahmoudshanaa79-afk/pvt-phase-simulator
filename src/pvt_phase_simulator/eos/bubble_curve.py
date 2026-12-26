"""Follow a mixture's bubble-point curve at fixed temperature.

Close to a mixture critical point the two phases become alike, and a search over
pressure can step over the bubble point or lose it. Here the curve is followed
instead. It starts at the boiling point of one pure component, where the answer
is easy, and the composition is moved in a straight line to the feed:

    x(s) = pure component + s * direction,

where ``s`` is the largest change of a mole fraction. The curve is followed
through the feed to its end, so that a second bubble point of the same feed is
seen. The unknowns are ``s``, ``ln K_i`` and the logarithms of the two molar
volumes. Written in volumes, neither phase needs a choice between the roots of
the cubic, and ``ln K_i`` stays finite for a component that is not there yet. The
equations are equal fugacity of every component, vapour fractions that add up to
one, and equal pressure. The curve is followed by its arc length, so it may turn
back in any single variable. The use of ``ln K`` near the critical point follows
M. L. Michelsen, Fluid Phase Equilibria 4 (1980) 1-10.

Nothing here decides whether a result is accepted. A trace only supplies a
starting state; ``saturation_pressure`` solves it again with the engine's own
equations and applies its own checks.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from math import exp, inf, log, sqrt
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import brentq  # type: ignore[import-untyped]

from pvt_phase_simulator.eos.mixing_rules import PengRobinsonMixtureParameters
from pvt_phase_simulator.physical_constants import UNIVERSAL_GAS_CONSTANT

type Array = NDArray[Any]

_SQRT2: Final = sqrt(2.0)
#: Pressure residuals are divided by this value (Pa).
_PRESSURE_SCALE: Final = 1.0e6
#: Imaginary part of the complex-step derivative; exact to rounding.
_COMPLEX_STEP: Final = 1.0e-30
_CORRECTOR_TOLERANCE: Final = 1.0e-10
#: Close to a critical point rounding alone moves the solution by more than that.
#: A correction below this size that no longer shrinks has reached that limit.
_ROUNDING_CORRECTION: Final = 1.0e-7
_CORRECTOR_ITERATIONS: Final = 12
_INITIAL_STEP: Final = 1.0e-4
_MINIMUM_STEP: Final = 1.0e-9
_MAXIMUM_STEP: Final = 0.5
_STEP_GROWTH: Final = 1.6
_STEP_CUT: Final = 0.4
#: A step is repeated, shorter, when the curve turns by more than this cosine.
_MINIMUM_TANGENT_COSINE: Final = 0.98
#: A step covers at most this part of the difference between the two phases.
_PHASE_DISTANCE_FRACTION: Final = 0.25
#: Below this difference in ``ln v`` the critical point is crossed in one jump.
_JUMP_DISTANCE: Final = 0.1
#: Two phases closer than this are one phase.
_IDENTICAL_PHASES: Final = 1.0e-6
_MAXIMUM_STEPS: Final = 3000


class BubbleCurveEnd(StrEnum):
    """Why the following of one curve stopped."""

    #: The starting component is used up: the whole curve has been followed.
    COMPLETE = "complete"
    CRITICAL_POINT = "critical_point"
    SUPERCRITICAL_START = "supercritical_start"
    STOPPED = "stopped"


@dataclass(frozen=True, slots=True)
class BubbleCurveState:
    """One state on the curve. ``path_fraction`` is 1 at the feed."""

    path_fraction: float
    pressure_pa: float
    log_k_values: tuple[float, ...]
    liquid_molar_volume_m3: float
    vapor_molar_volume_m3: float


@dataclass(frozen=True, slots=True)
class BubbleCurve:
    """A followed curve: where it ended, and every state it has at the feed."""

    starting_component: str
    end: BubbleCurveEnd
    steps: int
    last_state: BubbleCurveState | None
    feed_states: tuple[BubbleCurveState, ...]


class _Model:
    """The Peng-Robinson equation in molar volume, from the engine's parameters."""

    def __init__(self, parameters: PengRobinsonMixtureParameters) -> None:
        rows = parameters.component_parameters
        names = [row.component_name for row in rows]
        count = len(rows)
        kij = np.zeros((count, count))
        for first, second, value in parameters.binary_interactions:
            i, j = names.index(first), names.index(second)
            kij[i, j] = kij[j, i] = value
        root = np.sqrt([row.a_alpha for row in rows])
        self.names = names
        self.reduced_temperature = np.array([row.reduced_temperature for row in rows])
        self.attraction: Array = np.outer(root, root) * (1.0 - kij)
        self.covolume: Array = np.array([row.b for row in rows])
        self.rt = UNIVERSAL_GAS_CONSTANT * parameters.temperature_k

    def phase(self, composition: Array, log_volume: Array) -> tuple[Array, Array]:
        """Pressure, and ``ln(f_i / x_i)``, of phases given row by row."""

        volume = np.exp(log_volume)
        partial = composition @ self.attraction
        a = np.sum(partial * composition, axis=-1)
        b = composition @ self.covolume
        pressure = self.rt / (volume - b) - a / (
            volume * volume + 2.0 * b * volume - b * b
        )
        logarithm = np.log(
            (volume + (1.0 + _SQRT2) * b) / (volume + (1.0 - _SQRT2) * b)
        ) / (2.0 * _SQRT2 * b * self.rt)
        ratio = self.covolume / b[..., None]
        fugacity = (
            np.log(self.rt / (volume - b))[..., None]
            + ratio * (pressure * volume / self.rt - 1.0)[..., None]
            - (a * logarithm)[..., None] * (2.0 * partial / a[..., None] - ratio)
        )
        return pressure, fugacity


def _pure_volumes(model: _Model, index: int) -> tuple[float, float] | None:
    """Liquid and vapour volumes of one boiling pure component."""

    a, b, rt = model.attraction[index, index], model.covolume[index], model.rt
    unit = np.zeros(len(model.covolume))
    unit[index] = 1.0
    # The pressure extremes of the isotherm: dP/dv = 0 as a quartic in v / b.
    ratio = 2.0 * a / (b * rt)
    turning = np.roots([1.0, 4.0 - ratio, 2.0 + ratio, ratio - 4.0, 1.0 - ratio])
    real = np.sort(turning[np.abs(turning.imag) < 1.0e-9].real)
    real = real[real > 1.0]
    if len(real) < 2:
        return None

    def pressure(reduced: float) -> float:
        return float(
            rt / (b * (reduced - 1.0)) - a / (b * b * (reduced**2 + 2 * reduced - 1))
        )

    lowest, highest = pressure(real[0]), pressure(real[-1])
    if not highest > 0.0:
        return None

    def volumes(target: float) -> tuple[float, float]:
        def error(reduced: float) -> float:
            return pressure(reduced) - target

        close = 1.0 + 1.0e-9
        liquid = brentq(error, close, real[0], xtol=1.0e-15, rtol=1.0e-14)
        far = max(2.0 * rt / (b * target), 2.0 * real[-1])
        # In ln v: the vapour may be many orders of magnitude larger.
        vapor = exp(
            brentq(
                lambda value: error(exp(value)) / target,
                log(real[-1]),
                log(far),
                xtol=1.0e-14,
                rtol=1.0e-14,
            )
        )
        return liquid * b, vapor * b

    def imbalance(log_pressure: float) -> float:
        pair = np.log(volumes(exp(log_pressure)))
        _, fugacity = model.phase(np.array([unit, unit]), pair)
        return float(fugacity[0, index] - fugacity[1, index])

    top = log(highest) - 1.0e-9
    bottom = log(lowest) + 1.0e-9 if lowest > 0.0 else top - 5.0
    while lowest <= 0.0 and imbalance(bottom) < 0.0:
        bottom -= 10.0
        if bottom < -600.0:
            return None
    if imbalance(bottom) * imbalance(top) > 0.0:
        return None
    return volumes(exp(brentq(imbalance, bottom, top, xtol=1.0e-13)))


class _Tracer:
    """The equations along one straight path of composition."""

    def __init__(self, model: _Model, feed: Array, start: int) -> None:
        self.model = model
        self.start = np.zeros(len(feed))
        self.start[start] = 1.0
        #: Position of the feed on the path, as the change in mole fraction.
        self.feed = float(np.abs(feed - self.start).max())
        self.direction = (feed - self.start) / self.feed
        #: Position where the starting component is used up.
        self.furthest = -1.0 / float(self.direction[start])
        self.count = len(feed)

    def residuals(self, unknowns: Array) -> Array:
        """One row of residuals per row of unknowns."""

        count = self.count
        liquid = self.start + unknowns[:, :1] * self.direction
        log_k = unknowns[:, 1 : count + 1]
        vapor = liquid * np.exp(log_k)
        liquid_pressure, liquid_fugacity = self.model.phase(
            liquid, unknowns[:, count + 1]
        )
        vapor_pressure, vapor_fugacity = self.model.phase(vapor, unknowns[:, count + 2])
        return np.column_stack(
            (
                log_k + vapor_fugacity - liquid_fugacity,
                np.sum(vapor - liquid, axis=1),
                (liquid_pressure - vapor_pressure) / _PRESSURE_SCALE,
            )
        )

    def linearize(self, unknowns: Array) -> tuple[Array, Array]:
        """Residuals and their Jacobian, from one complex-step evaluation."""

        size = len(unknowns)
        shifted = unknowns + 1j * _COMPLEX_STEP * np.eye(size)
        values = self.residuals(shifted)
        return values[0].real, values.imag.T / _COMPLEX_STEP

    def correct(self, guess: Array, normal: Array, target: float) -> Array | None:
        """Newton's method on the curve and the plane ``normal . u = target``."""

        unknowns = guess
        previous = inf
        for _ in range(_CORRECTOR_ITERATIONS):
            values, jacobian = self.linearize(unknowns)
            matrix = np.vstack((jacobian, normal))
            right = np.append(values, normal @ unknowns - target)
            if not (np.isfinite(matrix).all() and np.isfinite(right).all()):
                return None
            try:
                step = np.linalg.solve(matrix, -right)
            except np.linalg.LinAlgError:
                return None
            size = float(np.abs(step).max())
            unknowns = unknowns + step * min(1.0, 0.5 / size if size else 1.0)
            if size < _CORRECTOR_TOLERANCE or previous <= size < _ROUNDING_CORRECTION:
                return unknowns
            previous = size
        return None

    def tangent(self, unknowns: Array, previous: Array) -> Array:
        """Unit vector along the curve, pointing the way ``previous`` does."""

        _, jacobian = self.linearize(unknowns)
        direction: Array = np.linalg.svd(jacobian)[2][-1]
        return direction if direction @ previous >= 0.0 else -direction

    def distance(self, unknowns: Array) -> float:
        """Largest difference between the two phases, in ``ln K`` or ``ln v``."""

        return float(
            max(np.abs(unknowns[1:-2]).max(), abs(unknowns[-1] - unknowns[-2]))
        )

    def state(self, unknowns: Array) -> BubbleCurveState:
        liquid = self.start + unknowns[0] * self.direction
        pressure, _ = self.model.phase(liquid[None, :], unknowns[-2:-1])
        return BubbleCurveState(
            path_fraction=float(unknowns[0]) / self.feed,
            pressure_pa=float(pressure[0]),
            log_k_values=tuple(float(value) for value in unknowns[1:-2]),
            liquid_molar_volume_m3=exp(float(unknowns[-2])),
            vapor_molar_volume_m3=exp(float(unknowns[-1])),
        )


def _between(
    before: Array, tangent: Array, after: Array, next_tangent: Array
) -> Callable[[float], Array]:
    """The cubic through two states of the curve that follows both tangents."""

    length = float(np.linalg.norm(after - before))

    def curve(t: float) -> Array:
        result: Array = (
            (1.0 + 2.0 * t) * (1.0 - t) ** 2 * before
            + t * (1.0 - t) ** 2 * length * tangent
            + t * t * (3.0 - 2.0 * t) * after
            + t * t * (t - 1.0) * length * next_tangent
        )
        return result

    return curve


def _equal_volumes(curve: Callable[[float], Array]) -> float:
    """Where the two phases have the same volume: the critical point."""

    def difference(t: float) -> float:
        state = curve(t)
        return float(state[-1] - state[-2])

    return float(brentq(difference, 0.0, 1.0))


def _jump(
    tracer: _Tracer, unknowns: Array, tangent: Array
) -> tuple[Array, Array] | None:
    """Cross the critical point.

    At the critical point itself the equations are singular. Beyond it the curve
    goes on with the two phases exchanged, so the state as far behind it as
    ``unknowns`` is in front of it is as easy to solve.
    """

    apart = float(unknowns[-1] - unknowns[-2])
    rate = float(tangent[-1] - tangent[-2])
    if rate >= 0.0:
        return None
    guess = unknowns - 2.0 * apart / rate * tangent
    found = tracer.correct(guess, tangent, float(tangent @ guess))
    if found is None or not -1.5 * apart < found[-1] - found[-2] < -0.5 * apart:
        return None
    following = tracer.tangent(found, tangent)
    if following @ tangent < _MINIMUM_TANGENT_COSINE:
        return None
    return found, following


def _follow(
    tracer: _Tracer, unknowns: Array
) -> tuple[BubbleCurveEnd, int, Array, list[Array]]:
    """Follow one curve; return its end, steps, last state and states at the feed."""

    ahead = np.zeros(len(unknowns))
    ahead[0] = 1.0
    tangent = tracer.tangent(unknowns, ahead)
    step = _INITIAL_STEP
    at_feed: list[Array] = []

    def look_for_feed(curve: Callable[[float], Array], end: float) -> bool:
        """Solve at the feed if ``curve`` passes it; False when that fails."""

        def error(t: float) -> float:
            return float(curve(t)[0]) - tracer.feed

        if error(0.0) * error(end) > 0.0:
            return True
        guess = curve(brentq(error, 0.0, end))
        # Onto the curve first: near the critical point a guess beside the curve
        # is not good enough to be solved at a fixed composition.
        on_curve = tracer.correct(guess, tangent, float(tangent @ guess))
        if on_curve is None:
            return False
        state = tracer.correct(on_curve, ahead, tracer.feed)
        if state is None or not state[-1] - state[-2] > _IDENTICAL_PHASES:
            return False
        at_feed.append(state)
        return True

    for count in range(1, _MAXIMUM_STEPS + 1):
        if unknowns[-1] - unknowns[-2] < _JUMP_DISTANCE:
            crossed = _jump(tracer, unknowns, tangent)
            if crossed is not None:
                curve = _between(unknowns, tangent, *crossed)
                top = _equal_volumes(curve)
                if not look_for_feed(curve, top):
                    return BubbleCurveEnd.STOPPED, count, unknowns, at_feed
                return BubbleCurveEnd.CRITICAL_POINT, count, curve(top), at_feed
        step = min(
            step, _MAXIMUM_STEP, _PHASE_DISTANCE_FRACTION * tracer.distance(unknowns)
        )
        while True:
            guess = unknowns + step * tangent
            found = tracer.correct(guess, tangent, float(tangent @ guess))
            if (
                found is not None
                and found[-1] - found[-2] > _IDENTICAL_PHASES
                and float(np.linalg.norm(found - guess)) <= step
            ):
                following = tracer.tangent(found, tangent)
                if following @ tangent >= _MINIMUM_TANGENT_COSINE:
                    break
            step *= _STEP_CUT
            if step < _MINIMUM_STEP:
                return BubbleCurveEnd.STOPPED, count, unknowns, at_feed
        if not look_for_feed(_between(unknowns, tangent, found, following), 1.0):
            return BubbleCurveEnd.STOPPED, count, unknowns, at_feed
        unknowns, tangent = found, following
        if not 0.0 <= unknowns[0] <= tracer.furthest:
            return BubbleCurveEnd.COMPLETE, count, unknowns, at_feed
        step *= _STEP_GROWTH
    return BubbleCurveEnd.STOPPED, _MAXIMUM_STEPS, unknowns, at_feed


def follow_bubble_curves(
    parameters: PengRobinsonMixtureParameters,
) -> tuple[BubbleCurve, ...]:
    """Follow the bubble-point curve that starts at each pure component.

    ``parameters`` are the engine's mixture parameters of the feed, without
    absent components. The start with the highest critical temperature comes
    first. A component above its critical temperature cannot boil and is skipped.
    """

    model = _Model(parameters)
    feed = np.array([row.mole_fraction for row in parameters.component_parameters])
    curves: list[BubbleCurve] = []
    for index in np.argsort(model.reduced_temperature):
        name = model.names[index]
        volumes = (
            _pure_volumes(model, int(index))
            if model.reduced_temperature[index] < 1.0
            else None
        )
        if volumes is None:
            curves.append(
                BubbleCurve(name, BubbleCurveEnd.SUPERCRITICAL_START, 0, None, ())
            )
            continue
        tracer = _Tracer(model, feed, int(index))
        pair = np.log(volumes)
        _, fugacity = model.phase(np.array([tracer.start, tracer.start]), pair)
        unknowns = np.concatenate(([0.0], fugacity[0] - fugacity[1], pair))
        end, steps, last, at_feed = _follow(tracer, unknowns)
        curves.append(
            BubbleCurve(
                name,
                end,
                steps,
                tracer.state(last),
                tuple(tracer.state(state) for state in at_feed),
            )
        )
    return tuple(curves)
