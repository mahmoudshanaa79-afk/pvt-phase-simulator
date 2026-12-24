"""Published laboratory reports used to check the oil calculations.

The numbers were typed from the books named in each record; nothing in them is
fitted or corrected. ``expansion_left_out`` lists a printed value that cannot be
right, with the reason.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from typing import Any

from pvt_phase_simulator_oil.characterization import (
    CarbonCut,
    OilAnalysis,
    PlusFraction,
)
from pvt_phase_simulator_oil.lab_tests import (
    CUBIC_FEET_PER_BARREL,
    FIELD_STANDARD,
    METRIC_STANDARD,
    PSI_PA,
    WATER_DENSITY_60F_KG_M3,
    StandardConditions,
)

_GAUGE_PSI = 14.65


@dataclass(frozen=True, slots=True)
class MeasuredLiberation:
    pressure_pa: float
    oil_volume_factor: float
    solution_gas_ratio: float
    oil_density_kg_m3: float
    gas_z_factor: float | None
    gas_volume_factor: float | None
    gas_gravity: float | None


@dataclass(frozen=True, slots=True)
class MeasuredSeparator:
    """``oil_volume_factors`` starts with the saturated reservoir oil."""

    stages: tuple[tuple[float, float], ...]
    oil_volume_factors: tuple[float, ...]
    gas_oil_ratios: tuple[float, ...]
    total_gas_oil_ratio: float
    tank_oil_density_kg_m3: float | None


@dataclass(frozen=True, slots=True)
class ReferenceOil:
    """One published report in SI units; gas ratios are m³/m³."""

    identifier: str
    name: str
    source: str
    temperature_k: float
    bubble_pressure_pa: float
    analysis: OilAnalysis
    standard: StandardConditions
    expansion: tuple[tuple[float, float], ...]
    liberation: tuple[MeasuredLiberation, ...]
    residual_oil_density_kg_m3: float | None
    separators: tuple[MeasuredSeparator, ...]


def _density_from_api(api: float) -> float:
    return 141.5 / (api + 131.5) * WATER_DENSITY_60F_KG_M3


def _analysis(record: Mapping[str, Any]) -> OilAnalysis:
    light: Mapping[str, float] = record["light_mol_percent"]
    cuts: Sequence[Sequence[float]] = record["cuts"]
    first, amount, mass, density = record["plus"]
    total = sum(light.values()) + sum(cut[1] for cut in cuts) + amount
    return OilAnalysis(
        {label: value / total for label, value in light.items()},
        PlusFraction(int(first), amount / total, mass, density),
        tuple(CarbonCut(int(n), z / total, m, d) for n, z, m, d in cuts),
    )


def _oil(record: Mapping[str, Any]) -> ReferenceOil:
    field = "temperature_f" in record

    def pressure(value: float) -> float:
        # The last metric step is printed as 1.0 bar: atmospheric pressure.
        if field:
            return (value + _GAUGE_PSI) * PSI_PA
        return max(value, 1.01325) * 1.0e5

    def temperature(value: float) -> float:
        return (value + 459.67) / 1.8 if field else value + 273.15

    ratio = CUBIC_FEET_PER_BARREL if field else 1.0
    separators = []
    for item in record["separators"]:
        api = item.get("api")
        separators.append(
            MeasuredSeparator(
                tuple((temperature(t), pressure(p)) for t, p in item["stages"]),
                (item["oil_volume_factor"], *item.get("stage_volume_factors", ())),
                tuple(value / ratio for value in item["gas_oil_ratios"]),
                item["total_gas_oil_ratio"] / ratio,
                None if api is None else _density_from_api(api),
            )
        )
    residual = record.get("residual_oil_density_g_cm3")
    api = record.get("residual_oil_api")
    return ReferenceOil(
        record["id"],
        record["name"],
        record["source"],
        temperature(record["temperature_f"] if field else record["temperature_c"]),
        pressure(
            record["bubble_pressure_psig"] if field else record["bubble_pressure_bar"]
        ),
        _analysis(record["analysis"]),
        FIELD_STANDARD if field else METRIC_STANDARD,
        tuple((pressure(p), v) for p, v in record["expansion"]),
        tuple(
            MeasuredLiberation(pressure(p), bo, rs / ratio, rho * 1.0e3, z, bg, gravity)
            for p, bo, rs, rho, z, bg, gravity in record["liberation"]
        ),
        _density_from_api(api)
        if api is not None
        else (residual * 1.0e3 if residual is not None else None),
        tuple(separators),
    )


@cache
def reference_oils() -> Mapping[str, ReferenceOil]:
    """The published oils by identifier."""

    path = files("pvt_phase_simulator_oil").joinpath("data/reference_oils.json")
    records = json.loads(path.read_text(encoding="utf-8"))["oils"]
    return {record["id"]: _oil(record) for record in records}
