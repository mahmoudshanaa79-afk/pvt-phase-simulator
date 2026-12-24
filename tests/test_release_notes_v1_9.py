"""Numbers quoted in the v1.9.0 release notes come from the code and records."""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from statistics import fmean, median

from pvt_phase_simulator.eos.critical_point import solve_mixture_critical_point
from pvt_phase_simulator.eos.fitted_kij import FITTED_KIJ
from pvt_phase_simulator.eos.flash import calculate_two_phase_flash
from pvt_phase_simulator.eos.mixing_rules import CARBON_DIOXIDE_MINIMUM_TEMPERATURE_K
from pvt_phase_simulator_ui import reservoir_oil_view as oil_view
from pvt_phase_simulator_ui import views
from pvt_phase_simulator_ui.case_files import SUPPORTED_CASE_SCHEMA_VERSIONS
from pvt_phase_simulator_ui.solver_codes import CODE_GLOSSARY
from pvt_phase_simulator_ui.views import ENVELOPE_TIME_NOTE
from tools import reproduce_near_critical_false_stable as p12
from tools import run_fitted_kij_study as kij_study
from tools import run_flash_restart_study as restart_study
from tools import run_phase_boundary_check as boundary_check
from tools import run_reference_model_study as model_study
from tools.engine_fingerprint import _inputs, cases
from tools.run_gas_study import read as read_points
from tools.run_p10_survey import read, summary

ROOT = Path(__file__).resolve().parents[1]
INVESTIGATIONS = ROOT / "docs" / "investigations"
NOTES = " ".join(
    (ROOT / "docs/release_notes/v1.9.0.md").read_text(encoding="utf-8").split()
)
CHANGELOG = " ".join(
    (ROOT / "CHANGELOG.md")
    .read_text(encoding="utf-8")
    .split("## 1.9.0")[1]
    .split("## 1.8.0")[0]
    .split()
)
NUMBER_WORDS = {8: "Eight", 10: "ten"}


def _quoted(*texts: str, changelog: bool = False) -> None:
    for text in texts:
        assert text in NOTES, text
        assert not changelog or text in CHANGELOG, text


def _rows(name: str) -> list[dict[str, str]]:
    with (INVESTIGATIONS / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _validation(system: str, kind: str) -> dict[str, object]:
    record = json.loads(
        (ROOT / "docs/validation/module17_vle_validation_summary.json").read_text(
            encoding="utf-8"
        )
    )
    found = next(s for s in record["systems"] if s["system_id"] == system)
    return dict(found[f"production_selected_{kind}_metrics"])


def _shared_errors(
    points: list[dict[str, str]], rows: list[dict[str, str]], names: tuple[str, ...]
) -> dict[str, list[float]]:
    """Errors on the states that every compared kij choice solves."""

    every = {name: kij_study.errors(points, rows, name) for name in names}
    common = set.intersection(*(set(values) for values in every.values()))
    return {name: [every[name][point] for point in common] for name in names}


def test_the_fingerprint_and_glossary_counts() -> None:
    every = cases()
    critical = [arguments for _, kind, arguments in every if kind == "critical"]
    assert len(critical) == 6
    _quoted(
        f"on the {len(every)} methane, ethane and propane cases",
        f"{len(every) - len(critical)} results are byte-identical",
        f"explains all {len(CODE_GLOSSARY)} codes",
    )


def test_the_critical_points_that_v1_8_did_not_find() -> None:
    """v1.8.0 started the engine's solver at the submitted state only."""

    from_the_submitted_state, in_the_app = 0, 0
    for _, kind, arguments in cases():
        if kind != "critical":
            continue
        inputs = _inputs(*arguments)
        old = solve_mixture_critical_point(
            inputs.mixture(),
            inputs.temperature_k,
            inputs.pressure_pa,
            binary_interactions=inputs.binary_interactions(),
        )
        new = views._calculate_critical.__wrapped__(inputs).result
        from_the_submitted_state += old.status.value == "converged"
        in_the_app += new.status.value == "converged"
    assert (from_the_submitted_state, in_the_app) == (3, 6)
    _quoted("it finds all six critical points, where v1.8.0 found three")


def test_the_gas_pairs_and_their_errors() -> None:
    points = kij_study.two_component_points(ROOT)
    rows = read_points(ROOT / kij_study.RESULTS)
    three_points = read_points(ROOT / kij_study.THREE_POINTS)
    three_rows = read_points(ROOT / kij_study.THREE_RESULTS)
    pairs = {frozenset((p["component_1"], p["component_2"])) for p in points}
    papers = {point["source_id"] for point in points}
    fitted = len(FITTED_KIJ)
    two = _shared_errors(points, rows, kij_study.CHOICES)
    three = _shared_errors(three_points, three_rows, kij_study.THREE_CHOICES)
    unsolved = sum(not row["unseen_paper_kpa"] for row in rows)
    average = f"{fmean(two['unseen_paper']):.1f} %"
    _quoted(
        f"{NUMBER_WORDS[fitted]} of the {len(pairs)} gas pairs",
        f"{len(points)} measured bubble pressures",
        f"average error is {average}",
        f"below {CARBON_DIOXIDE_MINIMUM_TEMPERATURE_K:g} K",
        changelog=True,
    )
    _quoted(
        f"The other {NUMBER_WORDS[len(pairs) - fitted]} use the predicted PPR78",
        f"two-component mixtures from {len(papers)} papers",
        f"{average} (median {median(two['unseen_paper']):.1f} %), against "
        f"{fmean(two['ppr78']):.1f} % with PPR78 alone",
        f"On {len(three_points)} states of three-component mixtures",
        f"it is {fmean(three['unseen_paper']):.1f} %, against "
        f"{fmean(three['ppr78']):.1f} %",
        f"In this test {unsolved} of the {len(points)} states had no answer",
    )
    assert 0.08 < unsolved / len(points) < 0.12  # "about one in ten"
    _quoted("About one measured gas state in ten has none")


def test_the_largest_error_of_a_gas_pair() -> None:
    rows = model_study.read(ROOT / model_study.RESULTS)
    pairs = {
        name: item.peng_robinson[0]
        for name, item in model_study.by_system(rows).items()
        if name.count("+") == 1
    }
    worst = max(pairs, key=lambda name: pairs[name])
    assert worst == "Nitrogen + Propane"
    _quoted(f"Nitrogen + propane has the largest error, {pairs[worst]:.2f} %")


def test_the_second_model_table() -> None:
    rows = model_study.read(ROOT / model_study.RESULTS)
    groups = model_study.summaries(rows)
    butane = model_study.by_system(rows)["Methane + n-Butane"]
    for label, item in (
        ("Two components with CO2, N2 or H2S", groups["two"]),
        ("Three components with CO2, N2 or H2S", groups["three"]),
        ("Methane + n-butane", butane),
    ):
        _quoted(f"| {label} | {item.peng_robinson[0]:.2f} % | {item.gerg[0]:.2f} % |")


def test_the_hydrocarbon_errors() -> None:
    def error(system: str) -> str:
        value = _validation(system, "bubble")["pressure_aard_percent"]
        return f"{float(str(value)):.2f} %"

    _quoted(f"{error('ch4_ic4')} and {error('ch4_nc4')}", changelog=True)
    _quoted(f"it is {error('ch4_c2')} and {error('ch4_c3')}")


def test_the_reservoir_oil_table() -> None:
    for key in (
        ("bubble", "bubble_pressure_bar"),
        ("expansion", "relative_volume_below"),
        ("liberation", "oil_density_kg_m3"),
        ("liberation", "solution_gas_ratio"),
    ):
        row = oil_view.ACCURACY[key]
        untuned, matched = oil_view._range(row.published), oil_view._range(row.matched)
        _quoted(f"| {row.label} | {untuned} | {matched} |")


def test_the_flash_restart_counts() -> None:
    numbers = restart_study.counts(restart_study.read(ROOT / restart_study.RESULTS))
    third_phase = int(numbers["ordinary_wrong"] + numbers["restarted_wrong"])
    assert numbers["wrong_with_h2s"] == third_phase
    _quoted(
        f"Of {numbers['states']} random states, {numbers['failed_before']} failed for "
        f"want of a two-phase root; {numbers['restarted']} of them now give a split",
        f"Among {numbers['states']} random states, {third_phase} reported splits",
        f"All {third_phase} contain H2S and are at {numbers['warmest_wrong']} K",
    )


def test_the_p12_band_still_reported_stable() -> None:
    rows = p12.rows()
    stable = [row.temperature_k for row in rows if row.stability_status == "stable"]
    assert all(row.inside_envelope for row in rows)
    assert all(row.both_trials_trivial for row in rows if row.temperature_k in stable)
    for temperature in stable:
        flash = calculate_two_phase_flash(p12.MIXTURE, temperature, p12.PRESSURE_PA)
        codes = [item.code for item in flash.phase_stability.verdict_diagnostics]
        assert codes == ["STABILITY_TRIVIAL_TRIALS_ONLY"]
    _quoted(
        "`STABILITY_TRIVIAL_TRIALS_ONLY`",
        f"at {p12.PRESSURE_PA / 1e6:g} MPa",
        f"from {min(stable):g} K to {max(stable):g} K",
    )


def test_the_check_against_an_independent_program() -> None:
    rows = _rows("coolprop_verification.csv")
    count = len({row["case_id"] for row in rows})
    compared = [row for row in rows if row["pressure_relative_difference"]]
    assert compared
    assert all(
        abs(float(row["pressure_relative_difference"])) < 1e-6
        and (
            not row["temperature_difference_k"]
            or abs(float(row["temperature_difference_k"]))
            < 1e-6 * float(row["reference_temperature_k"])
        )
        for row in compared
    )
    _quoted(f"{count} cases", "within one part in a million")
    assert f"{count} shared cases" in CHANGELOG

    def solved(start: str) -> int:
        return sum(
            row["kind"] == "critical"
            and row["start"] == start
            and bool(row["engine_pressure_pa"])
            for row in rows
        )

    mixtures = sum(r["kind"] == "critical" and r["start"] == "kay" for r in rows)
    _quoted(
        f"In a check of {mixtures} mixtures",
        f"found {solved('envelope')} critical points",
        f"start found {solved('kay')}.",
        changelog=True,
    )


def test_the_other_laboratories() -> None:
    mixtures = {
        row["point_id"]
        for row in _rows("independent_vle_points.csv")
        if row["pure_end"] == "False"
    }
    rows = _rows("independent_vle_check.csv") + _rows("kandil_2010_check.csv")
    for prefix, text in (
        ("han2012", "{} for methane + ethane down to 126 K"),
        ("seong2008", "{} for propane + n-butane"),
        ("lim2004", "{} for propane + isobutane"),
        ("kandil2010", "{} for a second set of methane + isobutane data"),
    ):
        errors = [
            abs(float(row["percent_error"]))
            for row in rows
            if row["model"] == "zero"
            and row["point_id"].startswith(prefix)
            and (row["point_id"] in mixtures or prefix == "kandil2010")
        ]
        assert errors, prefix
        _quoted(text.format(f"{fmean(errors):.2f} %"))


def test_the_measured_critical_points() -> None:
    measured = boundary_check.measurements(ROOT)["critical_points"]["methane_propane"]
    calculated = json.loads(
        (INVESTIGATIONS / "phase_boundary_check.json").read_text(encoding="utf-8")
    )["critical_points"]
    assert len(measured) == len(calculated) == 3
    misses = [
        abs(model["envelope"]["temperature_k"] - point["temperature_k"])
        for model, point in zip(calculated, measured, strict=True)
    ]
    _quoted(f"critical temperature is {min(misses):.1f} to {max(misses):.1f} K from")


def test_the_p10_survey_numbers() -> None:
    numbers = summary(read(INVESTIGATIONS / "p10_survey.csv"))
    assert numbers["records_identical"] == numbers["branches"]
    assert numbers["reasons_identical"] == numbers["branches"]
    assert numbers["fallback_points_on"] == 0
    _quoted(
        f"identical points on {numbers['cases']} cases",
        f"in {numbers['saving_percent']:.1f} % less time",
    )


def test_the_dew_claim_and_the_envelope_time() -> None:
    dew = _validation("ch4_c3", "dew")
    _quoted(f"unique dew answer at {dew['success_count']} of {dew['source_count']}")
    for time in ("about one to three minutes", "several minutes", "about 20 minutes"):
        assert time in ENVELOPE_TIME_NOTE
        _quoted(time)


def test_case_files_of_v1_8_are_still_supported() -> None:
    assert {"1.0.0", "1.1.0"} <= set(SUPPORTED_CASE_SCHEMA_VERSIONS)
    _quoted("Case files saved by v1.8 still load")


def test_the_mutation_scores_in_the_changelog() -> None:
    health = (INVESTIGATIONS / "health_check_2026_11.md").read_text(encoding="utf-8")
    row = re.search(
        r"\| `adapters\.py` \(all (\d+) mutants\) \| \d+ \| [^|]+ \| [^|]+ \| "
        r"\d+ / \d+ \(([\d.]+) %\) \| \d+ / \d+ \(([\d.]+) %\) \|",
        health,
    )
    assert row is not None
    total, before, after = row.groups()
    assert f"all {total} mutants: {before} % → {after} %" in CHANGELOG
