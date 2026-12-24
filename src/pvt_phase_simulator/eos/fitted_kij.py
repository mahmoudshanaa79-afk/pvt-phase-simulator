"""kij for CO2, N2 and H2S pairs: fitted to measurements where that is better.

Each gas pair takes one of two values:

- a constant ``kij`` fitted to measured bubble pressures, for the pairs in
  ``FITTED_KIJ`` only. A pair is listed when, at temperatures left out of the
  fit, the constant was at least 10 % more accurate than PPR78;
- the PPR78 prediction of ``predictive_kij`` for every other gas pair.

In the test on papers left out of the fit, constants fitted to normal
temperatures were worse than PPR78 in the cold. So a fitted value applies from
200 K up and hands over smoothly to PPR78 between 200 K and 170 K. ``kij(T)``
and its first two temperature derivatives are continuous, as the
envelope, arclength and critical-point solvers need.

The measurements, the fit and its errors on data it had not seen are in
``docs/investigations/fitted_kij_study.md``, written by
``tools/run_fitted_kij_study.py``. Hydrocarbon pairs are not touched: they keep
the validated ``kij = 0``.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from types import MappingProxyType
from typing import Final

from pvt_phase_simulator._validation import require_positive as _require_positive
from pvt_phase_simulator.eos.mixing_rules import (
    BinaryInteractionMapping,
    TemperatureDependentInteractions,
)
from pvt_phase_simulator.eos.predictive_kij import PPR78Interactions
from pvt_phase_simulator.fluid_models import FluidMixture

#: Below the first temperature a pair takes PPR78 only; from the second up it
#: takes its fitted value only.
HANDOVER_TEMPERATURES_K: Final = (170.0, 200.0)

#: Fitted constants, by pair of component names.
FITTED_KIJ: Final[Mapping[frozenset[str], float]] = MappingProxyType(
    {
        frozenset(("Carbon dioxide", "Hydrogen sulfide")): 0.097,
        frozenset(("Carbon dioxide", "Isobutane")): 0.122,
        frozenset(("Carbon dioxide", "n-Butane")): 0.131,
        frozenset(("Nitrogen", "Hydrogen sulfide")): 0.182,
        frozenset(("Nitrogen", "Ethane")): 0.053,
        frozenset(("Nitrogen", "Propane")): 0.080,
        frozenset(("Nitrogen", "n-Butane")): 0.097,
        frozenset(("Hydrogen sulfide", "n-Butane")): 0.071,
    }
)


def fitted_weight(temperature_k: float) -> float:
    """Share of the fitted value: 0 up to 170 K, 1 from 200 K, smooth between."""

    _require_positive(temperature_k, "temperature_k")
    low, high = HANDOVER_TEMPERATURES_K
    u = min(max((temperature_k - low) / (high - low), 0.0), 1.0)
    return u**3 * (10.0 - 15.0 * u + 6.0 * u**2)


def fitted_weight_temperature_derivative(temperature_k: float) -> float:
    """Exact ``d fitted_weight / dT`` (K^-1)."""

    _require_positive(temperature_k, "temperature_k")
    low, high = HANDOVER_TEMPERATURES_K
    u = min(max((temperature_k - low) / (high - low), 0.0), 1.0)
    return 30.0 * u**2 * (1.0 - u) ** 2 / (high - low)


@dataclass(frozen=True, slots=True)
class FittedGasInteractions(TemperatureDependentInteractions):
    """Fitted ``kij`` for the listed gas pairs and PPR78 ``kij(T)`` for the rest.

    ``predicted`` supplies every pair; the pairs in ``FITTED_KIJ`` are then
    replaced. A fixed hydrocarbon ``kij`` given to ``predicted`` is kept.
    """

    predicted: PPR78Interactions

    @classmethod
    def for_mixture(
        cls,
        mixture: FluidMixture,
        fixed_interactions: tuple[tuple[str, str, float], ...] = (),
    ) -> "FittedGasInteractions":
        return cls(PPR78Interactions.for_mixture(mixture, fixed_interactions))

    def values_at(self, temperature_k: float) -> BinaryInteractionMapping:
        _require_positive(temperature_k, "temperature_k")
        return _mappings(self.predicted, float(temperature_k))[0]

    def temperature_derivatives_at(
        self, temperature_k: float
    ) -> BinaryInteractionMapping:
        _require_positive(temperature_k, "temperature_k")
        return _mappings(self.predicted, float(temperature_k))[1]


@lru_cache(maxsize=4096)
def _mappings(
    predicted: PPR78Interactions, temperature_k: float
) -> tuple[BinaryInteractionMapping, BinaryInteractionMapping]:
    values = dict(predicted.values_at(temperature_k))
    slopes = dict(predicted.temperature_derivatives_at(temperature_k))
    weight = fitted_weight(temperature_k)
    weight_slope = fitted_weight_temperature_derivative(temperature_k)
    for pair, value in values.items():
        fitted = FITTED_KIJ.get(frozenset(pair))
        if fitted is None:
            continue
        slopes[pair] = weight_slope * (fitted - value) + (1.0 - weight) * slopes[pair]
        values[pair] = weight * fitted + (1.0 - weight) * value
    return MappingProxyType(values), MappingProxyType(slopes)
