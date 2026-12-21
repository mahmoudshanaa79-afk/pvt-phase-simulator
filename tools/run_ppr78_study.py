"""Does a published, predictive kij (PPR78) improve Peng-Robinson here? (read-only)

kij = 0 gives about 1 % bubble-pressure error for methane + ethane and methane +
propane, and 3.4-3.6 % for methane + the butanes. A kij fitted to these same
measurements removes most of that, but a value fitted to the data it is judged
on proves nothing about new mixtures.

PPR78 (Jaubert & Mutelet 2004) predicts kij(T) for Peng-Robinson from the
chemical groups of the two molecules, with universal group constants fitted
once to a large literature database. Nothing here is fitted to our data. Two
published constant sets are compared:

* ``ppr78_2004``: the original six-group table, Jaubert & Mutelet, Fluid Phase
  Equilibria 224 (2004) 285-304, Table 1. It was published eleven years before
  the measurements used here (May et al. 2015), so it cannot have seen them.
* ``eppr78``: the current global table, Jaubert et al., Fluid Phase Equilibria
  560 (2022) 113456 (CC BY 4.0). Its regression database may include the May et
  al. (2015) data, so it is reported as a second opinion, not a blind test.

kij(T) is

    kij = [ -1/2 sum_k sum_m (al_ik - al_jk)(al_im - al_jm) E_km(T)
            - (sqrt(a_i)/b_i - sqrt(a_j)/b_j)^2 ] / [ 2 sqrt(a_i a_j) / (b_i b_j) ]

    E_km(T) = A_km (298.15/T)^(B_km/A_km - 1)

with a_i = a_c,i alpha_i(T) in Pa m^6 mol^-2, b_i in m^3 mol^-1, A and B in Pa,
and al_ik the fraction of molecule i's groups that are group k. PPR78 uses the
PR78 kappa, identical to the engine's for omega < 0.491 (all five components
here). a_i and b_i come from the engine's own constants and functions.

Every state is solved with the production bubble and dew solvers (Newton off),
exactly as in the Module 17 validation and the kij studies, with the kij passed
through the engine's public ``binary_interactions`` argument. Nothing under
src/, data/ or docs/validation/ is written. ``--render-only`` rebuilds the report
from the committed CSV.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Final

from pvt_phase_simulator.eos.mixing_rules import (
    calculate_pure_component_mixture_parameters,
)
from pvt_phase_simulator.eos.saturation_pressure import (
    SaturationKind,
    SaturationStatus,
    calculate_saturation_pressure,
)
from pvt_phase_simulator.experimental_validation import (
    COMPONENT_OBJECTS,
    ExperimentalVLEPoint,
    load_experimental_vle_dataset,
)
from pvt_phase_simulator.fluid_models import Component, FluidMixture, MixtureComponent

DATASETS: Final = (
    (
        "data/experimental/may_2015_ch4_c2_ch4_c3_vle.csv",
        "data/experimental/may_2015_source_manifest.json",
    ),
    (
        "data/experimental/may_2015_butanes_vle.csv",
        "data/experimental/may_2015_butanes_manifest.json",
    ),
)
STATES_FILE: Final = "docs/investigations/ppr78_study.csv"
REPORT_FILE: Final = "docs/investigations/ppr78_study.md"
SYSTEM_NAMES: Final = {
    "ch4_c2": "methane + ethane",
    "ch4_c3": "methane + propane",
    "ch4_ic4": "methane + isobutane",
    "ch4_nc4": "methane + n-butane",
}

REFERENCE_TEMPERATURE_K: Final = 298.15
#: Groups of each component, as counts (Jaubert & Mutelet 2004, section 2).
COMPONENT_GROUPS: Final[Mapping[str, Mapping[str, int]]] = {
    "methane": {"CH4": 1},
    "ethane": {"C2H6": 1},
    "propane": {"CH3": 2, "CH2": 1},
    "isobutane": {"CH3": 3, "CH": 1},
    "n_butane": {"CH3": 2, "CH2": 2},
}
#: (A_kl, B_kl) in Pa for the group pairs these five components need.
#: ppr78_2004: Jaubert & Mutelet (2004) Table 1, as transcribed in torch-flash
#: (LGPL-2.1) data file ppr78-jaubert-mutelet-2004.yaml; checked here against the
#: paper's own Appendix A worked example (tests/test_ppr78_study.py).
#: eppr78: Jaubert et al. (2022), as transcribed in torch-flash
#: eppr78-privat-2022-40-group.yaml, and agreeing to the printed 0.1 MPa with
#: the 21-group tables reproduced on wiki.whitson.com/eos/bips/.
GROUP_CONSTANTS_PA: Final[
    Mapping[str, Mapping[frozenset[str], tuple[float, float]]]
] = {
    "ppr78_2004": {
        frozenset(("CH3", "CH2")): (74.81e6, 165.7e6),
        frozenset(("CH3", "CH")): (261.5e6, 388.8e6),
        frozenset(("CH3", "CH4")): (32.94e6, -35.00e6),
        frozenset(("CH3", "C2H6")): (8.579e6, -29.50e6),
        frozenset(("CH2", "CH")): (51.47e6, 79.61e6),
        frozenset(("CH2", "CH4")): (36.72e6, 108.4e6),
        frozenset(("CH2", "C2H6")): (31.23e6, 84.76e6),
        frozenset(("CH", "CH4")): (145.2e6, 301.6e6),
        frozenset(("CH", "C2H6")): (174.3e6, 352.1e6),
        frozenset(("CH4", "C2H6")): (13.04e6, 6.863e6),
    },
    "eppr78": {
        frozenset(("CH3", "CH2")): (65.54e6, 105.7e6),
        frozenset(("CH3", "CH")): (214.9e6, 294.9e6),
        frozenset(("CH3", "CH4")): (28.48e6, 20.25e6),
        frozenset(("CH3", "C2H6")): (3.775e6, 8.922e6),
        frozenset(("CH2", "CH")): (39.05e6, 41.59e6),
        frozenset(("CH2", "CH4")): (37.75e6, 74.81e6),
        frozenset(("CH2", "C2H6")): (29.85e6, 65.88e6),
        frozenset(("CH", "CH4")): (131.4e6, 157.5e6),
        frozenset(("CH", "C2H6")): (156.1e6, 96.77e6),
        frozenset(("CH4", "C2H6")): (9.951e6, 13.73e6),
    },
}
#: kij fitted to these same bubble pressures (kij_study_fit.json and
#: butane_study_fit.json); in-sample, shown only as the best a constant can do.
FIT_FILES: Final = (
    "docs/investigations/kij_study_fit.json",
    "docs/investigations/butane_study_fit.json",
)
MODELS: Final = ("zero", "ppr78_2004", "eppr78", "fitted")
MODEL_LABELS: Final = {
    "zero": "kij = 0 (validated default)",
    "ppr78_2004": "PPR78 (2004), predicted",
    "eppr78": "E-PPR78 (2022), predicted",
    "fitted": "constant kij fitted to these data",
}


# --- PPR78 ----------------------------------------------------------------------


def group_fractions(groups: Mapping[str, int]) -> dict[str, float]:
    total = sum(groups.values())
    return {group: count / total for group, count in groups.items()}


def group_double_sum(
    groups_i: Mapping[str, int],
    groups_j: Mapping[str, int],
    temperature_k: float,
    constants: Mapping[frozenset[str], tuple[float, float]],
) -> float:
    """-1/2 sum_k sum_l (al_ik - al_jk)(al_il - al_jl) E_kl(T), in Pa."""

    fraction_i = group_fractions(groups_i)
    fraction_j = group_fractions(groups_j)
    groups = sorted(set(fraction_i) | set(fraction_j))
    difference = {g: fraction_i.get(g, 0.0) - fraction_j.get(g, 0.0) for g in groups}
    total = 0.0
    for k in groups:
        for m in groups:
            if k == m:
                continue
            a_kl, b_kl = constants[frozenset((k, m))]
            energy = a_kl * (REFERENCE_TEMPERATURE_K / temperature_k) ** (
                b_kl / a_kl - 1.0
            )
            total += difference[k] * difference[m] * energy
    return -0.5 * total


def ppr78_kij_from_parameters(
    double_sum_pa: float, a_i: float, b_i: float, a_j: float, b_j: float
) -> float:
    """kij from the group double sum and the pure a(T) and b."""

    numerator = double_sum_pa - (math.sqrt(a_i) / b_i - math.sqrt(a_j) / b_j) ** 2
    return numerator / (2.0 * math.sqrt(a_i * a_j) / (b_i * b_j))


def ppr78_kij(
    component_i: str, component_j: str, temperature_k: float, model: str
) -> float:
    """PPR78 kij(T) with the engine's own pure-component a(T) and b."""

    parameters = [
        calculate_pure_component_mixture_parameters(
            MixtureComponent(COMPONENT_OBJECTS[name], 0.5), temperature_k
        )
        for name in (component_i, component_j)
    ]
    double_sum = group_double_sum(
        COMPONENT_GROUPS[component_i],
        COMPONENT_GROUPS[component_j],
        temperature_k,
        GROUP_CONSTANTS_PA[model],
    )
    return ppr78_kij_from_parameters(
        double_sum,
        parameters[0].a_alpha,
        parameters[0].b,
        parameters[1].a_alpha,
        parameters[1].b,
    )


def fitted_kij(root: Path) -> dict[str, float]:
    fitted: dict[str, float] = {}
    for name in FIT_FILES:
        fits = json.loads((root / name).read_text(encoding="utf-8"))["fits"]
        for system, fit in fits.items():
            fitted[system] = float(fit["optimum"])
    return fitted


# --- solving --------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Row:
    """One state, direction and kij model, with the engine's answer."""

    system_id: str
    point_id: str
    kind: str
    model: str
    kij: float
    temperature_k: float
    measured_pressure_pa: float
    pressure_u_pa: float
    status: str
    diagnostic_codes: str
    predicted_pressure_pa: float | None
    percent_error: float | None
    #: Bubble: predicted incipient-vapour methane fraction vs measured y.
    measured_other_methane: float
    predicted_other_methane: float | None
    other_methane_u: float | None


def _point_component(point: ExperimentalVLEPoint) -> Component:
    return COMPONENT_OBJECTS[point.component_ids[1]]


def solve(point: ExperimentalVLEPoint, kind: str, model: str, kij: float) -> Row:
    heavy = _point_component(point)
    methane = COMPONENT_OBJECTS[point.component_ids[0]]
    parent = (
        point.liquid_mole_fractions[0]
        if kind == "bubble"
        else point.vapor_mole_fractions[0]
    )
    other = (
        point.vapor_mole_fractions[0]
        if kind == "bubble"
        else point.liquid_mole_fractions[0]
    )
    result = calculate_saturation_pressure(
        FluidMixture(
            (MixtureComponent(methane, parent), MixtureComponent(heavy, 1.0 - parent))
        ),
        point.temperature_k,
        SaturationKind.BUBBLE_POINT if kind == "bubble" else SaturationKind.DEW_POINT,
        binary_interactions=(
            None
            if kij == 0.0
            else {(methane.name, heavy.name): kij, (heavy.name, methane.name): kij}
        ),
    )
    converged = (
        result.status is SaturationStatus.CONVERGED and result.pressure_pa is not None
    )
    pressure = result.pressure_pa if converged else None
    u_heavy = point.vapor_expanded_uncertainties[1]
    return Row(
        system_id=point.system_id,
        point_id=point.source_point_id,
        kind=kind,
        model=model,
        kij=kij,
        temperature_k=point.temperature_k,
        measured_pressure_pa=point.pressure_pa,
        pressure_u_pa=point.pressure_expanded_uncertainty_pa or 0.0,
        status=result.status.value,
        diagnostic_codes="|".join(sorted({item.code for item in result.diagnostics})),
        predicted_pressure_pa=pressure,
        percent_error=(
            None
            if pressure is None
            else 100.0 * (pressure - point.pressure_pa) / point.pressure_pa
        ),
        measured_other_methane=other,
        predicted_other_methane=(
            result.incipient_composition[0] if converged else None
        ),
        other_methane_u=u_heavy if kind == "bubble" else None,
    )


def _task(task: tuple[ExperimentalVLEPoint, str, str, float]) -> Row:
    return solve(*task)


def points(root: Path) -> list[ExperimentalVLEPoint]:
    loaded: list[ExperimentalVLEPoint] = []
    for data, manifest in DATASETS:
        loaded.extend(
            load_experimental_vle_dataset(root / data, root / manifest).points
        )
    return loaded


def model_kij(
    point: ExperimentalVLEPoint, model: str, fitted: Mapping[str, float]
) -> float:
    if model == "zero":
        return 0.0
    if model == "fitted":
        return fitted[point.system_id]
    return ppr78_kij(*point.component_ids, point.temperature_k, model)


def compute(root: Path, workers: int) -> list[Row]:
    fitted = fitted_kij(root)
    tasks = [
        (point, kind, model, model_kij(point, model, fitted))
        for point in points(root)
        for model in MODELS
        for kind in ("bubble", "dew")
    ]
    if workers <= 1:
        return [_task(task) for task in tasks]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_task, tasks, chunksize=4))


FIELDS: Final = tuple(Row.__dataclass_fields__)


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return repr(value)
    return str(value)


def write_rows(root: Path, rows: Iterable[Row]) -> None:
    with (root / STATES_FILE).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(FIELDS)
        for row in rows:
            data = asdict(row)
            writer.writerow([_cell(data[name]) for name in FIELDS])


def read_rows(root: Path) -> list[dict[str, str]]:
    with (root / STATES_FILE).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


# --- report ---------------------------------------------------------------------


def _float(text: str) -> float | None:
    return None if text == "" else float(text)


def bubble_metrics(rows: Sequence[Mapping[str, str]]) -> dict[str, float | int]:
    """AARD, bias, worst error, within-U count and y error over converged states."""

    errors = [float(r["percent_error"]) for r in rows if r["percent_error"]]
    within = sum(
        1
        for r in rows
        if r["predicted_pressure_pa"]
        and abs(float(r["predicted_pressure_pa"]) - float(r["measured_pressure_pa"]))
        <= float(r["pressure_u_pa"])
    )
    y_errors = [
        abs(float(r["predicted_other_methane"]) - float(r["measured_other_methane"]))
        for r in rows
        if r["predicted_other_methane"]
    ]
    y_within = sum(
        1
        for r in rows
        if r["predicted_other_methane"]
        and r["other_methane_u"]
        and abs(
            float(r["predicted_other_methane"]) - float(r["measured_other_methane"])
        )
        <= float(r["other_methane_u"])
    )
    return {
        "n": len(rows),
        "converged": len(errors),
        "aard": sum(abs(e) for e in errors) / len(errors) if errors else math.nan,
        "bias": sum(errors) / len(errors) if errors else math.nan,
        "worst": max(errors, key=abs) if errors else math.nan,
        "within_u": within,
        "y_mean_abs": sum(y_errors) / len(y_errors) if y_errors else math.nan,
        "y_within_u": y_within,
    }


def dew_metrics(rows: Sequence[Mapping[str, str]]) -> dict[str, float | int]:
    errors = [float(r["percent_error"]) for r in rows if r["percent_error"]]
    multiple = sum(
        1 for r in rows if "MULTIPLE_SATURATION_ROOTS" in r["diagnostic_codes"]
    )
    return {
        "n": len(rows),
        "converged": len(errors),
        "multiple": multiple,
        "aard": sum(abs(e) for e in errors) / len(errors) if errors else math.nan,
    }


def kij_range(rows: Sequence[Mapping[str, str]]) -> str:
    values = sorted({float(r["kij"]) for r in rows})
    if values[0] == values[-1]:
        return f"{values[0]:+.4f}"
    return f"{values[0]:+.4f} to {values[-1]:+.4f}"


def select(
    rows: Sequence[Mapping[str, str]], system: str, kind: str, model: str
) -> list[Mapping[str, str]]:
    return [
        r
        for r in rows
        if r["system_id"] == system and r["kind"] == kind and r["model"] == model
    ]


def common_points(rows: Sequence[Mapping[str, str]], system: str) -> set[str]:
    """States whose bubble pressure converged for every kij model."""

    sets = [
        {r["point_id"] for r in select(rows, system, "bubble", m) if r["percent_error"]}
        for m in MODELS
    ]
    return set.intersection(*sets)


def summary(
    rows: Sequence[Mapping[str, str]],
) -> dict[str, dict[str, dict[str, object]]]:
    out: dict[str, dict[str, dict[str, object]]] = {}
    for system in SYSTEM_NAMES:
        out[system] = {}
        common = common_points(rows, system)
        for model in MODELS:
            bubble = select(rows, system, "bubble", model)
            shared = [
                abs(float(r["percent_error"]))
                for r in bubble
                if r["point_id"] in common
            ]
            out[system][model] = {
                "kij": kij_range(bubble),
                "common_n": len(common),
                "common_aard": sum(shared) / len(shared),
                "bubble": bubble_metrics(bubble),
                "dew": dew_metrics(select(rows, system, "dew", model)),
            }
    return out


def _pct(value: object, signed: bool = False) -> str:
    number = float(value)  # type: ignore[arg-type]
    if math.isnan(number):
        return "n/a"
    return f"{number:+.2f} %" if signed else f"{number:.2f} %"


def render(root: Path) -> str:
    rows = read_rows(root)
    table = summary(rows)
    lines = [
        "# A predicted kij (PPR78) against the measured data",
        "",
        "Generated by `python -m tools.run_ppr78_study`; the numbers are checked by",
        "`tests/test_ppr78_study.py`. Read-only: no engine, data or validation file",
        "is changed, and no kij is applied anywhere in the app.",
        "",
        "## Question",
        "",
        "With kij = 0, Peng–Robinson is about 1 % off for the bubble pressure of",
        "methane + ethane and methane + propane, and 3.4–3.6 % off for methane +",
        "the butanes. Fitting kij to these same measurements removes most of that,",
        "but a number fitted to the data it is judged on is not evidence. PPR78",
        "predicts kij from the chemical groups of the two molecules and the",
        "temperature, with constants published before (2004) or independently of",
        "this study. Nothing is fitted here.",
        "",
        "## Bubble pressure (all 76 states)",
        "",
        "AARD is the mean absolute pressure error over converged states. *Within U*",
        "counts states whose error is inside the paper's 95 % expanded uncertainty.",
        "*y error* is the mean absolute difference in the methane fraction of the",
        "first vapour bubble, against the measured vapour. *AARD, shared states*",
        "uses only the states every model solved, so that a model is not credited",
        "for skipping a hard state.",
        "",
        "| System | kij model | kij used | Converged | AARD | AARD, shared states "
        "| Bias | Worst | Within U | y error | y within U |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for system, name in SYSTEM_NAMES.items():
        for model in MODELS:
            entry = table[system][model]
            bubble = entry["bubble"]
            assert isinstance(bubble, dict)
            lines.append(
                f"| {name} | {MODEL_LABELS[model]} | {entry['kij']} | "
                f"{bubble['converged']}/{bubble['n']} | {_pct(bubble['aard'])} | "
                f"{_pct(entry['common_aard'])} (n={entry['common_n']}) | "
                f"{_pct(bubble['bias'], True)} | {_pct(bubble['worst'], True)} | "
                f"{bubble['within_u']}/{bubble['n']} | {bubble['y_mean_abs']:.4f} | "
                f"{bubble['y_within_u']}/{bubble['n']} |"
            )
    lines += [
        "",
        "## Dew pressure",
        "",
        "| System | kij model | Unique dew pressure | Several roots "
        "| AARD of unique ones |",
        "|---|---|---|---|---|",
    ]
    for system, name in SYSTEM_NAMES.items():
        for model in MODELS:
            dew = table[system][model]["dew"]
            assert isinstance(dew, dict)
            lines.append(
                f"| {name} | {MODEL_LABELS[model]} | {dew['converged']}/{dew['n']} | "
                f"{dew['multiple']} | {_pct(dew['aard'])} |"
            )
    lines += ["", *conclusions(table), ""]
    lines += [
        "## Sources and checks",
        "",
        "- PPR78: J.-N. Jaubert and F. Mutelet, *Fluid Phase Equilibria* 224 (2004)",
        "  285–304, doi:10.1016/j.fluid.2004.06.059, Table 1 and Eq. (5).",
        "- E-PPR78: J.-N. Jaubert et al., *Fluid Phase Equilibria* 560 (2022)",
        "  113456, doi:10.1016/j.fluid.2022.113456 (CC BY 4.0).",
        "- The constants were read from the torch-flash project's transcriptions",
        "  (LGPL-2.1), not from the papers themselves. The 2004 set is checked",
        "  against the paper's Appendix A worked example (propane + n-butane at",
        "  303.15 K: double sum 2.036 MPa, kij 0.0028). The 2022 set agrees with the",
        "  21-group tables reproduced on wiki.whitson.com/eos/bips/ to the 0.1 MPa",
        "  printed there. Checking every constant against the papers needs the",
        "  papers' PDFs, which were not downloaded.",
        "- Measurements: May et al. (2015), the Module 17 record; the same states",
        "  and production solver settings as the validation and the kij studies.",
        "- The E-PPR78 regression database may include May et al. (2015), so only",
        "  the 2004 set is a blind test of these data.",
    ]
    return "\n".join(lines) + "\n"


def conclusions(table: Mapping[str, Mapping[str, Mapping[str, object]]]) -> list[str]:
    def aard(system: str, model: str) -> float:
        return float(table[system][model]["common_aard"])  # type: ignore[arg-type]

    lines = [
        "## What it shows",
        "",
        "Comparisons use the shared-state AARD.",
        "",
    ]
    for model in ("ppr78_2004", "eppr78"):
        better = [s for s in SYSTEM_NAMES if aard(s, model) < aard(s, "zero")]
        worse = [s for s in SYSTEM_NAMES if aard(s, model) >= aard(s, "zero")]
        text = (
            f"- **{MODEL_LABELS[model]}** lowers the bubble-pressure AARD for "
            f"{len(better)} of 4 systems"
        )
        if better:
            text += (
                " ("
                + "; ".join(
                    f"{SYSTEM_NAMES[s]} {aard(s, 'zero'):.2f} → {aard(s, model):.2f} %"
                    for s in better
                )
                + ")"
            )
        if worse:
            text += ", and not for " + "; ".join(
                f"{SYSTEM_NAMES[s]} ({aard(s, 'zero'):.2f} → {aard(s, model):.2f} %)"
                for s in worse
            )
        lines.append(text + ".")
    lines += [
        "- The fitted constant is the in-sample floor for a single kij; a predicted "
        "kij close to it is good, one far from it is not.",
        "- With a predicted kij, two high-pressure states (methane + ethane 013 at "
        "243.6 K and 6.885 MPa; methane + n-butane 008 at 244.48 K and 10.132 MPa) "
        "get no bubble pressure. The engine reports them as inconclusive "
        "(SATURATION_INNER_MAXIMUM, SATURATION_ROOT_UNBRACKETED), which is what "
        "happens when the larger kij lowers the top of the model's two-phase "
        "region below the measured pressure. They are not counted as results.",
        "- No published kij improves all four systems. kij = 0 stays the validated "
        "default; PPR78 (2004) is the better choice only for methane + the butanes.",
    ]
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--render-only", action="store_true")
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if not arguments.render_only:
        write_rows(root, compute(root, arguments.workers))
    (root / REPORT_FILE).write_text(render(root), encoding="utf-8", newline="\n")
    print(f"wrote {STATES_FILE} and {REPORT_FILE}")


if __name__ == "__main__":
    main()
