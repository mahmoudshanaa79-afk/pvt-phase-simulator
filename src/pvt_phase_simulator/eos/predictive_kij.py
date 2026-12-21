"""Predicted kij(T) for pairs that contain CO2, N2 or H2S (PPR78).

``kij = 0`` is the validated default for the hydrocarbon pairs of this project
and is not changed here. It is poor for CO2, N2 and H2S with hydrocarbons and
with each other, so those pairs take the PPR78 prediction of Jaubert and
Mutelet::

    kij = [ -1/2 sum_k sum_l (al_ik - al_jk)(al_il - al_jl) E_kl(T)
            - (sqrt(a_i)/b_i - sqrt(a_j)/b_j)^2 ] / [ 2 sqrt(a_i a_j) / (b_i b_j) ]

    E_kl(T) = A_kl (298.15/T)^(B_kl/A_kl - 1)

``al_ik`` is the fraction of molecule i's groups that are group k; a_i(T) and
b_i are this engine's own. Nothing here is fitted to this project's data.

The constants are those printed in R. Privat's doctoral thesis (INPL, Nancy,
2008), Table II.4, p. 198,
http://docnum.univ-lorraine.fr/public/INPL/2008_PRIVAT_R.pdf. They were compared
one by one with a second published copy (the open-source ``thermo`` library),
and the pairs of single-group molecules also with Table 1 of the authors' open
chapter, https://www.intechopen.com/chapters/45945.

kij depends on temperature. A mapping from ``predict_binary_interactions``
belongs to one temperature. For a path of changing temperature (phase envelope,
arclength tracing, critical-point search) pass ``PPR78Interactions`` instead:
the solvers evaluate it at every temperature they visit, with its exact slope
``d kij / dT`` where they need temperature derivatives.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from math import isfinite, sqrt
from types import MappingProxyType
from typing import Final

from pvt_phase_simulator._validation import require_positive as _require_positive
from pvt_phase_simulator.eos.derivatives import (
    calculate_pure_component_temperature_derivatives,
)
from pvt_phase_simulator.eos.mixing_rules import (
    BinaryInteractionMapping,
    TemperatureDependentInteractions,
    calculate_pure_component_mixture_parameters,
)
from pvt_phase_simulator.fluid_models import (
    Component,
    FluidMixture,
    MixtureComponent,
)

PPR78_REFERENCE_TEMPERATURE_K: Final = 298.15

#: Components whose pairs take a predicted kij.
PREDICTED_KIJ_COMPONENTS: Final = frozenset(
    {"Carbon dioxide", "Nitrogen", "Hydrogen sulfide"}
)

#: Number of each elementary group in each supported molecule.
COMPONENT_GROUPS: Final[Mapping[str, Mapping[str, int]]] = {
    "Methane": {"CH4": 1},
    "Ethane": {"C2H6": 1},
    "Propane": {"CH3": 2, "CH2": 1},
    "Isobutane": {"CH3": 3, "CH": 1},
    "n-Butane": {"CH3": 2, "CH2": 2},
    "Carbon dioxide": {"CO2": 1},
    "Nitrogen": {"N2": 1},
    "Hydrogen sulfide": {"H2S": 1},
}

#: (A_kl, B_kl) in MPa, as printed.
GROUP_CONSTANTS_MPA: Final[Mapping[frozenset[str], tuple[float, float]]] = {
    frozenset(("CH3", "CH2")): (74.81, 165.74),
    frozenset(("CH3", "CH")): (261.48, 388.78),
    frozenset(("CO2", "CH3")): (164.02, 269.03),
    frozenset(("CO2", "CH2")): (136.92, 254.61),
    frozenset(("CO2", "CH")): (184.27, 762.13),
    frozenset(("CO2", "CH4")): (137.26, 194.22),
    frozenset(("CO2", "C2H6")): (135.54, 239.52),
    frozenset(("N2", "CH3")): (52.74, 87.19),
    frozenset(("N2", "CH2")): (82.28, 202.82),
    frozenset(("N2", "CH")): (365.38, 521.87),
    frozenset(("N2", "CH4")): (37.90, 37.20),
    frozenset(("N2", "C2H6")): (61.59, 84.92),
    frozenset(("N2", "CO2")): (98.42, 221.40),
    frozenset(("H2S", "CH3")): (158.40, 241.23),
    frozenset(("H2S", "CH2")): (134.62, 138.29),
    frozenset(("H2S", "CH")): (193.88, 307.80),
    frozenset(("H2S", "CH4")): (181.18, 288.93),
    frozenset(("H2S", "C2H6")): (157.20, 217.07),
    frozenset(("H2S", "CO2")): (134.86, 201.43),
    frozenset(("H2S", "N2")): (319.47, 550.06),
}
_PA_PER_MPA: Final = 1.0e6


def _group_fractions(component: Component) -> dict[str, float]:
    try:
        groups = COMPONENT_GROUPS[component.name]
    except KeyError as error:
        raise ValueError(f"no PPR78 groups are defined for {component.name}.") from (
            error
        )
    total = sum(groups.values())
    return {group: count / total for group, count in groups.items()}


def ppr78_group_energy_pa(first: str, second: str, temperature_k: float) -> float:
    """``E_kl(T)`` in Pa for two different groups."""

    a_kl, b_kl = GROUP_CONSTANTS_MPA[frozenset((first, second))]
    ratio = PPR78_REFERENCE_TEMPERATURE_K / temperature_k
    return a_kl * _PA_PER_MPA * float(ratio ** (b_kl / a_kl - 1.0))


def calculate_ppr78_kij(
    first: Component, second: Component, temperature_k: float
) -> float:
    """Predicted kij of one pair that contains CO2, N2 or H2S."""

    _require_positive(temperature_k, "temperature_k")
    if not {first.name, second.name} & PREDICTED_KIJ_COMPONENTS:
        raise ValueError(
            "PPR78 is used only for pairs with CO2, N2 or H2S; hydrocarbon pairs "
            "keep the validated kij = 0."
        )
    if first.name == second.name:
        raise ValueError("kij needs two different components.")
    first_groups = _group_fractions(first)
    second_groups = _group_fractions(second)
    groups = sorted(set(first_groups) | set(second_groups))
    difference = {
        group: first_groups.get(group, 0.0) - second_groups.get(group, 0.0)
        for group in groups
    }
    # -1/2 over all ordered pairs is -1 over the unordered pairs.
    interaction = -sum(
        difference[k] * difference[m] * ppr78_group_energy_pa(k, m, temperature_k)
        for index, k in enumerate(groups)
        for m in groups[index + 1 :]
    )
    one, two = (
        calculate_pure_component_mixture_parameters(
            MixtureComponent(component, 0.5), temperature_k
        )
        for component in (first, second)
    )
    delta_one = sqrt(one.a_alpha) / one.b
    delta_two = sqrt(two.a_alpha) / two.b
    return (interaction - (delta_one - delta_two) ** 2) / (2.0 * delta_one * delta_two)


def predict_binary_interactions(
    mixture: FluidMixture, temperature_k: float
) -> dict[tuple[str, str], float]:
    """Symmetric engine mapping for ``mixture`` at ``temperature_k``.

    Only pairs with CO2, N2 or H2S appear. Hydrocarbon pairs are left out, so
    the engine records them as its default kij = 0. The mapping is empty for a
    mixture without these gases.
    """

    mapping: dict[tuple[str, str], float] = {}
    components = [item.component for item in mixture.components]
    for index, first in enumerate(components):
        for second in components[index + 1 :]:
            if {first.name, second.name} & PREDICTED_KIJ_COMPONENTS:
                kij = calculate_ppr78_kij(first, second, temperature_k)
                mapping[(first.name, second.name)] = kij
                mapping[(second.name, first.name)] = kij
    return mapping


def calculate_ppr78_kij_temperature_derivative(
    first: Component, second: Component, temperature_k: float
) -> float:
    """Exact ``d kij / dT`` (K^-1) of ``calculate_ppr78_kij``."""

    kij = calculate_ppr78_kij(first, second, temperature_k)
    first_groups = _group_fractions(first)
    second_groups = _group_fractions(second)
    groups = sorted(set(first_groups) | set(second_groups))
    difference = {
        group: first_groups.get(group, 0.0) - second_groups.get(group, 0.0)
        for group in groups
    }
    # d E_kl / dT = -(B_kl/A_kl - 1) E_kl / T.
    interaction_slope = 0.0
    for index, k in enumerate(groups):
        for m in groups[index + 1 :]:
            a_kl, b_kl = GROUP_CONSTANTS_MPA[frozenset((k, m))]
            energy = ppr78_group_energy_pa(k, m, temperature_k)
            interaction_slope += (
                difference[k] * difference[m] * (b_kl / a_kl - 1.0) * energy
            ) / temperature_k
    deltas = []
    delta_slopes = []
    for component in (first, second):
        pure = calculate_pure_component_mixture_parameters(
            MixtureComponent(component, 0.5), temperature_k
        )
        slope = calculate_pure_component_temperature_derivatives(
            component, temperature_k
        ).a_alpha_temperature_derivative
        deltas.append(sqrt(pure.a_alpha) / pure.b)
        delta_slopes.append(slope / (2.0 * pure.b * sqrt(pure.a_alpha)))
    gap = deltas[0] - deltas[1]
    gap_slope = delta_slopes[0] - delta_slopes[1]
    denominator = 2.0 * deltas[0] * deltas[1]
    denominator_slope = 2.0 * (
        delta_slopes[0] * deltas[1] + deltas[0] * delta_slopes[1]
    )
    # kij = numerator / denominator.
    numerator_slope = interaction_slope - 2.0 * gap * gap_slope
    return (numerator_slope - kij * denominator_slope) / denominator


@lru_cache(maxsize=4096)
def _ppr78_mappings(
    components: tuple[Component, ...], temperature_k: float
) -> tuple[BinaryInteractionMapping, BinaryInteractionMapping]:
    values: dict[tuple[str, str], float] = {}
    slopes: dict[tuple[str, str], float] = {}
    for index, first in enumerate(components):
        for second in components[index + 1 :]:
            if {first.name, second.name} & PREDICTED_KIJ_COMPONENTS:
                kij = calculate_ppr78_kij(first, second, temperature_k)
                slope = calculate_ppr78_kij_temperature_derivative(
                    first, second, temperature_k
                )
                for pair in ((first.name, second.name), (second.name, first.name)):
                    values[pair] = kij
                    slopes[pair] = slope
    return MappingProxyType(values), MappingProxyType(slopes)


@dataclass(frozen=True, slots=True)
class PPR78Interactions(TemperatureDependentInteractions):
    """PPR78 ``kij(T)`` for the gas pairs of ``components``, at any temperature.

    Hydrocarbon pairs are left out at every temperature, so they keep the
    validated ``kij = 0``, unless ``fixed_interactions`` gives them a constant
    value, as ``(first name, second name, kij)`` once per pair. A fixed value
    for a pair with a gas is refused: those pairs are predicted.
    """

    components: tuple[Component, ...]
    fixed_interactions: tuple[tuple[str, str, float], ...] = ()

    def __post_init__(self) -> None:
        names = [component.name for component in self.components]
        if len(set(names)) != len(names):
            raise ValueError("components must be distinct.")
        for component in self.components:
            if component.name not in COMPONENT_GROUPS:
                raise ValueError(f"no PPR78 groups are defined for {component.name}.")
        seen: set[frozenset[str]] = set()
        for first, second, value in self.fixed_interactions:
            pair = frozenset((first, second))
            if first == second or not pair <= set(names) or pair in seen:
                raise ValueError(f"fixed kij {first}-{second} is not a valid pair.")
            if pair & PREDICTED_KIJ_COMPONENTS:
                raise ValueError(
                    f"{first}-{second} has a predicted kij and cannot be fixed."
                )
            if not isfinite(value):
                raise ValueError("fixed kij values must be finite.")
            seen.add(pair)

    @classmethod
    def for_mixture(
        cls,
        mixture: FluidMixture,
        fixed_interactions: tuple[tuple[str, str, float], ...] = (),
    ) -> "PPR78Interactions":
        return cls(
            tuple(item.component for item in mixture.components), fixed_interactions
        )

    def values_at(self, temperature_k: float) -> BinaryInteractionMapping:
        _require_positive(temperature_k, "temperature_k")
        return _with_fixed(self, float(temperature_k))

    def temperature_derivatives_at(
        self, temperature_k: float
    ) -> BinaryInteractionMapping:
        _require_positive(temperature_k, "temperature_k")
        # Fixed values do not change with temperature.
        return _ppr78_mappings(self.components, float(temperature_k))[1]


@lru_cache(maxsize=4096)
def _with_fixed(
    model: PPR78Interactions, temperature_k: float
) -> BinaryInteractionMapping:
    predicted = _ppr78_mappings(model.components, temperature_k)[0]
    if not model.fixed_interactions:
        return predicted
    values = dict(predicted)
    for first, second, value in model.fixed_interactions:
        values[(first, second)] = value
        values[(second, first)] = value
    return MappingProxyType(values)
