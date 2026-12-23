"""Turn a reservoir-oil analysis into Peng–Robinson components.

A laboratory reports an oil as methane, ethane, ... hexanes, and one heavy rest
called C7+, known only by its amount, molar mass and density. This module splits
that rest into carbon-number cuts, gives each cut a critical temperature,
critical pressure and acentric factor, and groups the cuts again.

Every number and equation comes from K. S. Pedersen, P. L. Christensen and
J. A. Shaikh, *Phase Behavior of Petroleum Reservoir Fluids*, 3rd ed., CRC Press,
2024 (DOI 10.1201/9780429457418); the equation numbers below are the book's.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import exp, fsum, isfinite, log, sqrt
from types import MappingProxyType
from typing import Final

import numpy as np
from scipy.optimize import brentq  # type: ignore[import-untyped]

from pvt_phase_simulator.physical_constants import UNIVERSAL_GAS_CONSTANT

ATMOSPHERE_PA: Final = 101_325.0
#: The book's reference state for liquid densities: 15 °C and 1 atm.
REFERENCE_TEMPERATURE_K: Final = 288.15
REFERENCE_PRESSURE_PA: Final = ATMOSPHERE_PA
LAST_CARBON_NUMBER: Final = 80
#: Eq. 5.20 is anchored at a C6 density of 0.86 times the C7+ density when only
#: the whole C7+ fraction was measured (section 5.1.3).
C6_DENSITY_RATIO: Final = 0.86
#: Chapter 7 recommends 10 to 12 groups for a comparison with laboratory data.
#: Its worked oils use 3 and 4, which happens to fit the published reports better;
#: docs/RESERVOIR_OIL.md shows both, and the default follows the recommendation.
DEFAULT_GROUPS: Final = 12
MAXIMUM_GROUPS: Final = 12


class OilInputError(ValueError):
    """The analysis cannot be described by this method."""


@dataclass(frozen=True, slots=True)
class DefinedComponent:
    """Table 5.1 constants of one light component."""

    label: str
    critical_temperature_k: float
    critical_pressure_pa: float
    acentric_factor: float
    molar_mass_g_mol: float


def _defined(
    label: str, tc_k: float, pc_bar: float, omega: float, molar_mass: float
) -> DefinedComponent:
    return DefinedComponent(label, tc_k, pc_bar * 1.0e5, omega, molar_mass)


#: Table 5.1, with the second decimal of Pc from Tables 5.8 and 7.5.
DEFINED_COMPONENTS: Final[Mapping[str, DefinedComponent]] = MappingProxyType(
    {
        item.label: item
        for item in (
            _defined("N2", 126.2, 33.94, 0.040, 28.014),
            _defined("CO2", 304.2, 73.76, 0.225, 44.010),
            _defined("H2S", 373.2, 89.4, 0.100, 34.080),
            _defined("C1", 190.6, 46.00, 0.008, 16.043),
            _defined("C2", 305.4, 48.84, 0.098, 30.070),
            _defined("C3", 369.8, 42.46, 0.152, 44.097),
            _defined("iC4", 408.1, 36.48, 0.176, 58.124),
            _defined("nC4", 425.2, 38.00, 0.193, 58.124),
            _defined("iC5", 460.4, 33.84, 0.227, 72.151),
            _defined("nC5", 469.6, 33.74, 0.251, 72.151),
            _defined("C6", 507.4, 29.69, 0.296, 86.178),
        )
    }
)
HEAVY: Final = "C7+"

#: Peng–Robinson kij of N2 and CO2 from Tables 7.6 and 7.12, which belong to the
#: book's worked oils, and of H2S from Table 4.2. Every hydrocarbon pair is zero.
#: Table 4.2 prints +0.017 for N2–CO2 and 0.010 for CO2–C7+ instead of -0.017 and
#: 0.100; docs/RESERVOIR_OIL.md gives the effect of that difference.
_KIJ: Final[Mapping[str, Mapping[str, float]]] = MappingProxyType(
    {
        "N2": {
            "CO2": -0.017,
            "H2S": 0.1767,
            "C1": 0.031,
            "C2": 0.052,
            "C3": 0.085,
            "iC4": 0.103,
            "nC4": 0.080,
            "iC5": 0.092,
            "nC5": 0.100,
            "C6": 0.080,
            HEAVY: 0.080,
        },
        "CO2": {
            "H2S": 0.0974,
            "C1": 0.120,
            "C2": 0.120,
            "C3": 0.120,
            "iC4": 0.120,
            "nC4": 0.120,
            "iC5": 0.120,
            "nC5": 0.120,
            "C6": 0.120,
            HEAVY: 0.100,
        },
        "H2S": {
            "C1": 0.0800,
            "C2": 0.0833,
            "C3": 0.0878,
            "iC4": 0.0474,
            "nC4": 0.0600,
            "iC5": 0.0600,
            "nC5": 0.0630,
            "C6": 0.0500,
            HEAVY: 0.0,
        },
    }
)


@dataclass(frozen=True, slots=True)
class CarbonCut:
    """One carbon-number fraction: amount per mole of oil, molar mass, density."""

    carbon_number: int
    mole_fraction: float
    molar_mass_g_mol: float
    density_g_cm3: float


@dataclass(frozen=True, slots=True)
class PlusFraction:
    """The unresolved heavy rest, from ``first_carbon_number`` upwards."""

    first_carbon_number: int
    mole_fraction: float
    molar_mass_g_mol: float
    density_g_cm3: float


@dataclass(frozen=True, slots=True)
class OilAnalysis:
    """A laboratory analysis: mole fractions of the oil that sum to one."""

    light: Mapping[str, float]
    plus: PlusFraction
    cuts: tuple[CarbonCut, ...] = ()

    def __post_init__(self) -> None:
        unknown = set(self.light) - set(DEFINED_COMPONENTS)
        if unknown:
            raise OilInputError(f"Unknown component: {', '.join(sorted(unknown))}.")
        amounts = [*self.light.values(), self.plus.mole_fraction]
        amounts += [cut.mole_fraction for cut in self.cuts]
        if not all(isfinite(value) and value >= 0.0 for value in amounts):
            raise OilInputError("Every amount must be zero or more.")
        if abs(fsum(amounts) - 1.0) > 1.0e-9:
            raise OilInputError("The amounts must add up to 100 mol %.")
        if self.plus.mole_fraction <= 0.0:
            raise OilInputError("A reservoir oil needs some C7+.")
        if self.light.get("C1", 0.0) <= 0.0:
            raise OilInputError("A reservoir oil needs some methane.")
        numbers = [cut.carbon_number for cut in self.cuts]
        if numbers != list(range(7, self.plus.first_carbon_number)):
            raise OilInputError("The measured cuts must run from C7 to the plus.")
        densities = [cut.density_g_cm3 for cut in self.cuts]
        densities.append(self.plus.density_g_cm3)
        for density in densities:
            if not 0.6 <= density <= 1.1:
                raise OilInputError("Densities must be between 0.6 and 1.1 g/cm³.")


@dataclass(frozen=True, slots=True)
class OilComponent:
    """One Peng–Robinson component of the described oil."""

    label: str
    mole_fraction: float
    critical_temperature_k: float
    critical_pressure_pa: float
    acentric_factor: float
    molar_mass_g_mol: float
    volume_shift_m3_mol: float

    @property
    def is_heavy(self) -> bool:
        return self.label not in DEFINED_COMPONENTS


def analysis_from_percent(
    light_percent: Mapping[str, float],
    plus_percent: float,
    plus_molar_mass_g_mol: float,
    plus_density_g_cm3: float,
) -> OilAnalysis:
    """An analysis that stops at C7+, from mol % that add up to about 100."""

    total = fsum((*light_percent.values(), plus_percent))
    if not abs(total - 100.0) <= 0.1:
        raise OilInputError(
            f"The amounts add up to {total:.2f} mol %; they must add up to 100."
        )
    return OilAnalysis(
        {label: value / total for label, value in light_percent.items()},
        PlusFraction(
            7, plus_percent / total, plus_molar_mass_g_mol, plus_density_g_cm3
        ),
    )


def cut_molar_mass(carbon_number: int) -> float:
    """Eq. 5.22."""

    return 14.0 * carbon_number - 4.0


def split_plus_fraction(
    plus: PlusFraction, density_before_g_cm3: float
) -> tuple[CarbonCut, ...]:
    """Split the heavy rest into cuts up to C80 (eqs. 5.10–5.12 and 5.20–5.22).

    The amounts fall by a constant factor per carbon number and the density rises
    with its logarithm; both are fixed by the measured molar mass and density.
    """

    first = plus.first_carbon_number
    numbers = range(first, LAST_CARBON_NUMBER + 1)
    masses = [cut_molar_mass(number) for number in numbers]

    def weights(slope: float) -> list[float]:
        return [exp(slope * (number - first)) for number in numbers]

    def mean_mass(slope: float) -> float:
        values = weights(slope)
        products = (a * b for a, b in zip(values, masses, strict=True))
        return fsum(products) / fsum(values)

    lowest, highest = mean_mass(-5.0), mean_mass(0.0)
    if not lowest < plus.molar_mass_g_mol < highest:
        raise OilInputError(
            f"The molar mass of C{first}+ must be between {lowest:.0f} and "
            f"{highest:.0f} g/mol."
        )
    slope = brentq(
        lambda value: mean_mass(value) - plus.molar_mass_g_mol, -5.0, 0.0, xtol=1e-14
    )
    shape = weights(slope)
    scale = plus.mole_fraction / fsum(shape)
    amounts = [value * scale for value in shape]
    volume = plus.mole_fraction * plus.molar_mass_g_mol / plus.density_g_cm3

    def density(number: int, rise: float) -> float:
        return density_before_g_cm3 + rise * log(number / (first - 1))

    def volume_error(rise: float) -> float:
        return (
            fsum(
                amount * mass / density(number, rise)
                for number, amount, mass in zip(numbers, amounts, masses, strict=True)
            )
            - volume
        )

    if volume_error(0.0) <= 0.0 or volume_error(2.0) >= 0.0:
        raise OilInputError(
            "The density of the heavy rest does not fit the cut before it."
        )
    rise = brentq(volume_error, 0.0, 2.0, xtol=1e-14)
    return tuple(
        CarbonCut(number, amount, mass, density(number, rise))
        for number, amount, mass in zip(numbers, amounts, masses, strict=True)
    )


def heavy_critical_properties(
    molar_mass_g_mol: float, density_g_cm3: float
) -> tuple[float, float, float]:
    """Tc (K), Pc (Pa) and acentric factor of one cut (eqs. 5.1–5.3 and 5.5).

    Coefficients: the Peng–Robinson rows of Table 5.3.
    """

    mass, density = molar_mass_g_mol, density_g_cm3
    critical_temperature = (
        73.4043 * density + 97.3562 * log(mass) + 0.618744 * mass - 2059.32 / mass
    )
    critical_pressure = ATMOSPHERE_PA * exp(
        0.0728462 + 2.18811 * density**0.25 + 163.910 / mass - 4043.23 / mass**2
    )
    kappa = (
        0.373765 + 5.49269e-3 * mass + 1.17934e-2 * density - 4.93049e-6 * mass * mass
    )
    acentric_factor = (
        1.54226 - sqrt(1.54226**2 - 4.0 * 0.26992 * (kappa - 0.37464))
    ) / (2.0 * 0.26992)
    return critical_temperature, critical_pressure, acentric_factor


def light_volume_shift(component: DefinedComponent) -> float:
    """Péneloux shift of a light component in m³/mol (eqs. 4.47 and 4.49)."""

    rackett = 0.29056 - 0.08775 * component.acentric_factor
    return (
        0.50033
        * UNIVERSAL_GAS_CONSTANT
        * component.critical_temperature_k
        / component.critical_pressure_pa
        * (0.25969 - rackett)
    )


def _pure_liquid_volume(tc: float, pc: float, omega: float) -> float:
    """Unshifted Peng–Robinson liquid volume at 15 °C and 1 atm, m³/mol."""

    r, t, p = UNIVERSAL_GAS_CONSTANT, REFERENCE_TEMPERATURE_K, REFERENCE_PRESSURE_PA
    kappa = 0.37464 + 1.54226 * omega - 0.26992 * omega * omega
    attraction = (
        0.45724 * (r * tc) ** 2 / pc * (1.0 + kappa * (1.0 - sqrt(t / tc))) ** 2
    )
    a, b = attraction * p / (r * t) ** 2, 0.07780 * r * tc / pc * p / (r * t)
    roots = np.roots([1.0, b - 1.0, a - 3.0 * b * b - 2.0 * b, b**3 + b * b - a * b])
    real = [root.real for root in roots if abs(root.imag) < 1e-9 and root.real > b]
    return float(min(real)) * r * t / p


def group_cuts(cuts: Sequence[CarbonCut], groups: int) -> tuple[OilComponent, ...]:
    """Lump cuts into groups of about equal weight (eqs. 5.29–5.31).

    A group closes at the cut where it reaches its share of the weight. That rule
    gives the groups of the book's Tables 5.9, 7.5 and 7.11.
    """

    if not 1 <= groups <= MAXIMUM_GROUPS:
        raise OilInputError(f"Use between 1 and {MAXIMUM_GROUPS} heavy groups.")
    total = fsum(cut.mole_fraction * cut.molar_mass_g_mol for cut in cuts)
    parts: list[list[CarbonCut]] = [[]]
    running = 0.0
    for cut in cuts:
        parts[-1].append(cut)
        running += cut.mole_fraction * cut.molar_mass_g_mol
        if len(parts) < groups and running >= total * len(parts) / groups:
            parts.append([])
    return tuple(_lump(part) for part in parts if part)


def _lump(cuts: Sequence[CarbonCut]) -> OilComponent:
    amount = fsum(cut.mole_fraction for cut in cuts)
    weights = [cut.mole_fraction * cut.molar_mass_g_mol for cut in cuts]
    weight = fsum(weights)
    volume = fsum(w / cut.density_g_cm3 for w, cut in zip(weights, cuts, strict=True))
    properties = [
        heavy_critical_properties(cut.molar_mass_g_mol, cut.density_g_cm3)
        for cut in cuts
    ]
    tc, pc, omega = (
        fsum(w * item[index] for w, item in zip(weights, properties, strict=True))
        / weight
        for index in range(3)
    )
    first, last = cuts[0].carbon_number, cuts[-1].carbon_number
    # Eq. 4.44 defines the shift as v(PR) - v(measured). Eq. 5.6 is printed with
    # the opposite sign, but the shifts in Tables 7.5 and 7.11 follow eq. 4.44.
    measured_volume = volume / amount * 1.0e-6
    return OilComponent(
        f"C{first}" if first == last else f"C{first}-C{last}",
        amount,
        tc,
        pc,
        omega,
        weight / amount,
        _pure_liquid_volume(tc, pc, omega) - measured_volume,
    )


def carbon_cuts(analysis: OilAnalysis) -> tuple[CarbonCut, ...]:
    """The measured cuts followed by the split of the heavy rest."""

    if analysis.cuts:
        before = analysis.cuts[-1].density_g_cm3
    else:
        before = C6_DENSITY_RATIO * analysis.plus.density_g_cm3
    return (*analysis.cuts, *split_plus_fraction(analysis.plus, before))


def describe_oil(
    analysis: OilAnalysis, groups: int = DEFAULT_GROUPS
) -> tuple[OilComponent, ...]:
    """All Peng–Robinson components of the oil, light ones first."""

    light = [
        OilComponent(
            item.label,
            analysis.light[item.label],
            item.critical_temperature_k,
            item.critical_pressure_pa,
            item.acentric_factor,
            item.molar_mass_g_mol,
            light_volume_shift(item),
        )
        for item in DEFINED_COMPONENTS.values()
        if analysis.light.get(item.label, 0.0) > 0.0
    ]
    return (*light, *group_cuts(carbon_cuts(analysis), groups))


def interaction_coefficient(
    first: OilComponent, second: OilComponent, methane_heavy_kij: float = 0.0
) -> float:
    """kij of one pair; ``methane_heavy_kij`` is the only adjustable one."""

    if first.label == second.label:
        return 0.0
    names = tuple(HEAVY if item.is_heavy else item.label for item in (first, second))
    for one, other in (names, names[::-1]):
        if one in _KIJ and other in _KIJ[one]:
            return _KIJ[one][other]
    if set(names) == {"C1", HEAVY}:
        return methane_heavy_kij
    return 0.0
