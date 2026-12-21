"""Does OpenPhase solve the Peng-Robinson equations correctly? (read-only)

Verification against a second, independently written program. The reference
values in ``docs/investigations/coolprop_pr_reference.csv`` were produced
offline by ``tools/generate_coolprop_pr_reference.py`` with CoolProp's own
Peng-Robinson backend, its own critical-point and saturation algorithms, and the
engine's own Tc, Pc and acentric factors (kij = 0). This tool solves every case
with the unchanged engine and reports the differences. Nothing here is compared
with experiment: agreement says the equations are solved right, not that they
are the right equations (that is validation, docs/EXPERIMENTAL_VALIDATION.md).

Critical points are solved from two starting guesses:

* ``near``: the reference answer moved by +3 % in T and -5 % in p, so the solver
  must still iterate. This checks that it lands on the same solution.
* ``kay``: Kay's rule, the mole-fraction-weighted Tc and Pc. It uses nothing
  from the reference, so it measures how often the solver finds the critical
  point without a good guess (robustness, not correctness).
* ``envelope``: a candidate initializer built only from public engine
  functions. The engine's pseudo-arclength tracer follows the dew branch (then
  the bubble branch) up from ENVELOPE_START_FRACTIONS x the Kay temperature
  until it stops near the critical point, and the last traced state starts the
  unchanged critical solver. The first converged attempt is kept; every attempt
  is recorded. It also uses nothing from the reference.

Saturation pressures use the production bubble and dew solvers with their
defaults, exactly as the app calls them. Every engine status is recorded as the
engine reports it; nothing that fails is dropped or retried.

    python -m tools.run_coolprop_verification --workers 10   # solve + report
    python -m tools.run_coolprop_verification --render-only   # report only
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Final

from pvt_phase_simulator.eos.critical_point import (
    CriticalPointStatus,
    solve_mixture_critical_point,
)
from pvt_phase_simulator.eos.phase_envelope import EnvelopeBranchKind
from pvt_phase_simulator.eos.pseudo_arclength import (
    PseudoArclengthSettings,
    trace_pseudo_arclength_branch,
)
from pvt_phase_simulator.eos.saturation_pressure import (
    SaturationKind,
    SaturationStatus,
    calculate_saturation_pressure,
)
from pvt_phase_simulator.experimental_validation import COMPONENT_OBJECTS
from pvt_phase_simulator.fluid_models import FluidMixture, MixtureComponent

REFERENCE_FILE: Final = "docs/investigations/coolprop_pr_reference.csv"
PROVENANCE_FILE: Final = "docs/investigations/coolprop_pr_reference_provenance.json"
RESULTS_FILE: Final = "docs/investigations/coolprop_verification.csv"
REPORT_FILE: Final = "docs/investigations/coolprop_verification.md"
NEAR_TEMPERATURE_FACTOR: Final = 1.03
NEAR_PRESSURE_FACTOR: Final = 0.95
#: Relative difference treated as "the same answer" in the summary. Both
#: programs use the same equations; the remaining differences come from the
#: rounded Omega_a, Omega_b and gas constant and from solver tolerances.
SAME_ANSWER_RELATIVE: Final = 1e-3
#: Envelope start: branch order, start temperatures as fractions of the Kay
#: temperature, and tracer settings.
ENVELOPE_BRANCHES: Final = (EnvelopeBranchKind.DEW, EnvelopeBranchKind.BUBBLE)
ENVELOPE_START_FRACTIONS: Final = (0.8, 0.7, 0.6)
ENVELOPE_TRACE: Final = PseudoArclengthSettings(
    initial_temperature_step_k=2.0, maximum_points=400
)
#: The production saturation solvers search no lower than this (their default).
SATURATION_PRESSURE_FLOOR_PA: Final = 1_000.0
STARTS: Final = ("near", "kay", "envelope")
DISPLAY_NAMES: Final = {
    "methane": "C1",
    "ethane": "C2",
    "propane": "C3",
    "isobutane": "iC4",
    "n_butane": "nC4",
}


@dataclass(frozen=True, slots=True)
class Case:
    case_id: str
    kind: str
    components: tuple[str, ...]
    mole_fractions: tuple[float, ...]
    temperature_k: float | None
    reference_temperature_k: float | None
    reference_pressure_pa: float | None
    reference_status: str


@dataclass(frozen=True, slots=True)
class Result:
    case_id: str
    kind: str
    start: str
    reference_status: str
    reference_temperature_k: float | None
    reference_pressure_pa: float | None
    engine_status: str
    engine_codes: str
    attempts: str
    engine_temperature_k: float | None
    engine_pressure_pa: float | None
    temperature_difference_k: float | None
    pressure_relative_difference: float | None


def _float(text: str) -> float | None:
    return None if text == "" else float(text)


def read_cases(root: Path) -> list[Case]:
    with (root / REFERENCE_FILE).open(encoding="utf-8", newline="") as stream:
        return [
            Case(
                case_id=row["case_id"],
                kind=row["kind"],
                components=tuple(row["components"].split("|")),
                mole_fractions=tuple(
                    float(v) for v in row["mole_fractions"].split("|")
                ),
                temperature_k=_float(row["temperature_k"]),
                reference_temperature_k=_float(row["reference_temperature_k"]),
                reference_pressure_pa=_float(row["reference_pressure_pa"]),
                reference_status=row["reference_status"],
            )
            for row in csv.DictReader(stream)
        ]


def mixture(case: Case) -> FluidMixture:
    return FluidMixture(
        tuple(
            MixtureComponent(COMPONENT_OBJECTS[name], fraction)
            for name, fraction in zip(case.components, case.mole_fractions, strict=True)
        )
    )


def kay_start(case: Case) -> tuple[float, float]:
    temperature = sum(
        f * COMPONENT_OBJECTS[n].critical_temperature_k
        for n, f in zip(case.components, case.mole_fractions, strict=True)
    )
    pressure = sum(
        f * COMPONENT_OBJECTS[n].critical_pressure_pa
        for n, f in zip(case.components, case.mole_fractions, strict=True)
    )
    return temperature, pressure


def _differences(
    case: Case, temperature: float | None, pressure: float | None
) -> tuple[float | None, float | None]:
    dt = (
        None
        if temperature is None or case.reference_temperature_k is None
        else temperature - case.reference_temperature_k
    )
    dp = (
        None
        if pressure is None or case.reference_pressure_pa is None
        else (pressure - case.reference_pressure_pa) / case.reference_pressure_pa
    )
    return dt, dp


def _critical_result(
    case: Case, start: str, status: str, attempts: str, t: float | None, p: float | None
) -> Result:
    dt, dp = _differences(case, t, p)
    return Result(
        case_id=case.case_id,
        kind=case.kind,
        start=start,
        reference_status=case.reference_status,
        reference_temperature_k=case.reference_temperature_k,
        reference_pressure_pa=case.reference_pressure_pa,
        engine_status=status,
        engine_codes="",
        attempts=attempts,
        engine_temperature_k=t,
        engine_pressure_pa=p,
        temperature_difference_k=dt,
        pressure_relative_difference=dp,
    )


def solve_critical_from_envelope(case: Case) -> Result:
    """Trace a branch to its near-critical end, then run the critical solver."""

    kay_temperature, _ = kay_start(case)
    attempts: list[str] = []
    last_status = "no_attempt"
    for branch in ENVELOPE_BRANCHES:
        for fraction in ENVELOPE_START_FRACTIONS:
            label = f"{branch.value}@{fraction}"
            try:
                trace = trace_pseudo_arclength_branch(
                    mixture(case), branch, ENVELOPE_TRACE, fraction * kay_temperature
                )
            except ValueError as error:
                attempts.append(f"{label}:trace_error({error})")
                continue
            if not trace.points:
                attempts.append(f"{label}:{trace.termination_reason.value}:no_points")
                continue
            end = trace.points[-1]
            result = solve_mixture_critical_point(
                mixture(case), end.temperature_k, end.pressure_pa
            )
            last_status = result.status.value
            attempts.append(
                f"{label}:{trace.termination_reason.value}->{result.status.value}"
            )
            if result.status is CriticalPointStatus.CONVERGED:
                return _critical_result(
                    case,
                    "envelope",
                    last_status,
                    ";".join(attempts),
                    result.temperature_k,
                    result.pressure_pa,
                )
    return _critical_result(
        case, "envelope", last_status, ";".join(attempts), None, None
    )


def solve_critical(case: Case, start: str) -> Result:
    if start == "envelope":
        return solve_critical_from_envelope(case)
    if start == "near":
        if case.reference_temperature_k is None or case.reference_pressure_pa is None:
            return _not_run(case, start)
        t0 = case.reference_temperature_k * NEAR_TEMPERATURE_FACTOR
        p0 = case.reference_pressure_pa * NEAR_PRESSURE_FACTOR
    else:
        t0, p0 = kay_start(case)
    result = solve_mixture_critical_point(mixture(case), t0, p0)
    converged = result.status is CriticalPointStatus.CONVERGED
    return _critical_result(
        case,
        start,
        result.status.value,
        "",
        result.temperature_k if converged else None,
        result.pressure_pa if converged else None,
    )


def _not_run(case: Case, start: str) -> Result:
    return Result(
        case_id=case.case_id,
        kind=case.kind,
        start=start,
        reference_status=case.reference_status,
        reference_temperature_k=case.reference_temperature_k,
        reference_pressure_pa=case.reference_pressure_pa,
        engine_status="not_run_no_reference",
        engine_codes="",
        attempts="",
        engine_temperature_k=None,
        engine_pressure_pa=None,
        temperature_difference_k=None,
        pressure_relative_difference=None,
    )


def solve_saturation(case: Case) -> Result:
    assert case.temperature_k is not None
    result = calculate_saturation_pressure(
        mixture(case),
        case.temperature_k,
        SaturationKind.BUBBLE_POINT
        if case.kind == "bubble"
        else SaturationKind.DEW_POINT,
    )
    converged = (
        result.status is SaturationStatus.CONVERGED and result.pressure_pa is not None
    )
    pressure = result.pressure_pa if converged else None
    _, dp = _differences(case, None, pressure)
    return Result(
        case_id=case.case_id,
        kind=case.kind,
        start="production",
        reference_status=case.reference_status,
        reference_temperature_k=case.reference_temperature_k,
        reference_pressure_pa=case.reference_pressure_pa,
        engine_status=result.status.value,
        engine_codes="|".join(sorted({d.code for d in result.diagnostics})),
        attempts="",
        engine_temperature_k=case.temperature_k,
        engine_pressure_pa=pressure,
        temperature_difference_k=None,
        pressure_relative_difference=dp,
    )


def _task(task: tuple[Case, str]) -> Result:
    case, start = task
    if case.kind == "critical":
        return solve_critical(case, start)
    return solve_saturation(case)


def tasks(cases: Sequence[Case]) -> list[tuple[Case, str]]:
    out: list[tuple[Case, str]] = []
    for case in cases:
        if case.kind == "critical":
            out.extend((case, start) for start in STARTS)
        else:
            out.append((case, "production"))
    return out


def compute(root: Path, workers: int) -> list[Result]:
    work = tasks(read_cases(root))
    if workers <= 1:
        return [_task(t) for t in work]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_task, work, chunksize=2))


FIELDS: Final = tuple(Result.__dataclass_fields__)


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return repr(value)
    return str(value)


def write_results(root: Path, results: Sequence[Result]) -> None:
    with (root / RESULTS_FILE).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(FIELDS)
        for result in results:
            data = asdict(result)
            writer.writerow([_cell(data[name]) for name in FIELDS])


def read_results(root: Path) -> list[dict[str, str]]:
    with (root / RESULTS_FILE).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


# --- report ---------------------------------------------------------------------


def _label(case_id: str) -> str:
    """'crit:methane+propane@0.5' -> 'C1+C3 0.5/0.5'."""

    body = case_id.split(":", 1)[1].split(":Tr")[0]
    if "@" not in body:
        return body.replace("_", " ")
    pair, z = body.split("@")
    names = "+".join(DISPLAY_NAMES[n] for n in pair.split("+"))
    first = float(z)
    return f"{names} {first:.1f}/{1.0 - first:.1f}"


def group_summary(rows: Sequence[Mapping[str, str]]) -> dict[str, object]:
    both = [r for r in rows if r["reference_status"] == "converged"]
    compared = [r for r in both if r["pressure_relative_difference"]]
    pressures = [abs(float(r["pressure_relative_difference"])) for r in compared]
    temperatures = [
        abs(float(r["temperature_difference_k"]))
        for r in compared
        if r["temperature_difference_k"]
    ]
    same = sum(
        1
        for r in compared
        if abs(float(r["pressure_relative_difference"])) <= SAME_ANSWER_RELATIVE
        and (
            not r["temperature_difference_k"]
            or abs(float(r["temperature_difference_k"]))
            <= SAME_ANSWER_RELATIVE * float(r["reference_temperature_k"])
        )
    )
    statuses: dict[str, int] = {}
    for r in both:
        if not r["pressure_relative_difference"]:
            label = r["engine_status"] + (
                f" ({r['engine_codes']})" if r["engine_codes"] else ""
            )
            statuses[label] = statuses.get(label, 0) + 1
    return {
        "cases": len(rows),
        "reference_converged": len(both),
        "compared": len(compared),
        "same": same,
        "max_p": max(pressures) if pressures else math.nan,
        "median_p": sorted(pressures)[len(pressures) // 2] if pressures else math.nan,
        "max_t": max(temperatures) if temperatures else math.nan,
        "engine_not_converged": statuses,
    }


def _kelvin(value: object) -> str:
    if isinstance(value, float) and not math.isnan(value):
        return f"{value:.3g} K"
    return "n/a"


def _pct(value: object) -> str:
    if isinstance(value, float) and not math.isnan(value):
        return f"{100.0 * value:.2g} %"
    return "n/a"


def floor_note(rows: Sequence[Mapping[str, str]]) -> list[str]:
    """How many saturation failures lie below the solvers' pressure floor."""

    failed = [
        r
        for r in rows
        if r["kind"] in ("bubble", "dew")
        and r["reference_status"] == "converged"
        and not r["engine_pressure_pa"]
    ]
    if not failed:
        return ["Every saturation case CoolProp solved, the engine solved too."]
    below = [
        r
        for r in failed
        if float(r["reference_pressure_pa"]) < SATURATION_PRESSURE_FLOOR_PA
    ]
    highest = max(float(r["reference_pressure_pa"]) for r in failed)
    text = (
        f"{len(below)} of the {len(failed)} saturation cases the engine did not "
        f"solve have a CoolProp pressure below "
        f"{SATURATION_PRESSURE_FLOOR_PA / 1e3:g} kPa, the production solvers' "
        f"default lower search limit (the highest is {highest:.4g} Pa)."
    )
    if len(below) == len(failed):
        text += (
            " The engine searches only above that limit, so `not_found` is the "
            "correct, honest answer there; calling it with a lower "
            "`minimum_pressure_pa` is the user's choice."
        )
    return [text]


def render(root: Path) -> str:
    rows = read_results(root)
    provenance = json.loads((root / PROVENANCE_FILE).read_text(encoding="utf-8"))
    groups = {
        "Critical point, start near the answer": [
            r for r in rows if r["kind"] == "critical" and r["start"] == "near"
        ],
        "Critical point, Kay's-rule start": [
            r for r in rows if r["kind"] == "critical" and r["start"] == "kay"
        ],
        "Critical point, envelope start (candidate)": [
            r for r in rows if r["kind"] == "critical" and r["start"] == "envelope"
        ],
        "Bubble pressure": [r for r in rows if r["kind"] == "bubble"],
        "Dew pressure": [r for r in rows if r["kind"] == "dew"],
    }
    lines = [
        "# Verification: OpenPhase against an independent Peng-Robinson program",
        "",
        "Generated by `python -m tools.run_coolprop_verification`; do not edit by "
        "hand. Read-only: no engine file, validation file or gate was changed.",
        "",
        "## What this checks",
        "",
        "Verification asks whether the Peng-Robinson equations are solved "
        "correctly; validation (comparison with experiment) asks whether they "
        "are the right equations. This is verification. The same cases were "
        f"solved by CoolProp {provenance['coolprop_version']} (its own cubic "
        "backend, critical-point and saturation algorithms; Bell et al., Ind. "
        "Eng. Chem. Res. 53 (2014) 2498) with the engine's own Tc, Pc and "
        "acentric factors and kij = 0 "
        "(`tools/generate_coolprop_pr_reference.py`), and by the unchanged "
        "engine here. The remaining differences in constants (Omega_a, Omega_b "
        "and the gas constant, rounded in the engine) are part of what is "
        "measured.",
        "",
        f"{provenance['case_count']} cases: all 10 pairs of the five components "
        "at five compositions (critical point, plus bubble and dew pressure at "
        "0.6, 0.75 and 0.9 of the mole-weighted Tc), and two multicomponent "
        "feeds (a lean natural gas and an equimolar five-component mixture).",
        "",
        "## Summary",
        "",
        f'"Same answer": both differences within {SAME_ANSWER_RELATIVE:g} '
        "relative. Cases CoolProp could not solve are not compared and are "
        "listed below.",
        "",
        "| Check | cases | CoolProp solved | engine solved too | same answer "
        "| largest p difference | median p difference | largest T difference |",
        "|---|---|---|---|---|---|---|---|",
    ]
    summaries = {name: group_summary(group) for name, group in groups.items()}
    for name, s in summaries.items():
        max_t = s["max_t"]
        lines.append(
            f"| {name} | {s['cases']} | {s['reference_converged']} | {s['compared']} "
            f"| {s['same']} | {_pct(s['max_p'])} | {_pct(s['median_p'])} "
            f"| {_kelvin(max_t)} |"
        )
    lines += ["", "## Where the engine did not return a converged answer", ""]
    any_failure = False
    for name, s in summaries.items():
        failures = s["engine_not_converged"]
        assert isinstance(failures, dict)
        if failures:
            any_failure = True
            lines.append(
                f"- {name}: "
                + ", ".join(
                    f"{count} x {label}" for label, count in sorted(failures.items())
                )
            )
    if not any_failure:
        lines.append("- None.")
    lines += [
        "",
        "## Critical points",
        "",
        "| Mixture | CoolProp T / K | CoolProp p / MPa | engine (near start) "
        "| engine (Kay start) | engine (envelope start) |",
        "|---|---|---|---|---|---|",
    ]
    by_key = {(r["case_id"], r["start"]): r for r in rows}
    for r in groups["Critical point, start near the answer"]:
        cells = []
        for start in STARTS:
            item = by_key[(r["case_id"], start)]
            if item["engine_temperature_k"]:
                cells.append(
                    f"{float(item['engine_temperature_k']):.2f} K, "
                    f"{float(item['engine_pressure_pa']) / 1e6:.3f} MPa"
                )
            else:
                cells.append(item["engine_status"])
        reference = (
            f"{float(r['reference_temperature_k']):.2f} | "
            f"{float(r['reference_pressure_pa']) / 1e6:.3f}"
            if r["reference_temperature_k"]
            else f"{r['reference_status']} | -"
        )
        lines.append(
            f"| {_label(r['case_id'])} | {reference} | " + " | ".join(cells) + " |"
        )
    lines += ["", "## Saturation cases that differ or did not converge", ""]
    lines += [
        "| Case | T / K | CoolProp p / kPa | engine | difference |",
        "|---|---|---|---|---|",
    ]
    listed = 0
    for r in rows:
        if r["kind"] not in ("bubble", "dew"):
            continue
        difference = r["pressure_relative_difference"]
        if difference and abs(float(difference)) <= SAME_ANSWER_RELATIVE:
            continue
        listed += 1
        engine = (
            f"{float(r['engine_pressure_pa']) / 1e3:.3f} kPa"
            if r["engine_pressure_pa"]
            else r["engine_status"]
            + (f" ({r['engine_codes']})" if r["engine_codes"] else "")
        )
        reference = (
            f"{float(r['reference_pressure_pa']) / 1e3:.4g}"
            if r["reference_pressure_pa"]
            else r["reference_status"]
        )
        lines.append(
            f"| {r['kind']} {_label(r['case_id'])} "
            f"| {float(r['reference_temperature_k']):.2f} | {reference} | {engine} "
            f"| {_pct(abs(float(difference))) if difference else 'n/a'} |"
        )
    if listed == 0:
        lines.append("| none | | | | |")
    lines += ["", *floor_note(rows), ""]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--render-only", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if not args.render_only:
        write_results(root, compute(root, args.workers))
    (root / REPORT_FILE).write_text(render(root), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
