"""The thirteen oils the reservoir-oil method had not seen, and what quotes them."""

from __future__ import annotations

from math import fsum
from pathlib import Path
from statistics import fmean

import pytest

from pvt_phase_simulator_oil.characterization import DEFINED_COMPONENTS
from pvt_phase_simulator_oil.reference_oils import reference_oils
from pvt_phase_simulator_ui import reservoir_oil_view as view
from tools import run_reservoir_oil_study as three
from tools import run_thirteen_oils_study as study

ROOT = Path(__file__).resolve().parents[1]
ROWS = study.read(ROOT / study.RESULTS)
OILS = study.thirteen_oils()
DATA = study.printed_data()


def _text(name: str) -> str:
    return " ".join((ROOT / name).read_text(encoding="utf-8").split())


GUIDE = _text("docs/RESERVOIR_OIL.md")


def _kij(name: str) -> dict[str, float]:
    return {
        row["mode"]: float(row["methane_heavy_kij"])
        for row in ROWS
        if row["oil"] == name
    }


@pytest.mark.parametrize("name", OILS)
def test_every_row_is_reproduced(name: str) -> None:
    kij = _kij(name)
    assert study.needed_kij(name) == pytest.approx(kij[study.MATCHED], abs=2e-6)
    fresh = study.compare(name, kij)
    committed = [row for row in ROWS if row["oil"] == name]
    assert len(fresh) == len(committed) > 0
    for new, old in zip(fresh, committed, strict=True):
        for column in set(study.COLUMNS) - {"calculated"}:
            assert new[column] == old[column]
        # The kij is stored with six decimals, the answers with six digits.
        assert float(new["calculated"]) == pytest.approx(
            float(old["calculated"]), rel=2e-5
        )


def test_the_shared_kij_never_come_from_the_oil_itself() -> None:
    earlier = three.matched_kij(study.GROUPS)
    needed = {name: _kij(name)[study.MATCHED] for name in OILS}
    known = {**earlier, **needed}
    assert len(known) == 16
    for name in OILS:
        kij = _kij(name)
        others = [value for other, value in known.items() if other != name]
        assert kij[study.UNTUNED] == 0.0
        assert kij[study.THREE_OILS] == pytest.approx(fmean(earlier.values()), abs=1e-6)
        assert kij[study.OTHERS] == pytest.approx(fmean(others), abs=2e-6)


def test_no_measured_value_is_left_out() -> None:
    for name, oil in OILS.items():
        rows = [
            row
            for row in ROWS
            if row["oil"] == name
            and row["mode"] == study.MATCHED
            and not row["quantity"].endswith("_steps")
        ]
        first = oil.expansions[0]
        measured = len(oil.expansions)
        measured += sum(p != first.bubble_pressure_bar for p, _ in first.rows)
        for step in oil.liberation:
            measured += 1 + (step.oil_volume != 1.0)
            measured += step.gas_z_factor is not None
            # After the last step no gas is left to compare.
            measured += (
                step.gas_given_off is not None and step is not oil.liberation[-1]
            )
        assert len(rows) == measured, name


def test_the_report_is_rendered_from_the_committed_rows() -> None:
    assert (ROOT / study.REPORT).read_text(encoding="utf-8") == study.render(ROWS)


# The data -----------------------------------------------------------------------


def test_the_corrected_compositions_add_up() -> None:
    """As printed, two of the thirteen do not add up to 100 %."""

    printed = {
        name: fsum(oil["light"].values()) + fsum(cut[1] for cut in oil["cuts"])
        for name, oil in DATA["oils"].items()
    }
    assert {name for name, total in printed.items() if abs(total - 100.0) > 0.05} == {
        "F6",
        "F13",
    }
    assert printed["F6"] == pytest.approx(70.0, abs=0.01)
    assert printed["F13"] == pytest.approx(90.0, abs=0.01)
    for name, oil in study.corrected_compositions(DATA).items():
        total = fsum(oil["light"].values()) + fsum(v[0] for v in oil["cuts"].values())
        assert total == pytest.approx(100.0, abs=0.05), name


def test_only_the_listed_values_differ_from_the_printed_ones() -> None:
    changed = set()
    for name, oil in study.corrected_compositions(DATA).items():
        printed = DATA["oils"][name]
        changed |= {
            (name, label)
            for label, value in oil["light"].items()
            if value != printed["light"][label]
        }
        changed |= {
            (name, str(cut[0]))
            for cut in printed["cuts"]
            if oil["cuts"][cut[0]] != cut[1:]
        }
    listed = {(item["oil"], item["place"][1]) for item in DATA["corrections"]}
    missing = DATA["not_printed"]
    listed |= {(missing["oil"], str(number)) for number in missing["cuts"]}
    assert changed == listed
    assert all(item["reason"] for item in DATA["corrections"])


def test_the_exchanged_oil_makes_sense_only_after_the_correction() -> None:
    """F11 with 47 % ethane would boil far below its measured pressure."""

    row = next(row for row in ROWS if row["oil"] == "F11")
    assert abs(three.percent_error(row)) < 6.0
    oil = OILS["F11"]
    light = dict(oil.analysis.light)
    light["C1"], light["C2"] = light["C2"], light["C1"]
    printed = study.OilAnalysis(light, oil.analysis.plus, oil.analysis.cuts)
    test = oil.expansions[0]
    pressure = (
        study.OilModel(study.describe_oil(printed, study.GROUPS))
        .bubble_point(test.temperature_k)
        .pressure_pa
    )
    assert pressure / study.BAR < 0.5 * test.bubble_pressure_bar


def test_pressures_and_volumes_run_the_right_way() -> None:
    for oil in OILS.values():
        assert set(oil.analysis.light) <= set(DEFINED_COMPONENTS)
        for test in oil.expansions:
            assert (test.bubble_pressure_bar, 1.0) in test.rows
            pressures = [p for p, _ in test.rows]
            volumes = [v for _, v in test.rows]
            assert pressures == sorted(set(pressures), reverse=True)
            assert volumes == sorted(volumes)
        gas = [
            step.gas_given_off
            for step in oil.liberation
            if step.gas_given_off is not None
        ]
        assert gas == sorted(gas)


# What the documents say ----------------------------------------------------------


def _sizes(mode: str) -> tuple[float, float, float]:
    errors = list(study.bubble_errors(ROWS, mode).values())
    assert len(errors) == 13
    return (
        round(fmean(abs(e) for e in errors), 1),
        round(fmean(errors), 1),
        round(max(errors, key=abs), 1),
    )


def test_the_guide_quotes_the_bubble_points() -> None:
    size, bias, worst = _sizes(study.UNTUNED)
    assert (size, bias, worst) == (6.0, -5.7, -13.5)
    assert (
        f"{size} % average error, {-bias} % too low on average, {-worst} % at worst"
        in GUIDE
    )
    shared, _, shared_worst = _sizes(study.THREE_OILS)
    assert f"{shared} % average error, {shared_worst} % at worst" in GUIDE
    assert f"their error only falls from {size} to {shared} %" in GUIDE
    needed = [_kij(name)[study.MATCHED] for name in OILS]
    assert f"need values from {min(needed):.3f} to {max(needed):.3f}" in GUIDE

    earlier = three.select(
        three.read(ROOT / three.RESULTS),
        groups=study.GROUPS,
        mode=three.PUBLISHED,
        quantity=study.BUBBLE,
    )
    errors = list(study.bubble_errors(ROWS, study.UNTUNED).values())
    errors += [three.percent_error(row) for row in earlier]
    low = sum(error < 0.0 for error in errors)
    assert f"on {low} of the {len(errors)} oils" in GUIDE


@pytest.mark.parametrize(
    ("quantity", "label"),
    (
        ("relative_volume_below", "Volume below the bubble point, matched"),
        ("oil_density_kg_m3", "Oil density, matched"),
        (study.GAS, "Rs, differential test, matched"),
    ),
)
def test_the_guide_quotes_the_laboratory_tests(quantity: str, label: str) -> None:
    values = study.average_errors(ROWS, study.MATCHED, quantity).values()
    assert f"| {label} | {min(values):.1f} to {max(values):.1f} % |" in GUIDE


def test_the_guide_quotes_the_weak_points() -> None:
    cold = sorted(
        three.percent_error(row)
        for row in ROWS
        if row["mode"] == study.MATCHED
        and row["quantity"] == study.BUBBLE
        and float(row["temperature_k"]) < 310.0
    )
    assert len(cold) == 2
    assert f"come out {-cold[1]:.0f} and {-cold[0]:.0f} % too low" in GUIDE
    gas = [
        three.percent_error(
            max(
                (
                    row
                    for row in ROWS
                    if (row["oil"], row["mode"], row["quantity"])
                    == (name, study.MATCHED, study.GAS)
                ),
                key=lambda row: float(row["measured"]),
            )
        )
        for name in study.average_errors(ROWS, study.MATCHED, study.GAS)
    ]
    assert f"between {-min(gas):.1f} % too low and {max(gas):.1f} % too high" in GUIDE
    analyses = [oil.analysis for oil in OILS.values()]
    analyses += [oil.analysis for oil in reference_oils().values()]
    assert len(analyses) == 16
    for label in ("CO2", "H2S"):
        largest = 100.0 * max(item.light.get(label, 0.0) for item in analyses)
        assert f"{label} (at most {largest:.1f} %)" in GUIDE


def test_the_other_documents_and_the_page_quote_the_study() -> None:
    size, _, worst = _sizes(study.UNTUNED)
    readme = _text("README.md")
    assert f"bubble point has an average error of {size} %" in readme
    for quantity, words in (
        ("relative_volume_below", "volumes below it are within"),
        ("oil_density_kg_m3", "densities within"),
    ):
        values = study.average_errors(ROWS, study.MATCHED, quantity).values()
        assert f"{words} {max(values):.1f} %" in readme
    assert f"average error of {size} % in the untuned bubble point" in _text(
        "docs/STATE_OF_OPENPHASE.md"
    )
    assert f"expect an error of about {size:.0f} %" in _text("docs/USER_GUIDE.md")
    assert f"its average error is {size:.0f} %" in view.UNTUNED_NOTE
    assert f"at worst it is {-worst} % too low" in view.UNTUNED_NOTE
