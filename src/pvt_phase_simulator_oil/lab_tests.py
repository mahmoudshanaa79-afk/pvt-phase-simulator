"""The three laboratory tests of a black oil, calculated.

Definitions follow chapter 3 of Pedersen, Christensen and Shaikh (2024) and
chapter 11 of McCain (2017). Volumes include the Péneloux correction.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import fsum
from typing import Final

from pvt_phase_simulator.physical_constants import UNIVERSAL_GAS_CONSTANT
from pvt_phase_simulator_oil.characterization import ATMOSPHERE_PA
from pvt_phase_simulator_oil.equilibrium import (
    BubblePoint,
    OilCalculationError,
    OilModel,
)

AIR_MOLAR_MASS_G_MOL: Final = 28.964
PSI_PA: Final = 6_894.757293168
#: Cubic feet per barrel: 42 US gallons of 231 cubic inches.
CUBIC_FEET_PER_BARREL: Final = 42.0 * 231.0 / 1728.0
WATER_DENSITY_60F_KG_M3: Final = 999.016


@dataclass(frozen=True, slots=True)
class StandardConditions:
    """Where gas volumes and the residual oil are measured."""

    temperature_k: float
    pressure_pa: float

    @property
    def gas_molar_volume_m3(self) -> float:
        return UNIVERSAL_GAS_CONSTANT * self.temperature_k / self.pressure_pa


#: 15 °C and 1 atm, and 60 °F and 14.65 psia.
METRIC_STANDARD: Final = StandardConditions(288.15, ATMOSPHERE_PA)
FIELD_STANDARD: Final = StandardConditions(519.67 / 1.8, 14.65 * PSI_PA)


@dataclass(frozen=True, slots=True)
class ExpansionRow:
    """Constant composition expansion: nothing leaves the cell."""

    pressure_pa: float
    relative_volume: float
    liquid_volume_fraction: float
    y_function: float | None


@dataclass(frozen=True, slots=True)
class LiberationRow:
    """Differential liberation: all gas is removed after each step."""

    pressure_pa: float
    oil_volume_factor: float
    solution_gas_ratio: float
    oil_density_kg_m3: float
    gas_z_factor: float | None
    gas_volume_factor: float | None
    gas_gravity: float | None


@dataclass(frozen=True, slots=True)
class LiberationResult:
    bubble_pressure_pa: float
    rows: tuple[LiberationRow, ...]
    residual_oil_density_kg_m3: float
    residual_oil_molar_mass_g_mol: float


@dataclass(frozen=True, slots=True)
class SeparatorResult:
    """A separator train down to the stock tank."""

    bubble_pressure_pa: float
    oil_volume_factors: tuple[float, ...]
    gas_oil_ratios: tuple[float, ...]
    gas_gravities: tuple[float | None, ...]
    tank_oil_density_kg_m3: float
    tank_oil_molar_mass_g_mol: float

    @property
    def total_gas_oil_ratio(self) -> float:
        return fsum(self.gas_oil_ratios)


def api_gravity(density_kg_m3: float) -> float:
    return 141.5 / (density_kg_m3 / WATER_DENSITY_60F_KG_M3) - 131.5


def _check(pressures: Sequence[float]) -> list[float]:
    values = sorted(set(pressures), reverse=True)
    if not values or not values[-1] > 0.0:
        raise OilCalculationError("Pressures must be above zero.")
    return values


def constant_composition_expansion(
    model: OilModel, temperature_k: float, pressures_pa: Sequence[float]
) -> tuple[BubblePoint, tuple[ExpansionRow, ...]]:
    """Relative volume V/V(bubble point) while the pressure falls."""

    point = model.bubble_point(temperature_k)
    reference = point.liquid.molar_volume_m3
    rows = []
    for pressure in _check(pressures_pa):
        if pressure >= point.pressure_pa:
            liquid = model.phase(model.composition, temperature_k, pressure)
            volume = liquid.molar_volume_m3 / reference
            rows.append(ExpansionRow(pressure, volume, 1.0, None))
            continue
        state = model.flash(model.composition, temperature_k, pressure)
        oil = (1.0 - state.gas_fraction) * state.liquid.molar_volume_m3
        gas = state.gas_fraction * state.gas.molar_volume_m3 if state.gas else 0.0
        relative = (oil + gas) / reference
        y_function = (
            (point.pressure_pa - pressure) / (pressure * (relative - 1.0))
            if relative > 1.0
            else None
        )
        rows.append(ExpansionRow(pressure, relative, oil / (oil + gas), y_function))
    return point, tuple(rows)


def differential_liberation(
    model: OilModel,
    temperature_k: float,
    pressures_pa: Sequence[float],
    standard: StandardConditions = METRIC_STANDARD,
    final_steps: int = 1,
) -> LiberationResult:
    """Lower the pressure in steps and remove the gas after each one.

    The last step goes to the standard pressure at reservoir temperature; the
    oil left is then cooled to standard conditions and called residual oil.
    ``final_steps`` splits that last step: 1 is the textbook single step, a large
    number means the gas is bled off gradually.
    """

    point = model.bubble_point(temperature_k)
    pressures = [
        value for value in _check(pressures_pa) if value > standard.pressure_pa
    ]
    if final_steps < 1:
        raise OilCalculationError("The last step needs at least one part.")
    start = min([*pressures, point.pressure_pa])
    ratio = standard.pressure_pa / start
    pressures += [
        start * ratio ** (part / final_steps) for part in range(1, final_steps)
    ]
    pressures.append(standard.pressure_pa)
    if not any(abs(value / point.pressure_pa - 1.0) < 1.0e-9 for value in pressures):
        pressures.append(point.pressure_pa)
    pressures.sort(reverse=True)

    oil = model.composition
    amount = 1.0
    steps: list[tuple[float, float, float, float, tuple[float, float, float] | None]]
    steps = []
    for pressure in pressures:
        released = 0.0
        gas_values = None
        if pressure >= point.pressure_pa * (1.0 - 1.0e-9):
            liquid = model.phase(oil, temperature_k, pressure)
        else:
            state = model.flash(oil, temperature_k, pressure)
            liquid = state.liquid
            if state.gas is not None:
                released = amount * state.gas_fraction
                amount -= released
                oil = liquid.composition
                volume = state.gas.molar_volume_m3
                gas_values = (
                    volume * pressure / (UNIVERSAL_GAS_CONSTANT * temperature_k),
                    volume / standard.gas_molar_volume_m3,
                    state.gas.molar_mass_g_mol / AIR_MOLAR_MASS_G_MOL,
                )
        steps.append(
            (
                pressure,
                amount * liquid.molar_volume_m3,
                liquid.density_kg_m3,
                released,
                gas_values,
            )
        )
    residual = model.phase(
        oil, standard.temperature_k, standard.pressure_pa, liquid=True
    )
    residual_volume = amount * residual.molar_volume_m3
    remaining = fsum(step[3] for step in steps)
    rows = []
    for pressure, volume, density, released, gas_values in steps:
        remaining -= released
        z, factor, gravity = gas_values or (None, None, None)
        rows.append(
            LiberationRow(
                pressure,
                volume / residual_volume,
                max(remaining, 0.0) * standard.gas_molar_volume_m3 / residual_volume,
                density,
                z,
                factor,
                gravity,
            )
        )
    return LiberationResult(
        point.pressure_pa,
        tuple(rows),
        residual.density_kg_m3,
        residual.molar_mass_g_mol,
    )


def separator_test(
    model: OilModel,
    reservoir_temperature_k: float,
    stages: Sequence[tuple[float, float]],
    standard: StandardConditions = METRIC_STANDARD,
) -> SeparatorResult:
    """Flash saturated oil through (temperature K, pressure Pa) stages.

    The oil after the last stage is measured at standard conditions. The first
    volume factor belongs to the saturated reservoir oil, the next ones to the
    oil leaving each stage.
    """

    if not stages:
        raise OilCalculationError("A separator test needs at least one stage.")
    point = model.bubble_point(reservoir_temperature_k)
    oil = model.composition
    amount = 1.0
    volumes = [point.liquid.molar_volume_m3]
    gases: list[float] = []
    gravities: list[float | None] = []
    for temperature, pressure in stages:
        state = model.flash(oil, temperature, pressure)
        gases.append(amount * state.gas_fraction)
        amount -= gases[-1]
        oil = state.liquid.composition
        volumes.append(amount * state.liquid.molar_volume_m3)
        gravities.append(
            None
            if state.gas is None
            else state.gas.molar_mass_g_mol / AIR_MOLAR_MASS_G_MOL
        )
    tank = model.phase(oil, standard.temperature_k, standard.pressure_pa, liquid=True)
    tank_volume = amount * tank.molar_volume_m3
    return SeparatorResult(
        point.pressure_pa,
        tuple(volume / tank_volume for volume in volumes),
        tuple(gas * standard.gas_molar_volume_m3 / tank_volume for gas in gases),
        tuple(gravities),
        tank.density_kg_m3,
        tank.molar_mass_g_mol,
    )
