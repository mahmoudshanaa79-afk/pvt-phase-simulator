"""What kij and the dew question look like for the verified butanes (read-only).

Step 6 of docs/BUTANES_ADMISSION_PLAN.md. It repeats two published studies on
methane + isobutane and methane + n-butane, now with the Yang & Richter (2025)
Table 5 constants instead of the provisional ones:

* the kij study (``tools/run_kij_study.py``): the production solver at each kij,
  a fit to bubble pressure over a fixed set of states, a leave-one-isotherm-out
  refit and a bootstrap;
* the dew-conditioning study (``tools/run_dew_conditioning_study.py``): PR's
  vapour composition at the measured pressure, in units of the stated
  uncertainty, at kij = 0 and at the fitted kij.

It is a separate tool so the published CH4+C2 and CH4+C3 files stay exactly as
they are. Nothing under src/, data/ or docs/validation/ is written. The fitted
kij is calibration on this one source, not validation, and is applied nowhere.
``--render-only`` rebuilds the report from the committed CSV and JSON.
"""

from __future__ import annotations

import argparse
import csv
import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from pathlib import Path
from typing import Any

from pvt_phase_simulator.experimental_validation import (
    ExperimentalVLEDataset,
    load_experimental_vle_dataset,
)
from tools import run_kij_study as study
from tools.kij_study_report import kij_text, leave_one_out_table, percent

SYSTEMS = {"ch4_ic4": "methane + isobutane", "ch4_nc4": "methane + n-butane"}
DATA_FILE = "data/experimental/may_2015_butanes_vle.csv"
MANIFEST_FILE = "data/experimental/may_2015_butanes_manifest.json"
BUBBLE_FILE = "docs/investigations/butane_study_bubble.csv"
DEW_FILE = "docs/investigations/butane_study_dew.csv"
FIT_FILE = "docs/investigations/butane_study_fit.json"
REPORT_FILE = "docs/investigations/butane_study.md"


def dataset(root: Path) -> ExperimentalVLEDataset:
    return load_experimental_vle_dataset(root / DATA_FILE, root / MANIFEST_FILE)


def states(root: Path) -> list[study.State]:
    return [
        study.State(
            system_id=point.system_id,
            point_id=point.source_point_id,
            heavy=f"{point.component_ids[1]}_table5",
            temperature_k=point.temperature_k,
            pressure_pa=point.pressure_pa,
            liquid_methane=point.liquid_mole_fractions[0],
            vapor_methane=point.vapor_mole_fractions[0],
        )
        for point in dataset(root).points
    ]


def compute(root: Path, workers: int) -> None:
    all_states = states(root)
    outcomes = study.solve_all(
        [(state, "bubble", kij) for state in all_states for kij in study.FINE_GRID],
        workers,
    )
    fits = {}
    for system in SYSTEMS:
        grid = {
            (o.point_id, o.kij): (o.category, o.percent_error)
            for o in outcomes
            if o.system_id == system
        }
        chosen = [state for state in all_states if state.system_id == system]
        fits[system] = study.fit_system(chosen, grid)
    dew_tasks = [
        (point, kij)
        for point in dataset(root).points
        for kij in (0.0, float(fits[point.system_id]["optimum"]))
    ]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        compositions = list(pool.map(study._analyze_task, dew_tasks))
    by_id = {state.point_id: state for state in all_states}
    dew_outcomes = study.solve_all(
        [(by_id[point.source_point_id], "dew", kij) for point, kij in dew_tasks],
        workers,
    )
    dew_rows: list[dict[str, Any]] = [
        {
            "kij": kij,
            "dew_category": outcome.category,
            "dew_failure_reason": outcome.failure_reason,
            **composition,
        }
        for (_, kij), composition, outcome in zip(
            dew_tasks, compositions, dew_outcomes, strict=True
        )
    ]
    bubble_rows = [
        {key: value for key, value in asdict(o).items() if key in study.FINE_FIELDS}
        for o in outcomes
    ]
    study.write_csv(root / BUBBLE_FILE, study.FINE_FIELDS, bubble_rows)
    study.write_csv(root / DEW_FILE, tuple(dew_rows[0]), dew_rows)
    (root / FIT_FILE).write_text(
        json.dumps({"fits": fits}, indent=2) + "\n", encoding="utf-8", newline=""
    )


def dew_summary(rows: list[dict[str, str]]) -> dict[str, int]:
    ratios = [
        abs(float(row["vapor_difference_over_uncertainty"]))
        for row in rows
        if row["vapor_difference_over_uncertainty"]
    ]
    return {
        "states": len(rows),
        "assessed": len(ratios),
        "within_one_u": sum(value <= 1.0 for value in ratios),
        "within_two_u": sum(value <= 2.0 for value in ratios),
        "above_maximum": sum(
            float(row["experimental_vapor_ch4"])
            > float(row["isotherm_vapor_ch4_maximum"])
            for row in rows
        ),
        "unique": sum(row["dew_category"] == "converged" for row in rows),
    }


def all_states_table(bubble: list[dict[str, str]], fits: dict[str, Any]) -> str:
    """Every state at kij = 0 and at the fitted kij, rounded to the fine grid."""

    lines = [
        "| System | kij | Converged | AARD | Worst error | Worst state |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for system, name in SYSTEMS.items():
        for kij in (0.0, round(fits[system]["optimum"], 3)):
            rows = [
                row
                for row in bubble
                if row["system_id"] == system and float(row["kij"]) == kij
            ]
            solved = [row for row in rows if row["percent_error"]]
            errors = [float(row["percent_error"]) for row in solved]
            worst = max(solved, key=lambda row: abs(float(row["percent_error"])))
            lines.append(
                f"| {name} | {kij_text(kij)} | {len(solved)} of {len(rows)} | "
                f"{percent(sum(map(abs, errors)) / len(errors))} | "
                f"{float(worst['percent_error']):+.2f} % | "
                f"{worst['point_id'][-3:]} |"
            )
    return "\n".join(lines)


def unreachable_dew_sentence(dew: list[dict[str, str]]) -> str:
    """Name the states whose measured vapour PR cannot reach at kij = 0."""

    zero = [row for row in dew if float(row["kij"]) == 0.0]
    above = [
        row["source_point_id"]
        for row in zero
        if float(row["experimental_vapor_ch4"])
        > float(row["isotherm_vapor_ch4_maximum"])
    ]
    missing = [
        row["source_point_id"] for row in zero if row["dew_category"] == "not_found"
    ]
    if above != missing:
        raise ValueError("the not_found dew states are not the unreachable ones")
    return (
        f"At kij = 0 the measured vapour lies above PR's maximum at {len(above)} "
        f"states ({', '.join(f'`{name}`' for name in above)}). They are exactly the "
        "states for which the solver found no dew pressure: on PR's isotherm there "
        "is none to find. The other states have more than one PR dew pressure."
    )


def render(root: Path) -> str:
    fits = json.loads((root / FIT_FILE).read_text(encoding="utf-8"))["fits"]
    with (root / DEW_FILE).open(encoding="utf-8", newline="") as stream:
        dew = list(csv.DictReader(stream))
    with (root / BUBBLE_FILE).open(encoding="utf-8", newline="") as stream:
        bubble = list(csv.DictReader(stream))
    parts = [
        "# Butane study: kij and the dew question with the Table 5 constants",
        "Written by `tools/run_butane_study.py`; every number comes from the CSV "
        "and JSON files next to this page. Data: May et al. (2015), 17 methane + "
        "isobutane and 19 methane + n-butane states. This replaces the provisional "
        "butane section of `kij_study.md`.\n\n"
        "**A fitted kij is calibration on this one source, not validation.** "
        "kij = 0 stays the default and the validation reference. Nothing here "
        "changes the engine, the record or the app.",
        "## kij fitted to bubble pressure",
        "\n".join(
            [
                "| System | Fitted kij | Bootstrap 95 % | States in the fit | "
                "AARD at kij = 0 | AARD at the fitted kij |",
                "|---|---:|---:|---:|---:|---:|",
                *(
                    f"| {name} | {kij_text(fit['optimum'])} | "
                    f"{kij_text(fit['bootstrap_low'])} to "
                    f"{kij_text(fit['bootstrap_high'])} | {fit['common_n']} | "
                    f"{percent(fit['aard_at_zero'])} | "
                    f"{percent(fit['aard_at_optimum'])} |"
                    for system, name in SYSTEMS.items()
                    for fit in (fits[system],)
                ),
            ]
        ),
    ]
    excluded = {
        system: [point[-3:] for point in fits[system]["status_changes_with_kij"]]
        for system in SYSTEMS
    }
    parts += [
        "The fit uses only states that converge at every kij tried. "
        + " ".join(
            f"For {name} that leaves out {' and '.join(excluded[system])}, so the "
            "AARD above is too favourable."
            for system, name in SYSTEMS.items()
            if excluded[system]
        )
        + " The next table keeps every state.",
        "### Every state, none left out",
        all_states_table(bubble, fits),
        "A single kij does not fix everything: compare the worst errors. At the "
        "highest methane + n-butane pressures PR is already too high at kij = 0, "
        "and a positive kij raises it further.",
    ]
    for system, name in SYSTEMS.items():
        parts += [
            f"### Leave one isotherm out: {name}",
            leave_one_out_table(fits[system]),
        ]
    lines = [
        "| System | kij | Dew states | Unique dew pressure | Assessable | "
        "Within 1 U | Within 2 U | Measured y above PR's maximum |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for system, name in SYSTEMS.items():
        for kij in (0.0, fits[system]["optimum"]):
            s = dew_summary(
                [
                    row
                    for row in dew
                    if row["system_id"] == system and float(row["kij"]) == kij
                ]
            )
            lines.append(
                f"| {name} | {kij_text(kij)} | {s['states']} | {s['unique']} | "
                f"{s['assessed']} | {s['within_one_u']} | {s['within_two_u']} | "
                f"{s['above_maximum']} |"
            )
    parts += [
        "## Dew: vapour composition at the measured pressure",
        "The production solver gives no unique dew pressure for the butanes at "
        "kij = 0. The table asks the well-posed question instead: at the measured "
        "pressure, how far is PR's vapour composition from the measured one, in "
        "units of the stated uncertainty U? A measured vapour richer in methane "
        "than PR's maximum on that isotherm has no PR dew pressure at all.",
        "\n".join(lines),
        unreachable_dew_sentence(dew),
    ]
    return "\n\n".join(parts) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--render-only", action="store_true")
    arguments = parser.parse_args()
    root = arguments.root.resolve()
    if not arguments.render_only:
        compute(root, arguments.workers)
    (root / REPORT_FILE).write_text(render(root), encoding="utf-8", newline="")


if __name__ == "__main__":
    main()
