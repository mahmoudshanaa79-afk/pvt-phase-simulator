"""The butane bubble points, solved by a second Peng-Robinson implementation.

Nothing here imports the engine. The equations are written out again and solved
by Newton's method in ln K and ln P, so agreement with the committed record
checks the admission end to end: the constants, their units, the mixing rules
and the solver. It verifies the calculation, not the accuracy of the model.
"""

from __future__ import annotations

import csv
import json
from math import exp, log, sqrt
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
RECORD = ROOT / "docs/validation/module17_vle_validation.csv"
GAS_CONSTANT = 8.31446261815324
HEAVY = {
    "ch4_c2": (305.322, 4_872_200.0, 0.099500),
    "ch4_c3": (369.890, 4_251_200.0, 0.152100),
    # Yang & Richter (2025) Table 5, typed here separately from the database.
    "ch4_ic4": (407.810, 3_629_000.0, 0.184000),
    "ch4_nc4": (425.125, 3_796_000.0, 0.201000),
}
METHANE = (190.564, 4_599_200.0, 0.011420)


def _parameters(constants, temperature_k):
    a, b = [], []
    for critical_temperature, critical_pressure, omega in constants:
        kappa = 0.37464 + 1.54226 * omega - 0.26992 * omega**2
        alpha = (1 + kappa * (1 - sqrt(temperature_k / critical_temperature))) ** 2
        product = GAS_CONSTANT * critical_temperature
        a.append(0.45724 * product**2 / critical_pressure * alpha)
        b.append(0.07780 * product / critical_pressure)
    return np.array(a), np.array(b)


def _ln_phi(temperature_k, pressure_pa, z, a, b, liquid):
    pair = np.sqrt(np.outer(a, a))
    a_mix, b_mix = z @ pair @ z, z @ b
    rt = GAS_CONSTANT * temperature_k
    big_a, big_b = a_mix * pressure_pa / rt**2, b_mix * pressure_pa / rt
    roots = np.roots(
        [
            1,
            big_b - 1,
            big_a - 3 * big_b**2 - 2 * big_b,
            -(big_a * big_b - big_b**2 - big_b**3),
        ]
    )
    real = [r.real for r in roots if abs(r.imag) < 1e-9 and r.real > big_b]
    factor = min(real) if liquid else max(real)
    root_2 = sqrt(2)
    return (
        b / b_mix * (factor - 1)
        - log(factor - big_b)
        - big_a
        / (2 * root_2 * big_b)
        * (2 * (pair @ z) / a_mix - b / b_mix)
        * log((factor + (1 + root_2) * big_b) / (factor + (1 - root_2) * big_b))
    )


def _bubble_pressure(constants, temperature_k, x, pressure_pa, y):
    a, b = _parameters(constants, temperature_k)
    unknowns = np.log(np.r_[y / x, pressure_pa])

    def residual(values):
        pressure, vapor = exp(values[2]), np.exp(values[:2]) * x
        liquid_phi = _ln_phi(temperature_k, pressure, x, a, b, True)
        vapor_phi = _ln_phi(temperature_k, pressure, vapor / vapor.sum(), a, b, False)
        return np.r_[values[:2] - liquid_phi + vapor_phi, vapor.sum() - 1]

    for _ in range(80):
        error = residual(unknowns)
        if abs(error).max() < 1e-12:
            break
        columns = [
            (residual(unknowns + step) - residual(unknowns - step)) / 2e-6
            for step in np.eye(3) * 1e-6
        ]
        change = np.linalg.solve(np.array(columns).T, -error)
        unknowns = unknowns + change * min(1.0, 0.3 / max(abs(change).max(), 1e-30))
    assert abs(residual(unknowns)).max() < 1e-10
    return exp(unknowns[2])


@pytest.mark.parametrize(
    ("system", "count"),
    (("ch4_c2", 17), ("ch4_c3", 23), ("ch4_ic4", 17), ("ch4_nc4", 19)),
)
def test_every_bubble_pressure_is_reproduced(system: str, count: int) -> None:
    with RECORD.open(encoding="utf-8", newline="") as stream:
        rows = [row for row in csv.DictReader(stream) if row["system_id"] == system]
    assert len(rows) == count
    for row in rows:
        pressure = _bubble_pressure(
            (METHANE, HEAVY[system]),
            float(row["temperature_k"]),
            np.array(json.loads(row["liquid_mole_fractions"])),
            float(row["experimental_pressure_pa"]),
            np.array(json.loads(row["vapor_mole_fractions"])),
        )
        assert pressure == pytest.approx(
            float(row["bubble_predicted_pressure_pa"]), rel=1e-9
        ), row["source_point_id"]
