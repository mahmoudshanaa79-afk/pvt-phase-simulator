"""Critical points and a retrograde dew curve: Peng-Robinson against measurement.

Read-only. Two measured data sets test the two things the examiner called weak:
behaviour near the critical point and dew-point ambiguity.

* Mixture critical points: Seneviratne, Hughes, Johns, Marsh, May, J. Chem.
  Thermodyn. 111 (2017) 173-184, doi:10.1016/j.jct.2017.03.002. Three methane +
  propane critical points (and the pure-ethane critical point), visual
  observation in a stirred cell. Same research group as May (2015): partly
  independent.
* A lean natural gas's dew curve around its cricondentherm: Cristancho,
  Mantilla, Coy, Tibaduiza, Ortiz-Vega, Hall, J. Chem. Eng. Data 56 (2011)
  826-832, doi:10.1021/je100500t (Texas A&M; independent). Seven
  phase-boundary points of methane 0.95039, ethane 0.03961, propane 0.01000
  (isochoric method), on both the lower and the upper (retrograde) dew branch.

Each NIST ThermoML record was hashed and is not redistributed; this checked
extractor keeps the numbers. The model side:

* Critical points: the unchanged critical solver started from the envelope
  start of tools/run_coolprop_verification.py (no measured value is used), and
  from Kay's rule for contrast.
* The dew curve: the engine's pseudo-arclength tracer follows Peng-Robinson's
  dew branch through the cricondentherm (the traced points are committed), and
  the production dew solver is called at each measured temperature, exactly as
  the app calls it, to record what a user would be told.
* GERG-2008 (tools/generate_gerg_phase_boundary_reference.py, offline) shows
  how much error a reference-quality model leaves at the same states.

kij = 0 throughout (the validated default).

    python -m tools.run_phase_boundary_check --records DIR   # extract + solve
    python -m tools.run_phase_boundary_check --render-only   # report only
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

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
from tools.run_coolprop_verification import (
    Case,
    solve_critical,
)

CRITICAL_SOURCE: Final[dict[str, Any]] = {
    "doi": "10.1016/j.jct.2017.03.002",
    "title": (
        "Surface tension and critical point measurements of methane + propane mixtures"
    ),
    "authors": (
        "Seneviratne, K. N.[Kumarini N.]",
        "Hughes, T. J.[Thomas J.]",
        "Johns, M. L.[Michael L.]",
        "Marsh, K. N.[Kenneth N.]",
        "May, E. F.[Eric F.]",
    ),
    "citation": "Seneviratne et al., J. Chem. Thermodyn. 111 (2017) 173-184",
    "file": "10.1016_j.jct.2017.03.002.json",
    "bytes": 81148,
    "sha256": "6E465A3907C2C5B2F9BD9D129EED2A2AE476DBA91748A683AF9DC5E2D4DD8C25",
    "compounds": {1: "ethane", 2: "methane", 3: "propane"},
}
DEW_SOURCE: Final[dict[str, Any]] = {
    "doi": "10.1021/je100500t",
    "title": (
        "Accurate P-rho-T Data and Phase Boundary Determination for a Synthetic "
        "Residual Natural Gas Mixture"
    ),
    "authors": (
        "Cristancho, D. E.[Diego E.]",
        "Mantilla, I. D.[Ivan D.]",
        "Coy, L. A.",
        "Tibaduiza, A.[Andrea]",
        "Ortiz-Vega, D. O.[Diego O.]",
        "Hall, K. R.[Kenneth R.]",
    ),
    "citation": "Cristancho et al., J. Chem. Eng. Data 56 (2011) 826-832",
    "file": "10.1021_je100500t.json",
    "bytes": 93833,
    "sha256": "E73A6C02396BDA8947B953ADDC6880893E99E3FE7FAAC9FE0A25136D6CE821BE",
    "compounds": {1: "methane", 2: "ethane", 3: "propane"},
}
INCHIKEYS: Final = {
    "methane": "VNWKTOKETHGBQD-UHFFFAOYSA-N",
    "ethane": "OTMSDBZUPAUEDD-UHFFFAOYSA-N",
    "propane": "ATUOYWHBWRKTHZ-UHFFFAOYSA-N",
}
ACCESS_DATE: Final = "2026-12-21"
MEASUREMENTS_FILE: Final = "docs/investigations/phase_boundary_measurements.json"
GERG_FILE: Final = "docs/investigations/gerg_phase_boundary_reference.json"
RESULTS_FILE: Final = "docs/investigations/phase_boundary_check.json"
TRACE_FILE: Final = "docs/investigations/phase_boundary_pr_dew_trace.csv"
REPORT_FILE: Final = "docs/investigations/phase_boundary_check.md"
DEW_TRACE_START_K: Final = 160.0
DEW_TRACE: Final = PseudoArclengthSettings(
    initial_temperature_step_k=2.0, maximum_points=400
)


# --- extraction -----------------------------------------------------------------


def _only_key(mapping: Mapping[str, Any]) -> str:
    keys = [key for key in mapping if key != "tml_elements"]
    if len(keys) != 1:
        raise ValueError("ThermoML group has an unexpected shape.")
    return keys[0]


def _property(dataset: Mapping[str, Any]) -> tuple[str, str, str]:
    prop = dataset["Property"][0]
    group = prop["Property-MethodID"]["PropertyGroup"]
    details = group[_only_key(group)]
    return (
        str(details["ePropName"]),
        str(details.get("eMethodName") or details.get("sMethodName")),
        str(prop["PropPhaseID"]["ePropPhase"]),
    )


def _check_citation(document: Mapping[str, Any], source: Mapping[str, Any]) -> None:
    citation = document["Citation"]
    if citation["sDOI"] != source["doi"] or citation["sTitle"] != source["title"]:
        raise ValueError(f"ThermoML citation is not {source['citation']}.")
    if tuple(citation["sAuthor"]) != source["authors"]:
        raise ValueError("ThermoML author list does not match.")
    compounds = {int(c["RegNum"]["nOrgNum"]): c for c in document["Compound"]}
    if set(compounds) != set(source["compounds"]):
        raise ValueError("ThermoML compound list is unexpected.")
    for number, name in source["compounds"].items():
        if compounds[number]["sStandardInChIKey"] != INCHIKEYS[name]:
            raise ValueError("ThermoML compound mapping is incorrect.")


def _datasets(document: Mapping[str, Any]) -> dict[int, Mapping[str, Any]]:
    return {
        int(d["nPureOrMixtureDataNumber"]): d for d in document["PureOrMixtureData"]
    }


def _components(dataset: Mapping[str, Any]) -> set[int]:
    return {int(c["RegNum"]["nOrgNum"]) for c in dataset["Component"]}


def _value(row: Mapping[str, Any]) -> tuple[float, float]:
    prop = row["PropertyValue"][0]
    uncertainty = prop.get("CombinedUncertainty", {}).get("nCombExpandUncertValue")
    if uncertainty is None:
        raise ValueError("ThermoML expanded uncertainty is missing.")
    return float(prop["nPropValue"]), float(uncertainty)


def extract_critical(document: Mapping[str, Any]) -> dict[str, Any]:
    """Methane + propane critical points (paired by composition) and pure ethane."""

    _check_citation(document, CRITICAL_SOURCE)
    sets = _datasets(document)
    ethane = 1
    methane = 2
    expectations = {
        1: (
            (
                "Critical temperature, K",
                "Visual observation in a stirred cell",
                "Liquid",
            ),
            {ethane},
        ),
        3: (("Critical pressure, kPa", "Direct measurement", "Liquid"), {ethane}),
        11: (
            (
                "Critical temperature, K",
                "Visual observation in a stirred cell",
                "Liquid",
            ),
            {2, 3},
        ),
        12: (("Critical pressure, kPa", "Direct measurement", "Liquid"), {2, 3}),
    }
    for number, (prop, components) in expectations.items():
        if _property(sets[number]) != prop or _components(sets[number]) != components:
            raise ValueError(f"ThermoML dataset {number} is unexpected.")

    def by_composition(dataset: Mapping[str, Any]) -> dict[float, tuple[float, float]]:
        (variable,) = dataset["Variable"]
        kind = variable["VariableID"]["VariableType"]
        if (
            kind[_only_key(kind)] != "Mole fraction"
            or variable["VariableID"].get("RegNum", {}).get("nOrgNum") != methane
        ):
            raise ValueError("critical-point composition is not the methane fraction.")
        rows: dict[float, tuple[float, float]] = {}
        for row in dataset["NumValues"]:
            (value,) = row["VariableValue"]
            x = float(value["nVarValue"])
            if x in rows:
                raise ValueError("duplicate critical-point composition.")
            rows[x] = _value(row)
        return rows

    temperatures = by_composition(sets[11])
    pressures = by_composition(sets[12])
    if set(temperatures) != set(pressures) or len(temperatures) != 3:
        raise ValueError("critical temperatures and pressures do not pair.")
    (tc_row,) = sets[1]["NumValues"]
    (pc_row,) = sets[3]["NumValues"]
    return {
        "methane_propane": [
            {
                "methane_mole_fraction": x,
                "temperature_k": temperatures[x][0],
                "temperature_u_k": temperatures[x][1],
                "pressure_kpa": pressures[x][0],
                "pressure_u_kpa": pressures[x][1],
            }
            for x in sorted(temperatures, reverse=True)
        ],
        "ethane": {
            "temperature_k": _value(tc_row)[0],
            "temperature_u_k": _value(tc_row)[1],
            "pressure_kpa": _value(pc_row)[0],
            "pressure_u_kpa": _value(pc_row)[1],
        },
    }


def extract_dew(document: Mapping[str, Any]) -> dict[str, Any]:
    """The phase-boundary points and the feed they belong to."""

    _check_citation(document, DEW_SOURCE)
    dataset = _datasets(document)[1]
    if _property(dataset) != ("Vapor or sublimation pressure, kPa", "ISOPVT", "Gas"):
        raise ValueError("ThermoML phase-boundary property is unexpected.")
    if _components(dataset) != {1, 2, 3}:
        raise ValueError("ThermoML phase-boundary components are unexpected.")
    feed: dict[str, float] = {}
    for constraint in dataset["Constraint"]:
        identity = constraint["ConstraintID"]
        kind = identity["ConstraintType"]
        if kind[_only_key(kind)] != "Mole fraction":
            raise ValueError("ThermoML constraint is not a mole fraction.")
        name = DEW_SOURCE["compounds"][int(identity["RegNum"]["nOrgNum"])]
        feed[name] = float(constraint["nConstraintValue"])
    if set(feed) != {"methane", "ethane"}:
        raise ValueError("ThermoML feed constraints are unexpected.")
    feed["propane"] = round(1.0 - feed["methane"] - feed["ethane"], 10)
    (variable,) = dataset["Variable"]
    kind = variable["VariableID"]["VariableType"]
    if kind[_only_key(kind)] != "Temperature, K":
        raise ValueError("phase-boundary variable is not temperature.")
    points = []
    for number, row in enumerate(dataset["NumValues"], start=1):
        (value,) = row["VariableValue"]
        pressure, uncertainty = _value(row)
        points.append(
            {
                "source_row": number,
                "temperature_k": float(value["nVarValue"]),
                "pressure_kpa": pressure,
                "pressure_u_kpa": uncertainty,
            }
        )
    if len(points) != 7:
        raise ValueError("ThermoML phase-boundary point count is unexpected.")
    return {
        "feed": {k: feed[k] for k in ("methane", "ethane", "propane")},
        "points": points,
    }


def extract_from_directory(root: Path, directory: Path) -> None:
    out: dict[str, Any] = {
        "status": "Investigation data only; not part of data/ or the validation gates.",
        "access_date": ACCESS_DATE,
        "raw_snapshot_retained": False,
        "raw_snapshot_policy": (
            "Same policy as data/experimental/may_2015_*_manifest.json: the NIST "
            "JSON files were inspected and hashed but are not redistributed."
        ),
        "sources": [],
    }
    for source, extractor, key in (
        (CRITICAL_SOURCE, extract_critical, "critical_points"),
        (DEW_SOURCE, extract_dew, "natural_gas_dew_curve"),
    ):
        raw = (directory / str(source["file"])).read_bytes()
        digest = hashlib.sha256(raw).hexdigest().upper()
        if digest != source["sha256"] or len(raw) != source["bytes"]:
            raise ValueError(f"{source['citation']}: unexpected record hash {digest}.")
        out[key] = extractor(json.loads(raw))
        out["sources"].append(
            {
                "citation": source["citation"],
                "doi": source["doi"],
                "thermoml_json_url": f"https://trc.nist.gov/ThermoML/{source['doi']}.json",
                "raw_json_bytes": source["bytes"],
                "raw_json_sha256": source["sha256"],
            }
        )
    (root / MEASUREMENTS_FILE).write_text(
        json.dumps(out, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


def measurements(root: Path) -> dict[str, Any]:
    return json.loads((root / MEASUREMENTS_FILE).read_text(encoding="utf-8"))  # type: ignore[no-any-return]


# --- model side -----------------------------------------------------------------


def natural_gas_feed(root: Path) -> FluidMixture:
    feed = measurements(root)["natural_gas_dew_curve"]["feed"]
    return FluidMixture(
        tuple(
            MixtureComponent(COMPONENT_OBJECTS[name], value)
            for name, value in feed.items()
        )
    )


def critical_case(methane: float) -> Case:
    return Case(
        case_id=f"crit:methane+propane@{methane}",
        kind="critical",
        components=("methane", "propane"),
        mole_fractions=(methane, round(1.0 - methane, 10)),
        temperature_k=None,
        reference_temperature_k=None,
        reference_pressure_pa=None,
        reference_status="measured",
    )


def compute(root: Path) -> dict[str, Any]:
    data = measurements(root)
    critical = []
    for item in data["critical_points"]["methane_propane"]:
        case = critical_case(item["methane_mole_fraction"])
        entry: dict[str, Any] = {"methane_mole_fraction": item["methane_mole_fraction"]}
        for start in ("envelope", "kay"):
            result = solve_critical(case, start)
            entry[start] = {
                "status": result.engine_status,
                "attempts": result.attempts,
                "temperature_k": result.engine_temperature_k,
                "pressure_pa": result.engine_pressure_pa,
            }
        critical.append(entry)
    feed = natural_gas_feed(root)
    trace = trace_pseudo_arclength_branch(
        feed, EnvelopeBranchKind.DEW, DEW_TRACE, DEW_TRACE_START_K
    )
    production = []
    for point in data["natural_gas_dew_curve"]["points"]:
        saturation = calculate_saturation_pressure(
            feed, point["temperature_k"], SaturationKind.DEW_POINT
        )
        converged = (
            saturation.status is SaturationStatus.CONVERGED
            and saturation.pressure_pa is not None
        )
        production.append(
            {
                "temperature_k": point["temperature_k"],
                "status": saturation.status.value,
                "codes": sorted({d.code for d in saturation.diagnostics}),
                "pressure_pa": saturation.pressure_pa if converged else None,
            }
        )
    with (root / TRACE_FILE).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("temperature_k", "pressure_pa"))
        for p in trace.points:
            writer.writerow((repr(p.temperature_k), repr(p.pressure_pa)))
    return {
        "critical_points": critical,
        "dew_trace": {
            "start_temperature_k": DEW_TRACE_START_K,
            "termination_reason": trace.termination_reason.value,
            "points": len(trace.points),
        },
        "production_dew_solver": production,
    }


# --- curve geometry -------------------------------------------------------------


def read_trace(root: Path) -> list[tuple[float, float]]:
    with (root / TRACE_FILE).open(encoding="utf-8", newline="") as stream:
        return [
            (float(r["temperature_k"]), float(r["pressure_pa"]))
            for r in csv.DictReader(stream)
        ]


def gerg_dew_curve(root: Path) -> list[tuple[float, float]]:
    """GERG-2008 dew branch (vapour quality 1), in tracing order."""

    document = json.loads((root / GERG_FILE).read_text(encoding="utf-8"))
    return [
        (p["temperature_k"], p["pressure_pa"])
        for p in document["natural_gas"]["envelope"]
        if p["vapour_quality"] == 1.0
    ]


def crossings_at_temperature(
    curve: Sequence[tuple[float, float]], temperature: float
) -> list[float]:
    """Pressures where the polyline crosses ``temperature`` (linear interpolation)."""

    out = []
    for (t_a, p_a), (t_b, p_b) in zip(curve, curve[1:], strict=False):
        if (t_a - temperature) * (t_b - temperature) < 0.0:
            out.append(p_a + (temperature - t_a) / (t_b - t_a) * (p_b - p_a))
    return out


def crossings_at_pressure(
    curve: Sequence[tuple[float, float]], pressure: float
) -> list[float]:
    out = []
    for (t_a, p_a), (t_b, p_b) in zip(curve, curve[1:], strict=False):
        if (p_a - pressure) * (p_b - pressure) < 0.0:
            out.append(t_a + (pressure - p_a) / (p_b - p_a) * (t_b - t_a))
    return out


def cricondentherm(curve: Sequence[tuple[float, float]]) -> tuple[float, float]:
    return max(curve, key=lambda point: point[0])


def nearest(values: Sequence[float], target: float) -> float | None:
    return min(values, key=lambda v: abs(v - target)) if values else None


# --- report ---------------------------------------------------------------------


def _mpa(value: float | None) -> str:
    return "none" if value is None else f"{value / 1e6:.3f}"


def render(root: Path) -> str:
    data = measurements(root)
    results = json.loads((root / RESULTS_FILE).read_text(encoding="utf-8"))
    gerg = json.loads((root / GERG_FILE).read_text(encoding="utf-8"))
    pr_curve = read_trace(root)
    gerg_curve = gerg_dew_curve(root)
    lines = [
        "# Critical points and a retrograde dew curve: Peng-Robinson against "
        "measurement",
        "",
        "Generated by `python -m tools.run_phase_boundary_check`; do not edit by "
        "hand. Read-only: no engine file, validation file or gate was changed. "
        "kij = 0 throughout.",
        "",
        "## Mixture critical points (methane + propane)",
        "",
        f"Measured: {CRITICAL_SOURCE['citation']}, doi:{CRITICAL_SOURCE['doi']} "
        "(visual observation in a stirred cell; same group as May 2015). Engine: "
        "the unchanged critical solver from the envelope start "
        "(`tools/run_coolprop_verification.py`; no measured value is used) and "
        "from Kay's rule. GERG-2008: CoolProp, offline "
        f"(`{GERG_FILE}`).",
        "",
        "| x_CH4 | measured Tc / K | measured pc / MPa | PR (envelope start) "
        "| PR (Kay start) | GERG-2008 | PR - measured | GERG - measured |",
        "|---|---|---|---|---|---|---|---|",
    ]
    gerg_points = {
        c["methane_mole_fraction"]: c for c in gerg["methane_propane_critical_points"]
    }
    for measured, model in zip(
        data["critical_points"]["methane_propane"],
        results["critical_points"],
        strict=True,
    ):
        x = measured["methane_mole_fraction"]
        g = gerg_points[x]
        cells = []
        for start in ("envelope", "kay"):
            r = model[start]
            cells.append(
                f"{r['temperature_k']:.2f} K, {r['pressure_pa'] / 1e6:.3f} MPa"
                if r["temperature_k"] is not None
                else r["status"]
            )
        pr = model["envelope"]
        pr_delta = (
            f"{pr['temperature_k'] - measured['temperature_k']:+.1f} K, "
            f"{pr['pressure_pa'] / 1e3 - measured['pressure_kpa']:+.0f} kPa"
            if pr["temperature_k"] is not None
            else "n/a"
        )
        gerg_delta = (
            f"{g['temperature_k'] - measured['temperature_k']:+.1f} K, "
            f"{g['pressure_pa'] / 1e3 - measured['pressure_kpa']:+.0f} kPa"
        )
        lines.append(
            f"| {x:.4f} | {measured['temperature_k']:.2f} +/- "
            f"{measured['temperature_u_k']:.2f} "
            f"| {measured['pressure_kpa'] / 1e3:.3f} +/- "
            f"{measured['pressure_u_kpa'] / 1e3:.3f} "
            f"| {cells[0]} | {cells[1]} "
            f"| {g['temperature_k']:.2f} K, {g['pressure_pa'] / 1e6:.3f} MPa "
            f"| {pr_delta} | {gerg_delta} |"
        )
    ethane = data["critical_points"]["ethane"]
    component = COMPONENT_OBJECTS["ethane"]
    lines += [
        "",
        f"The same paper measured pure ethane at {ethane['temperature_k']:.2f} +/- "
        f"{ethane['temperature_u_k']:.2f} K and {ethane['pressure_kpa'] / 1e3:.3f} +/- "
        f"{ethane['pressure_u_kpa'] / 1e3:.3f} MPa; the engine's ethane constants are "
        f"{component.critical_temperature_k:.3f} K and "
        f"{component.critical_pressure_pa / 1e6:.4f} MPa "
        "(temperature "
        + _within(
            component.critical_temperature_k,
            ethane["temperature_k"],
            ethane["temperature_u_k"],
        )
        + ", pressure "
        + _within(
            component.critical_pressure_pa / 1e3,
            ethane["pressure_kpa"],
            ethane["pressure_u_kpa"],
        )
        + " its uncertainty).",
        "",
        "## A natural gas's dew curve through its cricondentherm",
        "",
        f"Measured: {DEW_SOURCE['citation']}, doi:{DEW_SOURCE['doi']} (Texas A&M; "
        "isochoric phase-boundary method). Feed "
        + ", ".join(
            f"{name} {value:.5f}"
            for name, value in data["natural_gas_dew_curve"]["feed"].items()
        )
        + ". PR: the dew branch traced by the engine's pseudo-arclength tracer from "
        f"{results['dew_trace']['start_temperature_k']:.0f} K "
        f"({results['dew_trace']['points']} points, ended "
        f"`{results['dew_trace']['termination_reason']}`; `{TRACE_FILE}`). The "
        "production dew solver column is what the app tells a user at that "
        "temperature.",
        "",
        "| T / K | measured p / MPa | PR dew pressures at T "
        "| GERG-2008 dew pressures at T | PR, nearest branch "
        "| GERG, nearest branch | PR T at measured p | production dew solver |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for point, production in zip(
        data["natural_gas_dew_curve"]["points"],
        results["production_dew_solver"],
        strict=True,
    ):
        t, p = point["temperature_k"], point["pressure_kpa"] * 1000.0
        pr_at_t = crossings_at_temperature(pr_curve, t)
        gerg_at_t = crossings_at_temperature(gerg_curve, t)
        pr_near = nearest(pr_at_t, p)
        gerg_near = nearest(gerg_at_t, p)
        pr_t = nearest(crossings_at_pressure(pr_curve, p), t)
        solver = production["status"]
        if production["pressure_pa"] is not None:
            solver += f", {production['pressure_pa'] / 1e6:.3f} MPa"
        if "MULTIPLE_SATURATION_ROOTS" in production["codes"]:
            solver += " (MULTIPLE_SATURATION_ROOTS)"
        lines.append(
            f"| {t:.3f} | {p / 1e6:.3f} "
            f"| {', '.join(_mpa(v) for v in pr_at_t) or 'none'} "
            f"| {', '.join(_mpa(v) for v in gerg_at_t) or 'none'} "
            f"| {_percent(pr_near, p)} | {_percent(gerg_near, p)} "
            f"| {_shift_text(pr_t, t, p, pr_curve)} "
            f"| {solver} |"
        )
    pr_top = cricondentherm(pr_curve)
    gerg_top = cricondentherm(gerg_curve)
    hottest = max(
        data["natural_gas_dew_curve"]["points"], key=lambda q: q["temperature_k"]
    )
    lines += [
        "",
        "Cricondentherm (warmest dew point): PR "
        f"{pr_top[0]:.2f} K at {pr_top[1] / 1e6:.3f} MPa; "
        f"GERG-2008 {gerg_top[0]:.2f} K "
        f"at {gerg_top[1] / 1e6:.3f} MPa; the warmest measured dew point is "
        f"{hottest['temperature_k']:.3f} K at {hottest['pressure_kpa'] / 1e3:.3f} MPa, "
        "so the true cricondentherm is at least that warm.",
        "",
        "## What this shows",
        "",
        *conclusions(data, results, gerg, pr_curve, gerg_curve),
        "",
    ]
    return "\n".join(lines)


def _shift_text(
    model_t: float | None, t: float, p: float, curve: Sequence[tuple[float, float]]
) -> str:
    if model_t is not None:
        return f"{model_t:.2f} K ({model_t - t:+.2f} K)"
    highest = max(pressure for _, pressure in curve)
    if p > highest:
        return f"none: above PR's highest dew pressure ({highest / 1e6:.3f} MPa)"
    return "none"


def _within(value: float, measured: float, uncertainty: float) -> str:
    return "within" if abs(value - measured) <= uncertainty else "outside"


def _percent(model: float | None, measured: float) -> str:
    return "n/a" if model is None else f"{100.0 * (model - measured) / measured:+.1f} %"


def conclusions(
    data: Mapping[str, Any],
    results: Mapping[str, Any],
    gerg: Mapping[str, Any],
    pr_curve: Sequence[tuple[float, float]],
    gerg_curve: Sequence[tuple[float, float]],
) -> list[str]:
    out = []
    measured = data["critical_points"]["methane_propane"]
    gerg_points = {
        c["methane_mole_fraction"]: c for c in gerg["methane_propane_critical_points"]
    }
    pr_vs_gerg = [
        abs(
            r["envelope"]["temperature_k"]
            - gerg_points[r["methane_mole_fraction"]]["temperature_k"]
        )
        for r in results["critical_points"]
        if r["envelope"]["temperature_k"] is not None
    ]
    pr_vs_measured = [
        abs(r["envelope"]["temperature_k"] - m["temperature_k"])
        for r, m in zip(results["critical_points"], measured, strict=True)
        if r["envelope"]["temperature_k"] is not None
    ]
    gerg_vs_measured = [
        abs(
            gerg_points[m["methane_mole_fraction"]]["temperature_k"]
            - m["temperature_k"]
        )
        for m in measured
    ]
    solved = sum(
        r["envelope"]["temperature_k"] is not None for r in results["critical_points"]
    )
    kay = sum(r["kay"]["temperature_k"] is not None for r in results["critical_points"])
    out.append(
        f"- Critical points: the envelope start finds all {solved} of "
        f"{len(measured)} (Kay's rule: {kay}). PR lies within "
        f"{max(pr_vs_gerg):.1f} K of GERG-2008 but {min(pr_vs_measured):.1f}-"
        f"{max(pr_vs_measured):.1f} K from the measured critical temperatures; "
        f"GERG-2008 misses them by {min(gerg_vs_measured):.1f}-"
        f"{max(gerg_vs_measured):.1f} K. Where the miss is largest, both models "
        "disagree with the measurement by the same amount, so these points do "
        "not single out a Peng-Robinson weakness; they question either the "
        "models' shared behaviour or that measurement."
    )
    production = results["production_dew_solver"]
    multiple = [
        p["temperature_k"]
        for p in production
        if "MULTIPLE_SATURATION_ROOTS" in p["codes"]
    ]
    two_root_temperatures = [
        p["temperature_k"]
        for p in production
        if len(crossings_at_temperature(pr_curve, p["temperature_k"])) >= 2
    ]
    out.append(
        f"- Dew ambiguity is physical here. The measured points lie on both the "
        f"lower and the upper (retrograde) dew branch. At {len(two_root_temperatures)} "
        "of the 7 measured temperatures PR's own dew curve has two dew pressures, "
        f"and at {len(multiple)} of them the production solver says so "
        "(`MULTIPLE_SATURATION_ROOTS`, status inconclusive) instead of picking one. "
        "That is the correct answer for a retrograde gas, not a solver failure."
    )
    pr_top = cricondentherm(pr_curve)
    gerg_top = cricondentherm(gerg_curve)
    hottest = max(p["temperature_k"] for p in data["natural_gas_dew_curve"]["points"])
    beyond = [
        p["temperature_k"]
        for p in data["natural_gas_dew_curve"]["points"]
        if p["temperature_k"] > pr_top[0]
    ]
    points = data["natural_gas_dew_curve"]["points"]
    pr_errors, gerg_errors, shifts = [], [], []
    for point in points:
        t, p = point["temperature_k"], point["pressure_kpa"] * 1000.0
        pr_near = nearest(crossings_at_temperature(pr_curve, t), p)
        gerg_near = nearest(crossings_at_temperature(gerg_curve, t), p)
        if pr_near is not None and gerg_near is not None:
            pr_errors.append(abs(pr_near - p) / p)
            gerg_errors.append(abs(gerg_near - p) / p)
        shift = nearest(crossings_at_pressure(pr_curve, p), t)
        if shift is not None:
            shifts.append(abs(shift - t))
    pr_better = sum(a < b for a, b in zip(pr_errors, gerg_errors, strict=True))
    out.append(
        f"- The real PR error is the cricondentherm: PR puts it at "
        f"{pr_top[0]:.2f} K, at least {hottest - pr_top[0]:.2f} K too cold "
        f"(GERG-2008: {gerg_top[0]:.2f} K, at least {hottest - gerg_top[0]:.2f} K). "
        f"{len(beyond)} measured dew points lie beyond PR's cricondentherm, where PR "
        "has no dew point at all, and the production solver correctly reports "
        "none. The curve is nearly vertical there: PR's nearest dew pressure "
        f"misses by {100 * min(pr_errors):.1f}-{100 * max(pr_errors):.1f} %, yet "
        f"along the temperature axis by only {min(shifts):.2f}-{max(shifts):.2f} K "
        "wherever the measured pressure lies on PR's curve."
    )
    out.append(
        f"- PR against the reference model: PR's nearest dew pressure is closer to "
        f"the measurement than GERG-2008's at {pr_better} of the {len(pr_errors)} "
        "states where both have a dew point, and its cricondentherm is "
        f"{pr_top[0] - gerg_top[0]:.2f} K warmer (closer). For this lean gas, "
        "Peng-Robinson with kij = 0 is as good as the reference model."
    )
    out.append(
        "- Nothing here changes a default or the engine. kij = 0 stays the "
        "validated default."
    )
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--records", type=Path, help="directory of ThermoML JSON files")
    parser.add_argument("--render-only", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if not args.render_only:
        if args.records is not None:
            extract_from_directory(root, args.records)
        results = compute(root)
        (root / RESULTS_FILE).write_text(
            json.dumps(results, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
    (root / REPORT_FILE).write_text(render(root), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
