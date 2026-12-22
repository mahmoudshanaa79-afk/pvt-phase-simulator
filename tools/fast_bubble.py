"""Bubble pressures of many two-component states at once, for fitting kij.

The production solver takes about a second per state, too slow for the tens of
thousands of trial values a fit needs. This is the same Peng-Robinson model
written for arrays and solved by successive substitution. It is used to choose
kij and never to report an error: every error in a report comes from the
production solver, and ``tests/test_fitted_kij_study.py`` checks this solver
against those results.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final

import numpy as np
from numpy.typing import NDArray

from pvt_phase_simulator.component_database import get_component

type Array = NDArray[np.float64]

GAS_CONSTANT: Final = 8.31446261815324
ROOT_2: Final = 2.0**0.5
#: A result whose two phases are closer than this is the trivial solution.
TRIVIAL_DIFFERENCE: Final = 1.0e-3


def _roots(a: Array, b: Array) -> tuple[Array, Array]:
    """Liquid and vapour roots of the Peng-Robinson cubic."""

    c2 = -(1.0 - b)
    c1 = a - 3.0 * b * b - 2.0 * b
    c0 = -(a * b - b * b - b**3)
    q = (c2 * c2 - 3.0 * c1) / 9.0
    r = (2.0 * c2**3 - 9.0 * c2 * c1 + 27.0 * c0) / 54.0
    discriminant = r * r - q**3
    three = discriminant < 0.0
    size = np.sqrt(np.where(three, q, 1.0))
    angle = np.arccos(np.clip(np.where(three, r / size**3, 0.0), -1.0, 1.0))
    trio = np.sort(
        np.stack(
            [
                -2.0 * size * np.cos((angle + shift) / 3.0) - c2 / 3.0
                for shift in (0.0, 2.0 * np.pi, -2.0 * np.pi)
            ]
        ),
        axis=0,
    )
    single = -np.sign(r) * np.cbrt(
        np.abs(r) + np.sqrt(np.where(three, 0.0, discriminant))
    )
    single = np.where(single == 0.0, 1.0e-300, single)
    single = single + q / single - c2 / 3.0
    lowest = np.where(trio[0] > b, trio[0], np.where(trio[1] > b, trio[1], trio[2]))
    liquid = np.where(three, lowest, single)
    vapour = np.where(three, trio[2], single)
    for root in (liquid, vapour):
        for _ in range(3):
            value = ((root + c2) * root + c1) * root + c0
            slope = (3.0 * root + 2.0 * c2) * root + c1
            usable = np.abs(slope) > 1.0e-14
            root -= np.where(usable, value / np.where(usable, slope, 1.0), 0.0)
    return liquid, vapour


def bubble_pressures_kpa(
    points: Sequence[Mapping[str, str]],
    index: NDArray[np.intp],
    kij: Array,
    iterations: int = 3000,
) -> Array:
    """Bubble pressure of ``points[index[n]]`` at ``kij[n]``; nan if not solved."""

    temperature = np.array([float(p["temperature_k"]) for p in points])
    energy, size, wilson = [], [], []
    for name in ("component_1", "component_2"):
        items = [get_component(p[name]) for p in points]
        tc = np.array([c.critical_temperature_k for c in items])
        pc = np.array([c.critical_pressure_pa for c in items])
        omega = np.array([c.acentric_factor for c in items])
        kappa = 0.37464 + 1.54226 * omega - 0.26992 * omega**2
        alpha = (1.0 + kappa * (1.0 - np.sqrt(temperature / tc))) ** 2
        energy.append((0.45724 * (GAS_CONSTANT * tc) ** 2 / pc * alpha)[index])
        size.append((0.07780 * GAS_CONSTANT * tc / pc)[index])
        wilson.append(
            (pc * np.exp(5.373 * (1.0 + omega) * (1.0 - tc / temperature)))[index]
        )
    (a1, a2), (b1, b2) = energy, size
    cross = np.sqrt(a1 * a2) * (1.0 - kij)
    rt = (GAS_CONSTANT * temperature)[index]
    x = np.array([float(p["liquid_fraction_1"]) for p in points])[index]
    pressure = np.array([float(p["pressure_kpa"]) for p in points])[index] * 1.0e3
    y = x * wilson[0] / (x * wilson[0] + (1.0 - x) * wilson[1])

    def log_fugacity(n: NDArray[np.intp], z: Array, vapour: bool) -> list[Array]:
        rows = (z * a1[n] + (1 - z) * cross[n], z * cross[n] + (1 - z) * a2[n])
        a_mix = z * rows[0] + (1.0 - z) * rows[1]
        b_mix = z * b1[n] + (1.0 - z) * b2[n]
        a = a_mix * pressure[n] / rt[n] ** 2
        b = b_mix * pressure[n] / rt[n]
        root = _roots(a, b)[1 if vapour else 0]
        logarithm = np.log((root + (1 + ROOT_2) * b) / (root + (1 - ROOT_2) * b))
        return [
            own / b_mix * (root - 1.0)
            - np.log(root - b)
            - a / (2.0 * ROOT_2 * b) * (2.0 * row / a_mix - own / b_mix) * logarithm
            for own, row in ((b1[n], rows[0]), (b2[n], rows[1]))
        ]

    solved = np.full(len(index), np.nan)
    active = np.arange(len(index))
    with np.errstate(all="ignore"):
        for _ in range(iterations):
            liquid = log_fugacity(active, x[active], False)
            vapour = log_fugacity(active, y[active], True)
            first = x[active] * np.exp(liquid[0] - vapour[0])
            total = first + (1.0 - x[active]) * np.exp(liquid[1] - vapour[1])
            new = first / total
            change = np.abs(np.log(total)) + 2.0 * np.abs(new - y[active])
            y[active] = new
            pressure[active] *= np.exp(0.7 * np.clip(np.log(total), -0.2, 0.2))
            done = active[change < 1.0e-10]
            solved[done] = pressure[done]
            active = active[np.isfinite(change) & (change >= 1.0e-10)]
            if not len(active):
                break
    trivial = (np.abs(y - x) <= TRIVIAL_DIFFERENCE) & (np.minimum(x, 1 - x) >= 5.0e-3)
    solved[trivial] = np.nan
    return solved / 1.0e3
