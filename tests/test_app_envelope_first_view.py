"""The Phase Envelope page shows its curve while the slow trace is still running."""

from __future__ import annotations

from pathlib import Path

import plotly.graph_objects as go  # type: ignore[import-untyped]
import pytest
from streamlit.testing.v1 import AppTest

from pvt_phase_simulator_ui import views
from pvt_phase_simulator_ui.adapters import (
    ScientificInputs,
    validate_scientific_inputs,
)
from pvt_phase_simulator_ui.envelope_extension import (
    BUBBLE_TRACE_NAME,
    DEW_TRACE_NAME,
    ExtendedBranch,
    ExtendedEnvelope,
)
from pvt_phase_simulator_ui.units import UnitPreferences

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "src" / "pvt_phase_simulator_ui" / "pages" / "phase_envelope.py"


def _inputs() -> ScientificInputs:
    return validate_scientific_inputs((50.0, 0.0, 50.0), 300.0, 5.0)


def _short_envelope(inputs: ScientificInputs) -> object:
    settings = views.EnvelopeContinuationSettings(
        target_temperature_k=280.0, initial_temperature_step_k=5.0, maximum_points=2
    )
    return views.calculate_phase_envelope(
        inputs.mixture(), settings, settings, 270.0, 270.0
    )


def _run_page() -> AppTest:
    app = AppTest.from_file(ROOT / "streamlit_app.py", default_timeout=120).run()
    next(b for b in app.button if b.label == "RUN FLASH").click().run()
    app.switch_page(PAGE).run()
    next(b for b in app.button if b.label == "RUN PHASE ENVELOPE").click().run()
    return app


def test_the_curve_is_drawn_before_the_standard_trace_starts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order: list[str] = []
    draw = views._wide_chart

    def drawing(figure: go.Figure, *, key: str | None = None) -> None:
        order.append(str(key))
        draw(figure, key=key)

    def standard(inputs: ScientificInputs) -> object:
        order.append("standard trace")
        return _short_envelope(inputs)

    monkeypatch.setattr(views, "_wide_chart", drawing)
    monkeypatch.setattr(views, "_calculate_envelope", standard)
    app = _run_page()
    assert not app.exception
    assert order == [
        "phase_envelope_preview_chart",
        "standard trace",
        "phase_envelope_chart",
    ]
    # The first view is gone once the full results are there.
    assert views.ENVELOPE_PREVIEW_NOTE not in [item.value for item in app.caption]
    assert {"envelope", "envelope_extension", "saturation"} <= set(
        app.session_state["results"]
    )


def test_the_first_view_is_the_engine_curve_with_only_units_changed() -> None:
    inputs = _inputs()
    extension = views._calculate_extended_envelope.__wrapped__(inputs)
    figure = views._envelope_preview_figure(extension, inputs, UnitPreferences())
    assert figure is not None
    traces = {trace.name: trace for trace in figure.data}
    for name, branch in (
        (BUBBLE_TRACE_NAME, extension.bubble),
        (DEW_TRACE_NAME, extension.dew),
    ):
        assert tuple(traces[name].x) == tuple(p.temperature_k for p in branch.points)
        assert tuple(traces[name].y) == pytest.approx(
            tuple(p.pressure_pa / 1e6 for p in branch.points), rel=1e-12
        )
    point = traces[views.OPERATING_POINT_NAME]
    assert (point.x[0], point.y[0]) == pytest.approx((300.0, 5.0))


def test_no_first_view_without_a_point() -> None:
    empty = ExtendedBranch("bubble", (), None, "initialization_failed", "none", ())
    extension = ExtendedEnvelope(empty, empty)
    assert (
        views._envelope_preview_figure(extension, _inputs(), UnitPreferences()) is None
    )


def test_a_failed_standard_trace_is_still_reported_as_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(_inputs: object) -> object:
        raise RuntimeError("PRIVATE_DETAIL")

    monkeypatch.setattr(views, "_calculate_envelope", fail)
    app = _run_page()
    assert not app.exception
    assert not {"envelope", "envelope_extension"} & set(app.session_state["results"])
    assert any(views.ENVELOPE_ACTION_FAILURE in item.value for item in app.error)
    assert views.ENVELOPE_PREVIEW_NOTE not in [item.value for item in app.caption]
