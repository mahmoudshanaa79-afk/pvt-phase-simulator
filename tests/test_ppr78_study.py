"""Checks for the predicted-kij (PPR78) study, tools/run_ppr78_study.py."""

from __future__ import annotations

from pathlib import Path

import pytest

from tools import run_ppr78_study as study

ROOT = Path(__file__).resolve().parents[1]

#: The 21-group tables reproduced on wiki.whitson.com/eos/bips/ (images read on
#: 20 December 2026), in MPa to one decimal: (A, B).
WHITSON_TABLE_MPA = {
    ("CH3", "CH2"): (65.5, 105.7),
    ("CH3", "CH"): (214.9, 294.9),
    ("CH3", "CH4"): (28.5, 20.2),
    ("CH3", "C2H6"): (3.8, 8.9),
    ("CH2", "CH"): (39.0, 41.6),
    ("CH2", "CH4"): (37.7, 74.8),
    ("CH2", "C2H6"): (29.9, 65.9),
    ("CH", "CH4"): (131.4, 157.5),
    ("CH", "C2H6"): (156.1, 96.8),
    ("CH4", "C2H6"): (10.0, 13.7),
}


def test_the_2004_constants_reproduce_the_papers_worked_example() -> None:
    """Jaubert & Mutelet (2004) Appendix A: propane + n-butane at 303.15 K."""

    double_sum = study.group_double_sum(
        study.COMPONENT_GROUPS["propane"],
        study.COMPONENT_GROUPS["n_butane"],
        303.15,
        study.GROUP_CONSTANTS_PA["ppr78_2004"],
    )
    assert double_sum == pytest.approx(2.036e6, rel=5e-4)
    kij = study.ppr78_kij_from_parameters(
        double_sum, 1.1371, 5.6313e-5, 1.8361, 7.2440e-5
    )
    assert kij == pytest.approx(0.0028, abs=5e-5)


@pytest.mark.parametrize(("pair", "printed"), WHITSON_TABLE_MPA.items())
def test_the_2022_constants_agree_with_a_second_transcription(
    pair: tuple[str, str], printed: tuple[float, float]
) -> None:
    a, b = study.GROUP_CONSTANTS_PA["eppr78"][frozenset(pair)]
    assert a / 1e6 == pytest.approx(printed[0], abs=0.051)
    assert b / 1e6 == pytest.approx(printed[1], abs=0.051)


def test_every_needed_group_pair_has_constants() -> None:
    groups = {g for counts in study.COMPONENT_GROUPS.values() for g in counts}
    pairs = {frozenset((k, m)) for k in groups for m in groups if k != m}
    for model, constants in study.GROUP_CONSTANTS_PA.items():
        assert set(constants) == pairs, model


def test_kij_is_symmetric_and_zero_for_a_component_with_itself() -> None:
    for model in study.GROUP_CONSTANTS_PA:
        assert study.ppr78_kij("methane", "propane", 300.0, model) == pytest.approx(
            study.ppr78_kij("propane", "methane", 300.0, model), abs=1e-15
        )
        assert study.ppr78_kij("propane", "propane", 300.0, model) == 0.0


def test_the_report_is_rendered_from_the_committed_states() -> None:
    assert (ROOT / study.REPORT_FILE).read_text(encoding="utf-8") == study.render(ROOT)


def test_the_committed_states_cover_every_state_model_and_direction() -> None:
    rows = study.read_rows(ROOT)
    assert len(rows) == 76 * len(study.MODELS) * 2
    assert {r["model"] for r in rows} == set(study.MODELS)


def test_the_kij_column_is_the_published_prediction() -> None:
    fitted = study.fitted_kij(ROOT)
    points = {(p.system_id, p.source_point_id): p for p in study.points(ROOT)}
    for row in study.read_rows(ROOT):
        point = points[(row["system_id"], row["point_id"])]
        assert float(row["kij"]) == study.model_kij(point, row["model"], fitted)


@pytest.mark.parametrize("model", study.MODELS)
def test_a_sample_of_states_resolves_to_the_committed_numbers(model: str) -> None:
    fitted = study.fitted_kij(ROOT)
    rows = {
        (r["system_id"], r["point_id"], r["kind"], r["model"]): r
        for r in study.read_rows(ROOT)
    }
    sample = study.points(ROOT)[::9]
    for point in sample:
        for kind in ("bubble", "dew"):
            fresh = study.solve(
                point, kind, model, study.model_kij(point, model, fitted)
            )
            committed = rows[(point.system_id, point.source_point_id, kind, model)]
            assert fresh.status == committed["status"]
            if fresh.predicted_pressure_pa is None:
                assert committed["predicted_pressure_pa"] == ""
            else:
                # Same cross-platform standard as the kij and butane studies.
                assert fresh.predicted_pressure_pa == pytest.approx(
                    float(committed["predicted_pressure_pa"]), rel=1e-9
                )
