"""GERG-2008 through CoolProp: right answers, honest refusals, and the app page."""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from pvt_phase_simulator.component_database import get_component
from pvt_phase_simulator.eos.fitted_kij import FittedGasInteractions
from pvt_phase_simulator.eos.saturation_pressure import (
    SaturationKind,
    SaturationStatus,
    calculate_saturation_pressure,
)
from pvt_phase_simulator.fluid_models import FluidMixture, MixtureComponent
from pvt_phase_simulator_ui import adapters, case_files, reference_view
from pvt_phase_simulator_ui.learn import TOPICS

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "src" / "pvt_phase_simulator_ui" / "pages" / "second_model.py"

if not reference_view.reference_model_available():
    pytest.skip("CoolProp needs Python 3.12", allow_module_level=True)

from pvt_phase_simulator_ui import reference_model  # noqa: E402
from pvt_phase_simulator_ui.reference_model import (  # noqa: E402
    EQUILIBRIUM_TOLERANCE,
    FLUID_NAMES,
    ReferenceBoundary,
    ReferenceStatus,
    calculate_reference_boundary,
)


def mixture(**fractions: float) -> FluidMixture:
    return FluidMixture(
        tuple(MixtureComponent(get_component(n), x) for n, x in fractions.items())
    )


def test_every_component_of_the_app_has_a_coolprop_name() -> None:
    assert set(FLUID_NAMES) == set(adapters.ALL_COMPONENT_NAMES)


def test_coolprop_is_the_pinned_version() -> None:
    import CoolProp

    assert CoolProp.__version__ == "6.6.0"
    assert '"coolprop==6.6.0 ;' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("name", "critical_pressure_pa"),
    (("methane", 4.5992e6), ("carbon_dioxide", 7.3773e6)),
)
def test_a_pure_component_boils_at_one_pressure_below_its_critical_one(
    name: str, critical_pressure_pa: float
) -> None:
    component = get_component(name)
    temperature = 0.9 * component.critical_temperature_k
    pure = FluidMixture((MixtureComponent(component, 1.0),))
    bubble, dew = (
        calculate_reference_boundary(pure, temperature, kind) for kind in SaturationKind
    )
    assert bubble.pressure_pa is not None and dew.pressure_pa is not None
    assert bubble.pressure_pa == pytest.approx(dew.pressure_pa, rel=1e-9)
    # The definition of the acentric factor fixes the scale: at Tr = 0.7 the
    # reduced pressure is 10**(-1 - omega).
    at_07 = calculate_reference_boundary(
        pure, 0.7 * component.critical_temperature_k, SaturationKind.BUBBLE_POINT
    )
    if name == "methane":  # CO2 is solid at Tr = 0.7
        assert at_07.pressure_pa is not None
        assert at_07.pressure_pa / critical_pressure_pa == pytest.approx(
            10.0 ** (-1.0 - component.acentric_factor), rel=0.01
        )
    assert bubble.pressure_pa < critical_pressure_pa


NATURAL_GAS = mixture(
    methane=0.7, ethane=0.1, propane=0.1, carbon_dioxide=0.05, nitrogen=0.05
)


def both(
    fluid: FluidMixture, temperature: float, kind: SaturationKind
) -> ReferenceBoundary:
    """GERG-2008 as the page runs it: started from the engine's answer."""

    ours = calculate_saturation_pressure(
        fluid,
        temperature,
        kind,
        binary_interactions=FittedGasInteractions.for_mixture(fluid),
    )
    return calculate_reference_boundary(fluid, temperature, kind, ours)


@pytest.mark.parametrize("kind", tuple(SaturationKind))
def test_a_converged_answer_is_an_equilibrium(kind: SaturationKind) -> None:
    result = both(NATURAL_GAS, 230.0, kind)
    assert result.status is ReferenceStatus.CONVERGED
    # The engine reports this bubble pressure as inconclusive, so GERG-2008 has no
    # start from it.
    assert result.reason.startswith(
        reference_model.FROM_COLD
        if kind is SaturationKind.BUBBLE_POINT
        else reference_model.FROM_PENG_ROBINSON
    )
    assert result.equilibrium_residual is not None
    assert result.equilibrium_residual <= EQUILIBRIUM_TOLERANCE
    assert result.incipient_composition is not None
    assert sum(result.incipient_composition) == pytest.approx(1.0, abs=1e-9)
    light = result.incipient_composition[0]
    assert light > 0.7 if kind is SaturationKind.BUBBLE_POINT else light < 0.7


def coolprop(
    fluid: FluidMixture, temperature: float, kind: SaturationKind
) -> reference_model._Phases:
    """The answer of CoolProp's own search, unchecked."""

    return reference_model._coolprop_search(
        tuple(FLUID_NAMES[item.component.name] for item in fluid.components),
        tuple(item.mole_fraction for item in fluid.components),
        temperature,
        kind,
    )


@pytest.mark.parametrize("methane", (0.2, 0.4))
@pytest.mark.parametrize("kind", tuple(SaturationKind))
def test_all_three_searches_find_the_same_pressure(
    methane: float, kind: SaturationKind
) -> None:
    fluid = mixture(methane=methane, propane=1.0 - methane)
    expected = coolprop(fluid, 250.0, kind).pressure_pa
    cold = calculate_reference_boundary(fluid, 250.0, kind)
    started = both(fluid, 250.0, kind)
    assert cold.reason.startswith(reference_model.FROM_COLD)
    assert started.reason.startswith(reference_model.FROM_PENG_ROBINSON)
    assert cold.pressure_pa == pytest.approx(expected, rel=1e-6)
    assert started.pressure_pa == pytest.approx(expected, rel=1e-6)


def test_the_real_boundary_is_found_close_to_a_critical_point() -> None:
    """Pozo de Fernandez et al. (1989): 7.067 MPa, vapour 0.714, at 357.8 K.

    CoolProp's own search returned 6.07 MPa here, with the liquid again as vapour.
    """

    fluid = mixture(carbon_dioxide=0.493, n_butane=0.507)
    kind = SaturationKind.BUBBLE_POINT
    for found in (
        both(fluid, 357.8, kind),
        calculate_reference_boundary(fluid, 357.8, kind),
    ):
        assert found.pressure_pa == pytest.approx(7.067e6, rel=0.01)
        assert found.incipient_composition is not None
        assert found.incipient_composition[0] == pytest.approx(0.714, abs=0.01)


def test_a_false_boundary_inside_the_two_phase_region_is_refused() -> None:
    """Two phases with equal fugacities are not enough: 4.4 MPa is not 7.4 MPa.

    The false answer is one that CoolProp's own search returned.
    """

    feed = (0.186, 0.197, 0.053, 0.564)
    fluid = FluidMixture(
        tuple(
            MixtureComponent(get_component(name), x)
            for name, x in zip(
                ("carbon_dioxide", "methane", "nitrogen", "propane"), feed, strict=True
            )
        )
    )
    names = tuple(FLUID_NAMES[item.component.name] for item in fluid.components)
    components = tuple(item.component for item in fluid.components)
    kind = SaturationKind.BUBBLE_POINT
    false = reference_model._Phases(
        4414269.525624973,
        feed,
        (
            0.19473034689320504,
            0.2106204409509737,
            0.05622061343876742,
            0.5384285987170538,
        ),
        10949.315121815898,
        7142.988138727636,
    )
    residual = reference_model._equilibrium_residual(names, 293.0, false)
    assert residual <= EQUILIBRIUM_TOLERANCE
    assert reference_model._splits_another_way(names, components, 293.0, kind, false)
    result = calculate_reference_boundary(fluid, 293.0, kind)
    assert result.pressure_pa == pytest.approx(7.4137e6, rel=1e-4)


def test_an_unstable_mixture_is_reported_as_such(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reference_model, "_splits_another_way", lambda *_: True)
    result = both(NATURAL_GAS, 230.0, SaturationKind.DEW_POINT)
    assert result.status is ReferenceStatus.NOT_CERTIFIED
    assert result.pressure_pa is None
    assert "would form another phase" in result.reason


def test_the_lower_of_two_dew_pressures_is_reported() -> None:
    """Peng-Robinson finds two here, so the engine gives no single answer."""

    fluid, kind = mixture(methane=0.9, propane=0.1), SaturationKind.DEW_POINT
    ours = calculate_saturation_pressure(fluid, 245.0, kind)
    assert ours.status is SaturationStatus.INCONCLUSIVE
    roots = [d for d in ours.diagnostics if d.code == "MULTIPLE_SATURATION_ROOTS"]
    assert roots
    result = both(fluid, 245.0, kind)
    assert result.pressure_pa == pytest.approx(2.463e6, rel=1e-3)


def test_an_upper_dew_pressure_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reference_model, "_is_upper_dew", lambda *_: True)
    result = both(NATURAL_GAS, 230.0, SaturationKind.DEW_POINT)
    assert result.status is ReferenceStatus.NOT_CERTIFIED
    assert result.pressure_pa is None
    assert "upper dew pressure" in result.reason


def test_a_state_outside_the_range_of_the_model_has_no_answer() -> None:
    fluid = mixture(methane=0.5, propane=0.5)
    hot = calculate_reference_boundary(fluid, 451.0, SaturationKind.DEW_POINT)
    assert hot.pressure_pa is None
    assert "90 to 450 K" in hot.reason
    # Kalra et al. (1976) measured 4.8 MPa. The equations have a boundary only at
    # 96 MPa, far above the pressures they were made for.
    dense = calculate_reference_boundary(
        mixture(nitrogen=0.9858, hydrogen_sulfide=0.0142),
        200.15,
        SaturationKind.DEW_POINT,
    )
    assert dense.pressure_pa is None
    assert "35 MPa" in dense.reason


def test_an_absent_component_changes_nothing() -> None:
    with_zero = mixture(methane=0.6, ethane=0.0, propane=0.4)
    without = mixture(methane=0.6, propane=0.4)
    for kind in SaturationKind:
        assert calculate_reference_boundary(
            with_zero, 250.0, kind
        ) == calculate_reference_boundary(without, 250.0, kind)


def test_a_state_above_every_boundary_has_no_answer_and_a_reason() -> None:
    hot = mixture(methane=0.9, ethane=0.1)
    for kind in SaturationKind:
        result = calculate_reference_boundary(hot, 400.0, kind)
        assert result.status is not ReferenceStatus.CONVERGED
        assert result.pressure_pa is None and result.incipient_composition is None
        assert result.reason


def test_an_answer_out_of_equilibrium_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reference_model, "_equilibrium_residual", lambda *_: 0.02)
    result = calculate_reference_boundary(
        mixture(methane=0.6, propane=0.4), 250.0, SaturationKind.BUBBLE_POINT
    )
    assert result.status is ReferenceStatus.NOT_CERTIFIED
    assert result.pressure_pa is None
    assert "largest mismatch 2 %" in result.reason


# --- the page -------------------------------------------------------------------


def _app(composition: tuple[float, ...] | None = None) -> AppTest:
    app = AppTest.from_file(ROOT / "streamlit_app.py", default_timeout=180).run()
    if composition is not None:
        for key, value in zip(case_files.COMPOSITION_KEYS, composition, strict=True):
            app.number_input(key=key).set_value(value)
    return app


def _press(app: AppTest, label: str) -> AppTest:
    return next(item for item in app.button if item.label == label).click().run()


def test_the_page_waits_for_a_submitted_case() -> None:
    app = _app().switch_page(PAGE).run()
    assert not app.exception
    button = next(b for b in app.button if b.label == reference_view.ACTION_LABEL)
    assert button.disabled
    assert app.session_state["results"] == {}


@pytest.mark.parametrize(
    ("composition", "solved"),
    ((None, True), ((80.0, 5.0, 2.0, 0.0, 0.0, 8.0, 2.0, 3.0), False)),
    ids=("two-phase", "above the highest dew temperature"),
)
def test_the_page_shows_both_models_and_their_difference(
    composition: tuple[float, ...] | None, solved: bool
) -> None:
    app = _press(_app(composition), "RUN FLASH")
    app.switch_page(PAGE).run()
    _press(app, reference_view.ACTION_LABEL)
    assert not app.exception and not app.error
    comparison = app.session_state["results"][reference_view.RESULT_NAME]
    metrics = [(item.label, item.value) for item in app.metric]
    assert [label for label, _ in metrics] == [
        "Peng–Robinson",
        "GERG-2008",
        "GERG-2008 is",
    ] * 2
    for number, (ours, reference) in enumerate(
        zip(comparison.peng_robinson, comparison.gerg, strict=True)
    ):
        values = [value for _, value in metrics[3 * number : 3 * number + 3]]
        for value, pressure in zip(
            values, (ours.pressure_pa, reference.pressure_pa), strict=False
        ):
            assert (value == "No answer") is (pressure is None)
        assert (values[2] == "–") is ("No answer" in values[:2])
        if reference.pressure_pa is None:
            assert any(reference.reason in item.value for item in app.caption)
        assert (reference.pressure_pa is not None) is solved
        assert (ours.pressure_pa is not None) is solved


def test_a_changed_input_marks_the_comparison_stale() -> None:
    app = _press(_app(), "RUN FLASH")
    app.switch_page(PAGE).run()
    _press(app, reference_view.ACTION_LABEL)
    app.number_input(key="temperature_value").set_value(305.0)
    _press(app, "RUN FLASH")
    assert any("Stale result" in item.value for item in app.warning)


def test_an_unexpected_failure_is_shown_and_leaves_no_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _press(_app(), "RUN FLASH")
    app.switch_page(PAGE).run()

    def broken(*_: object) -> None:
        raise RuntimeError("deliberate")

    monkeypatch.setattr(reference_view, "calculate_comparison", broken)
    _press(app, reference_view.ACTION_LABEL)
    assert not app.exception
    assert any(
        reference_view.REFERENCE_ACTION_FAILURE in item.value for item in app.error
    )
    assert reference_view.RESULT_NAME not in app.session_state["results"]


def test_without_coolprop_the_page_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reference_view, "reference_model_available", lambda: False)
    app = _app().switch_page(PAGE).run()
    assert not app.exception
    assert reference_view.REFERENCE_UNAVAILABLE in [item.value for item in app.warning]
    assert reference_view.ACTION_LABEL not in [item.label for item in app.button]


def test_no_other_module_needs_coolprop() -> None:
    package = ROOT / "src"
    users = [
        path.name
        for path in package.rglob("*.py")
        if "import CoolProp" in path.read_text(encoding="utf-8")
    ]
    assert users == ["reference_model.py"]


def test_the_learn_exercise_quotes_both_models() -> None:
    fluid = mixture(methane=0.5, propane=0.5)
    text = " ".join(TOPICS["second_model"].exercises)
    for temperature, kind, quoted in (
        (300.0, SaturationKind.BUBBLE_POINT, ("8.869 MPa", "2.3 % above")),
        (300.0, SaturationKind.DEW_POINT, ("2.453 MPa", "4.5 % above")),
        (250.0, SaturationKind.BUBBLE_POINT, ("still differ by 2.3 %",)),
        (250.0, SaturationKind.DEW_POINT, ("only 1.2 %",)),
    ):
        ours = calculate_saturation_pressure(fluid, temperature, kind).pressure_pa
        reference = both(fluid, temperature, kind).pressure_pa
        assert ours is not None and reference is not None
        found = f"{reference / 1e6:.3f} MPa", f"{100 * (reference / ours - 1):.1f} %"
        for item in quoted:
            assert item in text
            assert any(value in item for value in found), (item, found)
