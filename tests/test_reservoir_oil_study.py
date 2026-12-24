"""The committed comparison with laboratory reports, and everything quoting it."""

from __future__ import annotations

from pathlib import Path

import pytest

from pvt_phase_simulator_oil import characterization
from pvt_phase_simulator_oil.characterization import describe_oil
from pvt_phase_simulator_oil.equilibrium import OilModel
from pvt_phase_simulator_oil.reference_oils import reference_oils
from pvt_phase_simulator_ui import reservoir_oil_view as view
from tools import run_reservoir_oil_study as study

ROOT = Path(__file__).resolve().parents[1]
ROWS = study.read(ROOT / study.RESULTS)
OILS = reference_oils()
README = (ROOT / "README.md").read_text(encoding="utf-8")
GUIDE = (ROOT / "docs" / "RESERVOIR_OIL.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("mode", (study.PUBLISHED, study.MATCHED))
@pytest.mark.parametrize("groups", study.GROUPS)
@pytest.mark.parametrize("name", OILS)
def test_every_row_is_reproduced(name: str, groups: int, mode: str) -> None:
    fresh = study.compare(OILS[name], groups, mode)
    committed = study.select(ROWS, oil=name, groups=groups, mode=mode)
    assert len(fresh) == len(committed) > 0
    for new, old in zip(fresh, committed, strict=True):
        for column in ("oil", "groups", "mode", "test", "quantity", "measured"):
            assert new[column] == old[column]
        # Six digits are stored, and the last one may round either way.
        assert float(new["calculated"]) == pytest.approx(
            float(old["calculated"]), rel=2e-5
        )


def test_no_measured_value_is_left_out_of_the_matched_comparison() -> None:
    """Every typed laboratory number is compared, not only the good ones."""

    for name, oil in OILS.items():
        rows = study.select(ROWS, oil=name, groups=12, mode=study.MATCHED)
        measured = 1 + sum(
            abs(pressure / oil.bubble_pressure_pa - 1.0) > 1e-9
            for pressure, _ in oil.expansion
        )
        measured += oil.residual_oil_density_kg_m3 is not None
        for step in oil.liberation:
            measured += 2 + (step.solution_gas_ratio > 0.0)
            measured += sum(
                value is not None
                for value in (
                    step.gas_z_factor,
                    step.gas_volume_factor,
                    step.gas_gravity,
                )
            )
        for item in oil.separators:
            measured += 2 + (item.tank_oil_density_kg_m3 is not None)
        assert len(rows) == measured, name


def test_the_report_is_rendered_from_the_committed_rows() -> None:
    assert (ROOT / study.REPORT).read_text(encoding="utf-8") == study.render(ROWS)


def _range(test: str, quantity: str, mode: str) -> tuple[int, tuple[float, float]]:
    averages = [
        round(study.summarize(rows).average, 1)
        for name in OILS
        if (
            rows := study.select(
                ROWS, oil=name, groups=12, mode=mode, test=test, quantity=quantity
            )
        )
    ]
    return len(averages), (min(averages), max(averages))


def test_the_page_quotes_the_study() -> None:
    for (test, quantity), row in view.ACCURACY.items():
        count, published = _range(test, quantity, study.PUBLISHED)
        assert (row.oils, row.published) == (count, published), quantity
        if row.matched is not None:
            assert row.matched == _range(test, quantity, study.MATCHED)[1], quantity


def test_the_page_says_which_way_the_errors_go() -> None:
    bubble = study.select(
        ROWS, groups=12, mode=study.PUBLISHED, quantity="bubble_pressure_bar"
    )
    assert len(bubble) == 3
    errors = [study.percent_error(row) for row in bubble]
    assert all(-10.5 < error < -7.5 for error in errors)
    assert "too low, by 8 to 10 %" in view.UNTUNED_NOTE
    gas = study.select(ROWS, groups=12, quantity="solution_gas_ratio")
    assert min(study.percent_error(row) for row in gas) > 0.0
    assert "always too high here" in view.ACCURACY_NOTE


def test_three_groups_come_closer_only_in_the_differential_test() -> None:
    """What the page and the guide say about choosing fewer groups."""

    def average(name: str, groups: int, test: str, quantity: str) -> float:
        rows = study.select(
            ROWS,
            oil=name,
            groups=groups,
            mode=study.MATCHED,
            test=test,
            quantity=quantity,
        )
        return study.summarize(rows).average

    for name in ("core_lab", "book_oil_a"):
        for quantity in ("oil_volume_factor", "solution_gas_ratio"):
            assert average(name, 3, "liberation", quantity) < average(
                name, 12, "liberation", quantity
            )
    for name in ("core_lab", "book_oil_b"):
        for quantity in (
            "separator_oil_volume_factor",
            "separator_total_gas_oil_ratio",
        ):
            assert average(name, 3, "separator", quantity) > average(
                name, 12, "separator", quantity
            )


def test_the_core_laboratories_report_disagrees_with_itself() -> None:
    """Denser oil that lost more gas cannot have the smaller molar mass."""

    oil = OILS["core_lab"]
    step = study.saturated_step(oil)
    assert oil.residual_oil_density_kg_m3 is not None
    residual = study.remaining_oil_molar_mass(
        oil,
        step.oil_volume_factor,
        step.solution_gas_ratio,
        oil.residual_oil_density_kg_m3,
    )
    for item in oil.separators:
        assert item.tank_oil_density_kg_m3 is not None
        tank = study.remaining_oil_molar_mass(
            oil,
            item.oil_volume_factors[0],
            item.total_gas_oil_ratio,
            item.tank_oil_density_kg_m3,
        )
        assert item.tank_oil_density_kg_m3 < oil.residual_oil_density_kg_m3
        assert tank > residual


def test_twelve_groups_are_almost_the_ungrouped_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(characterization, "MAXIMUM_GROUPS", 80)
    for oil in OILS.values():
        cuts = characterization.carbon_cuts(oil.analysis)
        grouped, separate = (
            OilModel(describe_oil(oil.analysis, groups))
            .bubble_point(oil.temperature_k)
            .pressure_pa
            for groups in (12, len(cuts))
        )
        assert abs(grouped / separate - 1.0) < 0.003
    assert "within 0.3 % of using every carbon number" in " ".join(GUIDE.split())


def test_the_faculty_summary_quotes_the_study() -> None:
    text = " ".join(
        (ROOT / "docs" / "STATE_OF_OPENPHASE.md").read_text(encoding="utf-8").split()
    )
    bubble = view.ACCURACY[("bubble", "bubble_pressure_bar")].published
    below = view.ACCURACY[("expansion", "relative_volume_below")].matched
    density = view.ACCURACY[("liberation", "oil_density_kg_m3")].matched
    gas = view.ACCURACY[("liberation", "solution_gas_ratio")].matched
    assert below is not None and density is not None and gas is not None
    assert f"bubble point is {bubble[0]} to {bubble[1]} % too low" in text
    assert f"below the bubble point are within {below[1]} %" in text
    assert f"densities within {density[1]} % on average" in text
    assert f"differential test is {gas[0]} to {gas[1]} % too high" in text


def test_the_other_oil_is_predicted_with_the_kij_of_the_rest() -> None:
    errors = [error for _, error in study.left_out_errors(12).values()]
    assert max(abs(error) for error in errors) < 2.0
    assert "bubble point is within 2 % of the measured one" in " ".join(GUIDE.split())


@pytest.mark.parametrize(
    ("test", "quantity"),
    (
        ("bubble", "bubble_pressure_bar"),
        ("expansion", "relative_volume_below"),
        ("liberation", "oil_density_kg_m3"),
        ("liberation", "oil_volume_factor"),
        ("liberation", "solution_gas_ratio"),
        ("separator", "separator_oil_volume_factor"),
        ("separator", "separator_total_gas_oil_ratio"),
    ),
)
def test_the_readme_and_the_guide_quote_the_same_numbers(
    test: str, quantity: str
) -> None:
    row = view.ACCURACY[(test, quantity)]
    line = (
        f"| {row.label} | {view._range(row.published)} | {view._range(row.matched)} |"
    )
    assert line in GUIDE
    assert line in README
