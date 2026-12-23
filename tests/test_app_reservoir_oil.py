"""The Reservoir Oil page as a person uses it."""

from __future__ import annotations

import csv
import io
import logging

import pytest
from streamlit.testing.v1 import AppTest

from pvt_phase_simulator_ui import reservoir_oil_view as view
from pvt_phase_simulator_ui.app import RESERVOIR_OIL_HEADER
from pvt_phase_simulator_ui.learn import TOPICS
from tests._robustness import app_errors, assert_clean, button, go, new_app

__all__ = ["app_errors"]


def _open() -> AppTest:
    return go(new_app(), "reservoir_oil.py")


def _run(app: AppTest) -> AppTest:
    return button(app, view.ACTION_LABEL).click().run()


def _metrics(app: AppTest) -> dict[str, str]:
    return {item.label: item.value for item in app.metric}


def _text(app: AppTest) -> str:
    items = (*app.markdown, *app.caption, *app.info, *app.warning, *app.error)
    return "\n".join(item.value for item in items)


def test_nothing_is_calculated_before_the_button_is_pressed(
    app_errors: list[logging.LogRecord],
) -> None:
    app = _open()
    assert_clean(app, app_errors, "opening the page")
    assert not app.metric
    assert view.RESULT_KEY not in app.session_state
    assert "No result yet" in _text(app)
    # The table of errors is there before any result.
    assert "Error, no tuning" in app.dataframe[0].value.columns


def test_the_published_oil_and_the_learn_exercises(
    app_errors: list[logging.LogRecord],
) -> None:
    app = _run(_open())
    assert_clean(app, app_errors, "matched")
    first, second = TOPICS["reservoir_oil"].exercises
    report = app.session_state[view.RESULT_KEY]
    assert "The bubble point was matched, not predicted" in _text(app)
    assert _metrics(app)["Bo there"] == "1.698"
    assert "1.698 in the differential test" in first
    train = report.separators[1]
    assert f"only {train.oil_volume_factors[0]:.3f} with a separator at 7.9 bar" in (
        first.replace("  ", " ")
    )
    matched = report.bubble.pressure_pa / 1e5

    _run(app.toggle(key="oil_match").set_value(False).run())
    assert_clean(app, app_errors, "not matched")
    report = app.session_state[view.RESULT_KEY]
    alone = report.bubble.pressure_pa / 1e5
    assert f"falls from {matched:.1f} to {alone:.1f} bar" in second
    assert f"{100 * (1 - alone / matched):.1f} % below" in second
    assert "prediction without tuning" in _text(app)
    assert report.methane_heavy_kij == 0.0


def test_a_changed_input_marks_the_result_as_old() -> None:
    app = _run(_open())
    app.slider(key="oil_groups").set_value(6).run()
    assert "The inputs changed" in _text(app)
    assert app.session_state[view.RESULT_KEY].case.groups == 12
    _run(app)
    assert "The inputs changed" not in _text(app)
    assert app.session_state[view.RESULT_KEY].case.groups == 6


def test_my_own_oil_without_a_measured_bubble_point_is_predicted(
    app_errors: list[logging.LogRecord],
) -> None:
    app = _open()
    app.selectbox(key="oil_choice").set_value(view.OWN_OIL).run()
    assert app.toggle(key="oil_match").disabled
    _run(app)
    assert_clean(app, app_errors, "own oil")
    report = app.session_state[view.RESULT_KEY]
    assert report.methane_heavy_kij == 0.0
    assert "prediction without tuning" in _text(app)
    app.number_input(key="oil_bubble_bar").set_value(175.0).run()
    assert not app.toggle(key="oil_match").disabled
    _run(app)
    report = app.session_state[view.RESULT_KEY]
    assert report.bubble.pressure_pa == pytest.approx(175e5, rel=1e-6)


@pytest.mark.parametrize(
    ("changes", "reason"),
    (
        ({"oil_C1": 20.0}, "add up to 83.53 mol %"),
        ({"oil_bubble_bar": 900.0}, "One kij cannot reproduce this bubble point"),
        (
            {
                **{f"oil_{name}": 0.0 for name in ("CO2", "N2", "iC4", "nC4")},
                **{f"oil_{name}": 0.0 for name in ("iC5", "nC5", "C6")},
                "oil_C1": 85.0,
                "oil_C2": 7.0,
                "oil_C3": 4.0,
                "oil_plus": 4.0,
                "oil_plus_mass": 150.0,
                "oil_plus_density": 0.79,
                "oil_temperature_c": 130.0,
            },
            "gas condensate",
        ),
    ),
)
def test_an_oil_that_cannot_be_calculated_shows_the_reason_and_no_result(
    changes: dict[str, float], reason: str, app_errors: list[logging.LogRecord]
) -> None:
    app = _run(_open())
    assert view.RESULT_KEY in app.session_state
    app.selectbox(key="oil_choice").set_value(view.OWN_OIL).run()
    for key, value in changes.items():
        app.number_input(key=key).set_value(value)
    _run(app.run())
    assert_clean(app, app_errors, reason)
    assert reason in _text(app)
    assert not app.metric
    assert view.RESULT_KEY not in app.session_state


def test_an_unexpected_failure_is_reported_without_details(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(_: object) -> None:
        raise KeyError("secret detail")

    app = _open()
    monkeypatch.setattr(view, "calculate_report", broken)
    _run(app)
    assert view.OIL_ACTION_FAILURE in _text(app)
    assert "secret detail" not in _text(app)


def test_inputs_and_results_survive_a_visit_to_another_page() -> None:
    app = _open()
    app.selectbox(key="oil_choice").set_value("book_oil_b").run()
    _run(app)
    before = _metrics(app)
    go(app, "overview.py")
    go(app, "reservoir_oil.py")
    assert app.selectbox(key="oil_choice").value == "book_oil_b"
    assert _metrics(app) == before
    assert "The inputs changed" not in _text(app)


def test_the_page_does_not_touch_the_sidebar_case() -> None:
    app = _open()
    submitted = app.session_state["submitted_inputs"]
    _run(app)
    assert app.session_state["submitted_inputs"] == submitted
    assert app.session_state["results"] == {}


def test_the_line_under_the_title_describes_this_page() -> None:
    """The other pages say \"kij = 0\", which is not true of the oil."""

    app = _open()
    captions = [item.value for item in app.caption]
    assert RESERVOIR_OIL_HEADER in captions
    assert not any("verified components - kij" in text for text in captions)
    go(app, "overview.py")
    captions = [item.value for item in app.caption]
    assert RESERVOIR_OIL_HEADER not in captions
    assert any("verified components - kij = 0" in text for text in captions)


def test_units_follow_the_sidebar() -> None:
    app = _run(_open())
    assert _metrics(app)["Bubble point"] == "18.17 MPa"
    app.segmented_control(key="pressure_unit").set_value("psi").run()
    assert _metrics(app)["Bubble point"] == "2635 psi"


def test_the_saved_file_holds_the_numbers_on_the_page() -> None:
    app = _run(_open())
    report = app.session_state[view.RESULT_KEY]
    rows = list(csv.DictReader(io.StringIO(view.report_csv(report).decode("utf-8"))))
    volumes = [
        float(row["value"])
        for row in rows
        if (row["test"], row["quantity"]) == ("differential", "oil_volume_factor")
    ]
    assert volumes == [row.oil_volume_factor for row in report.liberation.rows]
    matched = next(row for row in rows if row["quantity"] == "bubble_point_matched")
    assert matched["value"] == "True"
