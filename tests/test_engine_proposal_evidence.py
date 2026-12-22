"""The states quoted by proposal P13 fail in the engine as the proposal says.

This pins a known limitation, not a wanted behaviour. When P13 is implemented
these states should converge and this test should be replaced by one that says so.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pvt_phase_simulator.eos.flash import calculate_two_phase_flash
from pvt_phase_simulator_ui.adapters import validate_scientific_inputs

ROOT = Path(__file__).resolve().parents[1]
STATES = (
    ((0.0, 0.0, 62.5, 0.0, 0.0, 37.5, 0.0, 0.0), 219.0, 0.3, "62.5 C3, 37.5 CO2"),
    (
        (0.0, 33.2, 14.7, 0.0, 0.0, 52.1, 0.0, 0.0),
        296.0,
        4.9,
        "33.2 C2, 14.7 C3, 52.1 CO2",
    ),
    ((25.9, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 74.1), 289.0, 10.8, "25.9 C1, 74.1 H2S"),
    ((0.0, 0.0, 0.0, 0.0, 8.9, 0.0, 0.0, 91.1), 263.0, 0.7, "8.9 n-C4, 91.1 H2S"),
)


@pytest.mark.parametrize(("feed", "temperature", "pressure", "label"), STATES)
def test_an_unstable_feed_gets_no_split(
    feed: tuple[float, ...], temperature: float, pressure: float, label: str
) -> None:
    inputs = validate_scientific_inputs(feed, temperature, pressure)
    result = calculate_two_phase_flash(
        inputs.mixture(),
        inputs.temperature_k,
        inputs.pressure_pa,
        inputs.binary_interactions(),
    )
    assert result.phase_stability.status.value == "unstable"
    assert result.convergence_status.value == "failed"
    assert "FLASH_NO_RR_ROOT" in {item.code for item in result.diagnostics}
    assert result.liquid_phase is None and result.vapor_phase is None
    row = f"| {label} | {temperature:g} | {pressure:g} |"
    text = (ROOT / "docs" / "ENGINE_CHANGE_PROPOSALS.md").read_text(encoding="utf-8")
    assert row in text
