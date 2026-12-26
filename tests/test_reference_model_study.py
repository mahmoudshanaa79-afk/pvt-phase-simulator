"""The model comparison and the page's accuracy table follow from the data."""

from __future__ import annotations

from pathlib import Path

import pytest

from pvt_phase_simulator_ui import reference_view
from tools.run_gas_study import read

if not reference_view.reference_model_available():
    pytest.skip("CoolProp needs Python 3.12", allow_module_level=True)

from tools import run_reference_model_study as study  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ROWS = read(ROOT / study.RESULTS)
STATES = study.states(ROOT)


def test_there_is_one_row_per_state() -> None:
    assert [(row["point_id"], row["group"], row["measured_kpa"]) for row in ROWS] == [
        (state.point_id, state.group, state.measured_kpa) for state in STATES
    ]


def test_bubble_pressures_are_those_of_the_other_committed_studies() -> None:
    for state, row in zip(STATES, ROWS, strict=True):
        if state.peng_robinson is not None:
            assert state.peng_robinson == (
                row["peng_robinson_status"],
                row["peng_robinson_kpa"],
            )


def test_a_pressure_is_given_exactly_when_converged() -> None:
    for row in ROWS:
        for model in ("peng_robinson", "gerg"):
            assert bool(row[f"{model}_kpa"]) is (row[f"{model}_status"] == "converged")


@pytest.mark.parametrize("number", range(0, len(STATES), len(STATES) // 24))
def test_a_sample_of_states_is_reproduced(number: int) -> None:
    """GERG-2008 pressure to 1e-5: CoolProp's builds differ in rounding."""

    state, row = STATES[number], ROWS[number]
    solved = study.solve(state)
    for column in ("peng_robinson_status", "peng_robinson_kpa", "gerg_status"):
        assert solved[column] == row[column], state.point_id
    if row["gerg_kpa"]:
        assert float(solved["gerg_kpa"]) == pytest.approx(
            float(row["gerg_kpa"]), rel=1e-5
        )


def test_the_report_is_rendered_from_the_committed_file() -> None:
    report = (ROOT / study.REPORT).read_text(encoding="utf-8")
    assert report == study.render(ROWS)


def test_the_page_quotes_the_study() -> None:
    summaries = study.summaries(ROWS)
    assert set(reference_view.ACCURACY) == set(summaries)
    for name, row in reference_view.ACCURACY.items():
        summary = summaries[name]
        assert row.peng_robinson == round(summary.peng_robinson[0], 1)
        assert row.gerg == round(summary.gerg[0], 1)
        assert (row.peng_robinson_unsolved, row.gerg_unsolved) == summary.unsolved
        assert row.states == summary.states


def test_the_summary_sentence_is_true() -> None:
    assert "clearly so for methane + n-butane" in reference_view.ACCURACY_SUMMARY
    for name, s in study.summaries(ROWS).items():
        assert (s.gerg[0] < s.peng_robinson[0]) is (name == "two"), name
        assert (s.unsolved[1] < s.unsolved[0]) is name.endswith("dew"), name
    butane = study.by_system(ROWS)["Methane + n-Butane"]
    assert butane.gerg[0] > 2.0 * butane.peng_robinson[0]
