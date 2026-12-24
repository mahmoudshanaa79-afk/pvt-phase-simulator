"""A flash whose ordinary start fails is restarted from the stability result (P13).

The restart runs only after the failure ``FLASH_NO_RR_ROOT``. Its split must pass
every convergence test and a check for a more stable third phase; otherwise the
failure stays a failure.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from pvt_phase_simulator.eos import flash as flash_module
from pvt_phase_simulator.eos.flash import (
    FLASH_NO_RR_ROOT,
    FLASH_SPLIT_NOT_STABLE,
    STABILITY_RESTART_USED,
    TwoPhaseFlashResult,
    calculate_two_phase_flash,
    flash_iteration_satisfies_convergence,
    flash_split_is_stable,
    stability_restart_k_values,
)
from pvt_phase_simulator_ui.adapters import validate_scientific_inputs
from tools import run_flash_restart_study as study

ROOT = Path(__file__).resolve().parents[1]
ROWS = study.read(ROOT / study.RESULTS)
#: The examples of the proposal: feed, temperature, pressure, label, split.
EXAMPLES = (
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
#: Its first split is not stable: 77.6 % methane, 22.4 % H2S at 170 K.
THIRD_PHASE = ((77.6, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 22.4), 170.0, 2.64)


def _flash(
    feed: tuple[float, ...], temperature: float, pressure: float
) -> TwoPhaseFlashResult:
    inputs = validate_scientific_inputs(feed, temperature, pressure)
    return calculate_two_phase_flash(
        inputs.mixture(),
        inputs.temperature_k,
        inputs.pressure_pa,
        inputs.binary_interactions(),
    )


def _codes(result: TwoPhaseFlashResult) -> set[str]:
    return {item.code for item in result.diagnostics}


@pytest.mark.parametrize(("feed", "temperature", "pressure", "label"), EXAMPLES)
def test_the_examples_of_the_proposal_now_split(
    feed: tuple[float, ...], temperature: float, pressure: float, label: str
) -> None:
    result = _flash(feed, temperature, pressure)
    assert result.convergence_status.value == "converged"
    assert STABILITY_RESTART_USED in _codes(result)
    assert FLASH_NO_RR_ROOT not in _codes(result)
    assert flash_iteration_satisfies_convergence(result.iteration_history[-1])
    assert result.initial_k_values in stability_restart_k_values(result.phase_stability)
    row = f"| {label} | {temperature:g} | {pressure:g} | {result.vapor_fraction:.4f} |"
    text = (ROOT / "docs" / "ENGINE_CHANGE_PROPOSALS.md").read_text(encoding="utf-8")
    assert row in text


def test_a_split_with_a_more_stable_third_phase_is_not_reported() -> None:
    result = _flash(*THIRD_PHASE)
    assert result.convergence_status.value == "failed"
    assert {FLASH_NO_RR_ROOT, FLASH_SPLIT_NOT_STABLE} <= _codes(result)
    assert STABILITY_RESTART_USED not in _codes(result)
    assert result.liquid_phase is None and result.vapor_phase is None
    assert result.failure_reason is not None
    assert "Rachford-Rice root" in result.failure_reason


def test_an_error_during_a_restart_leaves_the_first_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*_: object, **__: object) -> bool:
        raise ValueError("synthetic")

    monkeypatch.setattr(flash_module, "flash_split_is_stable", broken)
    result = _flash(*EXAMPLES[0][:3])
    assert result.convergence_status.value == "failed"
    assert FLASH_NO_RR_ROOT in _codes(result)
    assert STABILITY_RESTART_USED not in _codes(result)


def test_an_ordinary_split_is_neither_restarted_nor_relabelled() -> None:
    result = _flash((50.0, 0.0, 50.0, 0.0, 0.0, 0.0, 0.0, 0.0), 300.0, 5.0)
    assert result.convergence_status.value == "converged"
    assert not {STABILITY_RESTART_USED, FLASH_SPLIT_NOT_STABLE} & _codes(result)
    assert flash_split_is_stable(result)


def test_the_stability_check_needs_a_split() -> None:
    with pytest.raises(ValueError, match="liquid and a vapor phase"):
        flash_split_is_stable(_flash(*THIRD_PHASE))


def test_the_study_covers_the_sampled_states() -> None:
    states = [state for seed in study.SEEDS for state in study.sample(seed)]
    assert [
        (row["feed_mol_percent"], row["temperature_k"], row["pressure_mpa"])
        for row in ROWS
    ] == [
        (" ".join(f"{value:g}" for value in feed), f"{t:g}", f"{p:g}")
        for feed, t, p in states
    ]


def _sample() -> list[dict[str, str]]:
    """Every sixth restarted state and some of every other outcome."""

    chosen = [row for row in ROWS if row["outcome"] == "split after a restart"][::6]
    for outcome, step in (("no answer", 4), ("split", 120), ("single phase", 500)):
        chosen += [row for row in ROWS if row["outcome"] == outcome][::step]
    return chosen


@pytest.mark.parametrize(
    "row",
    _sample(),
    ids=lambda row: f"{row['temperature_k']}K-{row['pressure_mpa']}MPa",
)
def test_a_sample_of_the_study_is_reproduced(row: dict[str, str]) -> None:
    feed = tuple(float(value) for value in row["feed_mol_percent"].split())
    solved = study.solve(
        (feed, float(row["temperature_k"]), float(row["pressure_mpa"]))
    )
    assert (solved["outcome"], solved["reason"]) == (row["outcome"], row["reason"])
    if row["vapour_fraction"]:
        assert float(solved["vapour_fraction"]) == pytest.approx(
            float(row["vapour_fraction"]), abs=2e-6
        )
        assert float(solved["fugacity_difference"]) < 1e-6
        assert study.has_third_phase(solved) is study.has_third_phase(row)


def test_the_report_and_the_documents_follow_from_the_study() -> None:
    report = (ROOT / study.REPORT).read_text(encoding="utf-8")
    assert report == study.render(ROWS)
    numbers = study.counts(ROWS)
    assert sum(Counter(row["outcome"] for row in ROWS).values()) == numbers["states"]
    assert numbers["failed_before"] == (
        numbers["restarted"] + numbers["rejected"] + numbers["no_root"]
    )
    sentence = f"{numbers['restarted']} of the {numbers['failed_before']} flashes"
    for name in ("ENGINE_CHANGE_PROPOSALS", "PROJECT_STATUS"):
        text = (ROOT / "docs" / f"{name}.md").read_text(encoding="utf-8")
        assert sentence in " ".join(text.split()), name
    wrong = int(numbers["ordinary_wrong"] + numbers["restarted_wrong"])
    assert numbers["wrong_with_h2s"] == wrong
    state = " ".join((ROOT / "docs/STATE_OF_OPENPHASE.md").read_text("utf-8").split())
    assert f"survey of {numbers['states']} random states, {wrong} reported" in state
    assert f"all {wrong} contain H2S" in state
    assert f"at {numbers['warmest_wrong']} K or colder" in state
