"""The reservoir-oil package: published tables, the engine, and physical laws."""

from __future__ import annotations

from dataclasses import replace
from itertools import pairwise
from math import fsum

import numpy as np
import pytest

from pvt_phase_simulator.eos.flash import calculate_two_phase_flash
from pvt_phase_simulator.eos.mixing_rules import (
    calculate_peng_robinson_mixture_parameters,
)
from pvt_phase_simulator.eos.mixture_fugacity import (
    calculate_mixture_fugacity_coefficients,
)
from pvt_phase_simulator.fluid_models import Component, FluidMixture, MixtureComponent
from pvt_phase_simulator_oil import equilibrium
from pvt_phase_simulator_oil.characterization import (
    CarbonCut,
    OilAnalysis,
    OilComponent,
    OilInputError,
    PlusFraction,
    analysis_from_percent,
    carbon_cuts,
    describe_oil,
    group_cuts,
    interaction_coefficient,
    split_plus_fraction,
)
from pvt_phase_simulator_oil.equilibrium import (
    OilCalculationError,
    OilModel,
    match_methane_heavy_kij,
)
from pvt_phase_simulator_oil.lab_tests import (
    CUBIC_FEET_PER_BARREL,
    FIELD_STANDARD,
    METRIC_STANDARD,
    api_gravity,
    constant_composition_expansion,
    differential_liberation,
    separator_test,
)
from pvt_phase_simulator_oil.reference_oils import reference_oils

OILS = reference_oils()

#: Tables 7.5 and 7.11: mol %, Tc °C, Pc bar, acentric factor, shift cm³/mol.
BOOK_GROUPS = {
    "book_oil_a": {
        "C7-C13": (19.33, 318.8, 24.38, 0.447, 15.18),
        "C14-C26": (8.64, 482.5, 16.10, 0.834, 27.16),
        "C27-C80": (3.98, 776.1, 12.50, 1.120, -24.73),
    },
    "book_oil_b": {
        "C7-C10": (14.44, 303.5, 25.05, 0.416, 10.96),
        "C11-C17": (9.23, 407.9, 18.53, 0.648, 25.15),
        "C18-C31": (5.23, 546.3, 14.71, 0.986, 21.45),
        "C32-C80": (2.66, 826.4, 12.26, 1.103, -47.07),
    },
}


# The C7+ description -------------------------------------------------------------


@pytest.mark.parametrize("name", BOOK_GROUPS)
def test_the_heavy_groups_are_those_of_the_book(name: str) -> None:
    """Largest difference: 0.14 °C in Tc.

    Half a unit in the last printed digit of the book's molar masses already moves
    these critical temperatures by 0.3 to 0.7 °C, so closer agreement cannot be
    asked of the printed inputs.
    """

    expected = BOOK_GROUPS[name]
    heavy = [
        item
        for item in describe_oil(OILS[name].analysis, len(expected))
        if item.is_heavy
    ]
    assert [item.label for item in heavy] == list(expected)
    for item in heavy:
        amount, tc, pc, omega, shift = expected[item.label]
        assert 100.0 * item.mole_fraction == pytest.approx(amount, abs=0.006)
        assert item.critical_temperature_k - 273.15 == pytest.approx(tc, abs=0.15)
        assert item.critical_pressure_pa / 1e5 == pytest.approx(pc, abs=0.006)
        assert item.acentric_factor == pytest.approx(omega, abs=0.0006)
        assert item.volume_shift_m3_mol * 1e6 == pytest.approx(shift, abs=0.05)


@pytest.mark.parametrize("name", OILS)
def test_the_split_keeps_the_measured_amount_mass_and_density(name: str) -> None:
    plus = OILS[name].analysis.plus
    cuts = [
        cut
        for cut in carbon_cuts(OILS[name].analysis)
        if cut.carbon_number >= plus.first_carbon_number
    ]
    amount = fsum(cut.mole_fraction for cut in cuts)
    mass = fsum(cut.mole_fraction * cut.molar_mass_g_mol for cut in cuts)
    volume = fsum(
        cut.mole_fraction * cut.molar_mass_g_mol / cut.density_g_cm3 for cut in cuts
    )
    assert amount == pytest.approx(plus.mole_fraction, rel=1e-12)
    assert mass / amount == pytest.approx(plus.molar_mass_g_mol, rel=1e-10)
    assert mass / volume == pytest.approx(plus.density_g_cm3, rel=1e-10)
    assert all(a.density_g_cm3 < b.density_g_cm3 for a, b in pairwise(cuts))


@pytest.mark.parametrize("groups", (1, 3, 7, 12))
def test_grouping_loses_nothing(groups: int) -> None:
    cuts = carbon_cuts(OILS["core_lab"].analysis)
    lumped = group_cuts(cuts, groups)
    assert len(lumped) == groups
    for total, parts in (
        (
            fsum(cut.mole_fraction for cut in cuts),
            fsum(item.mole_fraction for item in lumped),
        ),
        (
            fsum(cut.mole_fraction * cut.molar_mass_g_mol for cut in cuts),
            fsum(item.mole_fraction * item.molar_mass_g_mol for item in lumped),
        ),
    ):
        assert parts == pytest.approx(total, rel=1e-12)


@pytest.mark.parametrize("name", OILS)
def test_corrected_heavy_liquids_have_the_measured_density(name: str) -> None:
    """At 15 °C and 1 atm each heavy group alone has its measured density."""

    cuts = carbon_cuts(OILS[name].analysis)
    for item in group_cuts(cuts, 12):
        model = OilModel([replace(item, mole_fraction=1.0)])
        state = model.phase(np.array([1.0]), 288.15, 101325.0, liquid=True)
        first, last = (
            int(part.removeprefix("C")) for part in (item.label.split("-") * 2)[:2]
        )
        inside = [cut for cut in cuts if first <= cut.carbon_number <= last]
        mass = fsum(cut.mole_fraction * cut.molar_mass_g_mol for cut in inside)
        volume = fsum(
            cut.mole_fraction * cut.molar_mass_g_mol / cut.density_g_cm3
            for cut in inside
        )
        assert state.density_kg_m3 == pytest.approx(1e3 * mass / volume, rel=1e-9)


@pytest.mark.parametrize(
    ("light", "plus", "mass", "density", "message"),
    (
        ({"C1": 50.0}, 40.0, 220.0, 0.85, "add up to 90.00"),
        ({"C1": 60.0}, 40.0, 2000.0, 0.85, "molar mass of C7"),
        ({"C1": 60.0}, 40.0, 80.0, 0.85, "molar mass of C7"),
        ({"C1": 60.0}, 40.0, 220.0, 1.6, "Densities must be"),
        ({"C2": 60.0}, 40.0, 220.0, 0.85, "needs some methane"),
        ({"C1": 100.0}, 0.0, 220.0, 0.85, "needs some C7"),
        ({"C1": 60.0, "He": 1.0}, 39.0, 220.0, 0.85, "Unknown component: He"),
        ({"C1": 70.0, "C2": -10.0}, 40.0, 220.0, 0.85, "zero or more"),
        ({"C1": float("nan")}, 40.0, 220.0, 0.85, "add up to"),
    ),
)
def test_an_impossible_analysis_is_refused(
    light: dict[str, float], plus: float, mass: float, density: float, message: str
) -> None:
    with pytest.raises(OilInputError, match=message):
        describe_oil(analysis_from_percent(light, plus, mass, density))


def test_a_plus_lighter_than_the_cut_before_it_is_refused() -> None:
    with pytest.raises(OilInputError, match="does not fit"):
        split_plus_fraction(PlusFraction(20, 0.05, 400.0, 0.80), 0.85)


def test_measured_cuts_must_be_complete() -> None:
    cut = CarbonCut(8, 0.1, 107.0, 0.75)
    with pytest.raises(OilInputError, match="from C7 to the plus"):
        OilAnalysis({"C1": 0.5}, PlusFraction(9, 0.4, 250.0, 0.87), (cut,))


# Against the validated engine --------------------------------------------------------


def _engine_mixture(
    components: tuple[OilComponent, ...], x: np.ndarray
) -> FluidMixture:
    total = fsum(x)
    return FluidMixture(
        tuple(
            MixtureComponent(
                Component(
                    name=item.label,
                    critical_temperature_k=item.critical_temperature_k,
                    critical_pressure_pa=item.critical_pressure_pa,
                    acentric_factor=item.acentric_factor,
                ),
                float(value) / total,
            )
            for item, value in zip(components, x, strict=True)
        )
    )


def _engine_kij(model: OilModel) -> dict[tuple[str, str], float]:
    return {
        (a.label, b.label): interaction_coefficient(a, b, model.methane_heavy_kij)
        for a in model.components
        for b in model.components
        if a.label != b.label
    }


def _engine_log_phi(
    model: OilModel, x: np.ndarray, temperature: float, pressure: float, z: float
) -> np.ndarray:
    kij = _engine_kij(model)
    parameters = calculate_peng_robinson_mixture_parameters(
        _engine_mixture(model.components, x), temperature, pressure, kij
    )
    return np.array(
        [
            item.log_fugacity_coefficient
            for item in calculate_mixture_fugacity_coefficients(parameters, z, kij)
        ]
    )


@pytest.mark.parametrize("name", OILS)
@pytest.mark.parametrize("kij", (0.0, 0.035))
def test_the_engine_finds_equal_fugacities_at_the_bubble_point(
    name: str, kij: float
) -> None:
    """ln(x φ) of oil and first gas, both from the engine, agree for everything."""

    oil = OILS[name]
    model = OilModel(describe_oil(oil.analysis), kij)
    point = model.bubble_point(oil.temperature_k)
    logs = [
        np.log(state.composition)
        + _engine_log_phi(
            model,
            state.composition,
            oil.temperature_k,
            point.pressure_pa,
            state.compressibility_factor,
        )
        for state in (point.liquid, point.gas)
    ]
    assert np.max(np.abs(logs[0] - logs[1])) < 1e-8


def test_the_engine_gives_the_same_flash() -> None:
    """A short oil, because the engine needs very long for a full one."""

    light = {"CO2": 1.0, "C1": 45.0, "C3": 14.0}
    model = OilModel(describe_oil(analysis_from_percent(light, 40.0, 210.0, 0.845), 2))
    for temperature, pressure in ((360.0, 1.0e7), (300.0, 2.0e6)):
        ours = model.flash(model.composition, temperature, pressure)
        engine = calculate_two_phase_flash(
            _engine_mixture(model.components, model.composition),
            temperature,
            pressure,
            _engine_kij(model),
        )
        assert engine.vapor_fraction == pytest.approx(ours.gas_fraction, abs=1e-8)
        assert engine.liquid_phase is not None and engine.vapor_phase is not None
        assert ours.gas is not None
        assert engine.liquid_phase.composition == pytest.approx(
            tuple(ours.liquid.composition), abs=1e-8
        )
        assert engine.vapor_phase.composition == pytest.approx(
            tuple(ours.gas.composition), abs=1e-8
        )


# Physical laws -----------------------------------------------------------------------


@pytest.mark.parametrize("name", OILS)
def test_the_oil_splits_just_below_the_bubble_point_and_not_above(name: str) -> None:
    oil = OILS[name]
    model = OilModel(describe_oil(oil.analysis))
    point = model.bubble_point(oil.temperature_k)
    feed, pressure = model.composition, point.pressure_pa
    assert model.flash(feed, oil.temperature_k, pressure * 1.0001).gas is None
    below = model.flash(feed, oil.temperature_k, pressure * 0.9999)
    assert below.gas is not None
    assert 0.0 < below.gas_fraction < 1e-3
    assert below.gas.composition == pytest.approx(point.gas.composition, abs=1e-3)


def test_the_liquid_can_have_the_larger_z_factor() -> None:
    """Why phases are told apart by mass density and not by Z."""

    oil = OILS["book_oil_b"]
    model = OilModel(describe_oil(oil.analysis, 4))
    point = model.bubble_point(oil.temperature_k)
    assert point.liquid.compressibility_factor > point.gas.compressibility_factor
    assert point.liquid.density_kg_m3 > 3.0 * point.gas.density_kg_m3


def test_a_flash_keeps_every_component() -> None:
    oil = OILS["core_lab"]
    model = OilModel(describe_oil(oil.analysis))
    state = model.flash(model.composition, oil.temperature_k, 1.0e7)
    assert state.gas is not None
    total = (
        1.0 - state.gas_fraction
    ) * state.liquid.composition + state.gas_fraction * state.gas.composition
    assert total == pytest.approx(model.composition, rel=1e-9)


def test_the_expansion_starts_at_one_and_grows() -> None:
    oil = OILS["core_lab"]
    model = OilModel(describe_oil(oil.analysis))
    bubble = model.bubble_point(oil.temperature_k).pressure_pa
    point, rows = constant_composition_expansion(
        model, oil.temperature_k, [bubble * factor for factor in (0.3, 0.8, 1, 1.5, 2)]
    )
    assert point.pressure_pa == bubble
    volumes = [row.relative_volume for row in rows]
    assert volumes == sorted(volumes)
    assert volumes[2] == pytest.approx(1.0, abs=1e-12)
    assert [row.liquid_volume_fraction == 1.0 for row in rows] == [True] * 3 + [
        False
    ] * 2
    assert all(row.y_function is None for row in rows[:3])
    assert all(row.y_function and row.y_function > 0.0 for row in rows[3:])


@pytest.mark.parametrize("final_steps", (1, 5))
def test_the_differential_test_keeps_the_mass(final_steps: int) -> None:
    """Oil at the bubble point = residual oil + all the gas taken away."""

    oil = OILS["book_oil_a"]
    model = OilModel(describe_oil(oil.analysis))
    result = differential_liberation(
        model,
        oil.temperature_k,
        [step.pressure_pa for step in oil.liberation],
        oil.standard,
        final_steps,
    )
    rows = [row for row in result.rows if row.pressure_pa <= result.bubble_pressure_pa]
    start = rows[0].oil_volume_factor * rows[0].oil_density_kg_m3
    gas = 0.0
    for before, after in pairwise(rows):
        assert after.gas_gravity is not None
        released = before.solution_gas_ratio - after.solution_gas_ratio
        molar_mass = after.gas_gravity * 28.964e-3
        gas += released / oil.standard.gas_molar_volume_m3 * molar_mass
    assert start == pytest.approx(result.residual_oil_density_kg_m3 + gas, rel=1e-9)
    assert rows[-1].solution_gas_ratio == pytest.approx(0.0, abs=1e-9)
    for values in (
        [row.oil_volume_factor for row in rows],
        [row.solution_gas_ratio for row in rows],
    ):
        assert values == sorted(values, reverse=True)
    densities = [row.oil_density_kg_m3 for row in rows]
    assert densities == sorted(densities)


def test_gas_volume_factor_and_z_agree() -> None:
    oil = OILS["core_lab"]
    result = differential_liberation(
        OilModel(describe_oil(oil.analysis)),
        oil.temperature_k,
        [step.pressure_pa for step in oil.liberation],
        oil.standard,
    )
    checked = 0
    for row in result.rows:
        if row.gas_z_factor is None or row.gas_volume_factor is None:
            continue
        expected = (
            row.gas_z_factor
            * (oil.temperature_k / oil.standard.temperature_k)
            * (oil.standard.pressure_pa / row.pressure_pa)
        )
        assert row.gas_volume_factor == pytest.approx(expected, rel=1e-12)
        checked += 1
    assert checked >= 10


def test_a_separator_train_down_to_the_tank() -> None:
    oil = OILS["book_oil_b"]
    model = OilModel(describe_oil(oil.analysis))
    train = separator_test(model, oil.temperature_k, oil.separators[0].stages)
    factors = train.oil_volume_factors
    assert len(factors) == len(train.gas_oil_ratios) + 1
    assert factors == tuple(sorted(factors, reverse=True))
    assert min(factors) >= 1.0
    assert all(ratio > 0.0 for ratio in train.gas_oil_ratios)
    # One stage straight to the tank frees more gas than a train does.
    single = separator_test(model, oil.temperature_k, [(288.15, 101325.0)])
    assert single.total_gas_oil_ratio > train.total_gas_oil_ratio


def test_units_of_the_reports() -> None:
    assert api_gravity(999.016) == pytest.approx(10.0)
    assert CUBIC_FEET_PER_BARREL == pytest.approx(5.614583, abs=1e-6)
    assert METRIC_STANDARD.gas_molar_volume_m3 == pytest.approx(0.0236449, rel=1e-5)
    # 1 lb mol of ideal gas at 14.65 psia and 60 °F: 380.7 standard cubic feet.
    cubic_feet = FIELD_STANDARD.gas_molar_volume_m3 * 453.59237 / 0.3048**3
    assert cubic_feet == pytest.approx(380.7, abs=0.1)


# Matching and honest failures -------------------------------------------------


@pytest.mark.parametrize("name", OILS)
def test_matching_reproduces_the_measured_bubble_point(name: str) -> None:
    oil = OILS[name]
    components = describe_oil(oil.analysis)
    kij = match_methane_heavy_kij(components, oil.temperature_k, oil.bubble_pressure_pa)
    point = OilModel(components, kij).bubble_point(oil.temperature_k)
    assert point.pressure_pa == pytest.approx(oil.bubble_pressure_pa, rel=1e-6)
    assert 0.0 < kij < 0.05


def test_an_unreachable_bubble_point_is_refused_with_the_range() -> None:
    oil = OILS["core_lab"]
    with pytest.raises(OilCalculationError, match="it only reaches"):
        match_methane_heavy_kij(describe_oil(oil.analysis), oil.temperature_k, 9.0e7)


def test_a_gas_condensate_is_refused() -> None:
    light = {"C1": 80.0, "C2": 8.0, "C3": 5.0, "nC4": 2.0}
    model = OilModel(describe_oil(analysis_from_percent(light, 5.0, 150.0, 0.79)))
    with pytest.raises(OilCalculationError, match="gas condensate"):
        model.bubble_point(400.0)


def test_a_dead_oil_has_no_bubble_point_in_range() -> None:
    light = {"C1": 0.01, "C6": 9.99}
    model = OilModel(describe_oil(analysis_from_percent(light, 90.0, 300.0, 0.88)))
    with pytest.raises(OilCalculationError, match="stays one phase down to 1 bar"):
        model.bubble_point(300.0)


def test_a_stability_check_that_does_not_converge_is_not_called_stable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    oil = OILS["core_lab"]
    model = OilModel(describe_oil(oil.analysis))
    monkeypatch.setattr(equilibrium, "_ITERATION_LIMIT", 3)
    with pytest.raises(
        OilCalculationError, match="stability check .* did not converge"
    ):
        model.flash(model.composition, oil.temperature_k, 1.0e7)


def test_changing_the_temperature_changes_the_attraction() -> None:
    """The kept attraction matrix belongs to one temperature."""

    model = OilModel(describe_oil(OILS["core_lab"].analysis))
    first = model.bubble_point(350.0).pressure_pa
    second = model.bubble_point(400.0).pressure_pa
    assert first != second
    assert model.bubble_point(350.0).pressure_pa == first
