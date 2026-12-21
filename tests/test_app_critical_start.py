"""The app's automatic starting points for the critical-point solver."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

from pvt_phase_simulator.eos.critical_point import (
    CriticalPointStatus,
    solve_mixture_critical_point,
)
from pvt_phase_simulator.experimental_validation import COMPONENT_OBJECTS
from pvt_phase_simulator.fluid_models import FluidMixture, MixtureComponent
from pvt_phase_simulator_ui import critical_start
from pvt_phase_simulator_ui.critical_start import find_critical_point
from tools import run_coolprop_verification as verification

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "src" / "pvt_phase_simulator_ui" / "pages"


def _mixture(**fractions: float) -> FluidMixture:
    return FluidMixture(
        tuple(
            MixtureComponent(COMPONENT_OBJECTS[name], value)
            for name, value in fractions.items()
        )
    )


def test_the_settings_are_the_measured_ones() -> None:
    """The verification report's envelope-start counts describe the app too."""

    assert critical_start.BRANCHES == verification.ENVELOPE_BRANCHES
    assert critical_start.START_FRACTIONS == verification.ENVELOPE_START_FRACTIONS
    assert critical_start.TRACE_SETTINGS == verification.ENVELOPE_TRACE


@pytest.mark.parametrize(
    "case_id",
    (
        "crit:ethane+propane@0.1",  # the second start converges
        "crit:isobutane+n_butane@0.5",  # no start converges
    ),
)
def test_the_app_reproduces_the_verification_rows(case_id: str) -> None:
    path = ROOT / verification.RESULTS_FILE
    with path.open(encoding="utf-8", newline="") as stream:
        (row,) = [
            r
            for r in csv.DictReader(stream)
            if r["case_id"] == case_id and r["start"] == "envelope"
        ]
    case = next(c for c in verification.read_cases(ROOT) if c.case_id == case_id)
    kay_t, kay_p = verification.kay_start(case)
    search = find_critical_point(verification.mixture(case), kay_t, kay_p)
    enveloped = [
        a for a in search.attempts if a.start != critical_start.SUBMITTED_STATE
    ]
    committed = [part.split(":", 1)[1] for part in row["attempts"].split(";")]
    assert [f"{a.trace_outcome}->{a.solver_status}" for a in enveloped] == committed
    if row["engine_status"] == "converged":
        assert search.result.temperature_k == pytest.approx(
            float(row["engine_temperature_k"]), rel=1e-9
        )
        assert search.result.pressure_pa == pytest.approx(
            float(row["engine_pressure_pa"]), rel=1e-9
        )
    else:
        assert search.result.status is not CriticalPointStatus.CONVERGED


def test_it_finds_the_audited_point_from_a_state_the_solver_cannot_start_from() -> None:
    mixture = _mixture(methane=0.5, propane=0.5)
    alone = solve_mixture_critical_point(mixture, 250.0, 5.0e6)
    assert alone.status is not CriticalPointStatus.CONVERGED
    search = find_critical_point(mixture, 250.0, 5.0e6)
    assert search.result.status is CriticalPointStatus.CONVERGED
    assert search.result.initialization_source == critical_start.ENVELOPE_SOURCE
    assert search.result.temperature_k == pytest.approx(321.5829183194, abs=1e-4)
    assert search.result.pressure_pa == pytest.approx(8.53444323606381e6, rel=1e-6)


def _reject(*_args: Any, **_kwargs: Any) -> Any:
    raise ValueError("start rejected for the test")


def test_when_every_trace_fails_the_submitted_state_decides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The last start is the old behaviour, and the failed starts stay visible."""

    monkeypatch.setattr(critical_start, "trace_pseudo_arclength_branch", _reject)
    mixture = _mixture(methane=0.5, propane=0.5)
    for temperature, pressure in ((321.58, 8.534e6), (250.0, 5.0e6)):
        search = find_critical_point(mixture, temperature, pressure)
        assert search.result == solve_mixture_critical_point(
            mixture,
            temperature,
            pressure,
            initialization_source=critical_start.SUBMITTED_SOURCE,
        )
        assert len(search.attempts) == 7
        for attempt in search.attempts[:-1]:
            assert attempt.solver_status is None
            assert attempt.reason == "start rejected for the test"
        assert search.attempts[-1].start == critical_start.SUBMITTED_STATE


def test_a_pure_component_is_not_traced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(critical_start, "trace_pseudo_arclength_branch", _reject)
    search = find_critical_point(_mixture(methane=1.0, propane=0.0), 190.0, 4.6e6)
    assert search.result.status is CriticalPointStatus.INSUFFICIENT_ACTIVE_COMPONENTS
    assert [a.start for a in search.attempts] == [critical_start.SUBMITTED_STATE]


def test_the_page_certifies_the_default_mixture_and_lists_the_starts() -> None:
    app = AppTest.from_file(ROOT / "streamlit_app.py", default_timeout=600).run()
    next(b for b in app.button if b.label == "RUN FLASH").click().run()
    app.switch_page(PAGES / "critical_point.py").run()
    next(b for b in app.button if b.label == "RUN CRITICAL SOLVER").click().run()
    assert not app.exception
    assert "CERTIFIED CRITICAL POINT" in [item.value for item in app.success]
    attempts = app.session_state["results"]["critical_attempts"]
    tables = [f.value for f in app.dataframe if "Trace ended" in f.value.columns]
    assert len(tables) == 1 and len(tables[0]) == len(attempts)
    assert list(tables[0]["Start"]) == [attempt.start for attempt in attempts]
