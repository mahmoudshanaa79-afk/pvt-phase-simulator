"""Out-of-sample check of methane + isobutane against Kandil et al. (2010). (read-only)

Every kij judged so far for methane + isobutane was compared with one data set,
May et al. (2015), and the constant kij = 0.012 was fitted to that same set.
This tool scores the same Peng-Robinson models against a second, earlier data
set that none of them was fitted to:

    M. E. Kandil, E. F. May, B. F. Graham, K. N. Marsh, M. A. Trebble,
    R. D. Trengove, S. H. Huang, "Vapor-Liquid Equilibria Measurements of
    Methane + 2-Methylpropane (Isobutane) at Temperatures from (150 to 250) K
    and Pressures to 9 MPa", J. Chem. Eng. Data 55 (2010) 2725-2731,
    doi:10.1021/je900971r. NIST ThermoML record, 19,978 bytes,
    SHA-256 43B0814B...A9EF17 (full value in SOURCE_SHA256).

Independence, honestly stated: the same research group (May, Graham, Marsh,
Huang) but a different cell, campaign and year, and it reaches 151 K, 52 K
below the coldest May (2015) state. Its uncertainties are larger (U(p) 44 to
162 kPa against 53 to 108 kPa for the May isobutane states).

* ``fitted`` (0.012) and the May per-state best kij were fitted to May (2015)
  only, so here they are genuinely out of sample.
* ``ppr78_2004`` was published before this paper, so it is blind to it.
* ``eppr78`` (2022) may have used it in its regression: a second opinion.

The NIST record lists the liquid composition as the isobutane mole fraction
(the May 2015 record lists methane); the extractor checks which compound the
composition refers to and never pairs rows by position. Three states have a
measured pressure but no vapour composition; they are scored on pressure only,
and no vapour value is invented for them.

Only bubble pressures are solved (production solver, Newton off, kij passed
through the public ``binary_interactions`` argument). Dew pressures are left
out on purpose: docs/investigations already show Peng-Robinson has no unique
dew pressure for these butane mixtures.

The raw JSON is not redistributed (same policy as the May manifests); the
normalized numbers, its URL and SHA-256, and this extractor are kept.
Nothing under src/, data/ or docs/validation/ is written.

    python -m tools.run_kandil_2010_check --input RECORD.json   # extract + solve
    python -m tools.run_kandil_2010_check --render-only         # report only
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Final

from pvt_phase_simulator.eos.saturation_pressure import (
    SaturationKind,
    SaturationStatus,
    calculate_saturation_pressure,
)
from pvt_phase_simulator.experimental_validation import COMPONENT_OBJECTS
from pvt_phase_simulator.fluid_models import FluidMixture, MixtureComponent
from tools.run_ppr78_study import fitted_kij, ppr78_kij

SOURCE_URL: Final = "https://trc.nist.gov/ThermoML/10.1021/je900971r.json"
SOURCE_PAGE: Final = "https://trc.nist.gov/ThermoML/10.1021/je900971r.html"
SOURCE_SHA256: Final = (
    "43B0814B4A3CEA844B29390D27C27EF598C087D8763229BA0FB12493CAA9EF17"
)
SOURCE_BYTES: Final = 19978
ACCESS_DATE: Final = "2026-12-21"
EXPECTED_DOI: Final = "10.1021/je900971r"
EXPECTED_TITLE: Final = (
    "Vapour Liquid Equilibria Measurements of Methane + 2- Methylpropane "
    "(Isobutane) at Temperatures from (150 to 250) K and Pressures to 9 MPa"
)
EXPECTED_AUTHORS: Final = (
    "Kandil, M. E.[Mohamed E.]",
    "May, E. F.[Eric F.]",
    "Graham, B. F.[Brendan F.]",
    "Marsh, K. N.[Kenneth N.]",
    "Trebble, M. A.[Mark A.]",
    "Trengove, R. D.[Robert D.]",
    "Huang, S. H.[Stanley H.]",
)
EXPECTED_COMPOUNDS: Final = {
    1: ("methane", "VNWKTOKETHGBQD-UHFFFAOYSA-N"),
    2: ("2-methylpropane", "NNPPMTNAJDCUHE-UHFFFAOYSA-N"),
}
METHANE_NUMBER: Final = 1
ISOBUTANE_NUMBER: Final = 2
#: (pressure dataset, vapour dataset or None, expected rows, variable order)
DATASETS: Final = (
    (1, None, 3, ("T", "x")),
    (2, 3, 7, ("x", "T")),
)
PRESSURE_PROPERTY: Final = (
    "Vapor or sublimation pressure, kPa",
    "Closed cell (Static) method",
    "Liquid",
    None,
)
VAPOUR_PROPERTY: Final = ("Mole fraction", "Chromatography", "Gas", ISOBUTANE_NUMBER)

POINTS_FILE: Final = "docs/investigations/kandil_2010_ch4_ic4_points.csv"
MANIFEST_FILE: Final = "docs/investigations/kandil_2010_source_manifest.json"
STATES_FILE: Final = "docs/investigations/kandil_2010_check.csv"
REPORT_FILE: Final = "docs/investigations/kandil_2010_check.md"
MAY_FIT_FILE: Final = "docs/investigations/butane_study_fit.json"
SYSTEM: Final = "ch4_ic4"
MODELS: Final = ("zero", "ppr78_2004", "eppr78", "fitted")
MODEL_LABELS: Final = {
    "zero": "kij = 0 (validated default)",
    "ppr78_2004": "PPR78 (2004), blind",
    "eppr78": "E-PPR78 (2022), may have seen it",
    "fitted": "kij = 0.012 fitted to May (2015)",
}
#: Bracket and tolerance for the per-state kij that reproduces the pressure.
#: The upper end is widened step by step (KIJ_UPPER_STEPS) until the target is
#: bracketed: the cold, methane-rich states need a kij far above the rest.
KIJ_BRACKET: Final = (-0.05, 0.08)
KIJ_UPPER_STEPS: Final = (0.08, 0.12, 0.16, 0.20, 0.25)
KIJ_TOLERANCE: Final = 1e-7
#: States colder than this are the methane-rich, low-leverage group.
COLD_LIMIT_K: Final = 180.0


# --- extraction -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Point:
    """One measured Kandil (2010) state, SI-normalized."""

    point_id: str
    temperature_k: float
    liquid_methane: float
    pressure_kpa: float
    pressure_pa: float
    pressure_u_kpa: float
    vapor_isobutane: float | None
    vapor_isobutane_u: float | None
    pressure_dataset: int
    pressure_row: int
    vapor_dataset: int | None
    vapor_row: int | None


def _only_key(mapping: Mapping[str, Any]) -> str:
    keys = [key for key in mapping if key != "tml_elements"]
    if len(keys) != 1:
        raise ValueError("ThermoML group has an unexpected shape.")
    return keys[0]


def _property(dataset: Mapping[str, Any]) -> tuple[str, str, str, int | None]:
    prop = dataset["Property"][0]
    group = prop["Property-MethodID"]["PropertyGroup"]
    details = group[_only_key(group)]
    return (
        str(details["ePropName"]),
        str(details.get("eMethodName") or details.get("sMethodName")),
        str(prop["PropPhaseID"]["ePropPhase"]),
        prop["Property-MethodID"].get("RegNum", {}).get("nOrgNum"),
    )


def _variables(dataset: Mapping[str, Any]) -> dict[str, int]:
    """Map 'T' and 'x' to their variable numbers, checking what each one is."""

    found: dict[str, int] = {}
    for variable in dataset["Variable"]:
        kind = variable["VariableID"]["VariableType"]
        name = kind[_only_key(kind)]
        phase = variable["VarPhaseID"]["eVarPhase"]
        compound = variable["VariableID"].get("RegNum", {}).get("nOrgNum")
        if name == "Temperature, K" and phase == "Liquid" and compound is None:
            found["T"] = int(variable["nVarNumber"])
        elif (
            name == "Mole fraction"
            and phase == "Liquid"
            and compound == ISOBUTANE_NUMBER
        ):
            found["x"] = int(variable["nVarNumber"])
        else:
            raise ValueError("ThermoML independent variable is unexpected.")
    if set(found) != {"T", "x"}:
        raise ValueError("ThermoML dataset lacks temperature or composition.")
    return found


def validate(document: Mapping[str, Any]) -> dict[int, Mapping[str, Any]]:
    citation = document["Citation"]
    if citation["sDOI"] != EXPECTED_DOI or citation["sTitle"] != EXPECTED_TITLE:
        raise ValueError("ThermoML citation is not Kandil et al. (2010).")
    if tuple(citation["sAuthor"]) != EXPECTED_AUTHORS:
        raise ValueError("ThermoML author list does not match.")
    compounds = {int(c["RegNum"]["nOrgNum"]): c for c in document["Compound"]}
    if set(compounds) != set(EXPECTED_COMPOUNDS):
        raise ValueError("ThermoML compound list is unexpected.")
    for number, (name, inchikey) in EXPECTED_COMPOUNDS.items():
        compound = compounds[number]
        if (
            compound["sCommonName"][0] != name
            or compound["sStandardInChIKey"] != inchikey
        ):
            raise ValueError("ThermoML compound mapping is incorrect.")
    datasets = {
        int(d["nPureOrMixtureDataNumber"]): d for d in document["PureOrMixtureData"]
    }
    if set(datasets) != {1, 2, 3}:
        raise ValueError("ThermoML dataset list is unexpected.")
    for dataset in datasets.values():
        numbers = {int(c["RegNum"]["nOrgNum"]) for c in dataset["Component"]}
        if numbers != {METHANE_NUMBER, ISOBUTANE_NUMBER}:
            raise ValueError("ThermoML dataset components are unexpected.")
    return datasets


def _rows(
    dataset: Mapping[str, Any], expected: int
) -> dict[tuple[float, float], tuple[int, float, float]]:
    """(T, x_iC4) -> (source row, value, expanded uncertainty)."""

    variables = _variables(dataset)
    values = dataset["NumValues"]
    if len(values) != expected:
        raise ValueError("ThermoML dataset point count is unexpected.")
    rows: dict[tuple[float, float], tuple[int, float, float]] = {}
    for number, row in enumerate(values, start=1):
        by_number = {
            int(v["nVarNumber"]): float(v["nVarValue"]) for v in row["VariableValue"]
        }
        key = (by_number[variables["T"]], by_number[variables["x"]])
        prop = row["PropertyValue"][0]
        uncertainty = prop.get("CombinedUncertainty", {}).get("nCombExpandUncertValue")
        if uncertainty is None:
            raise ValueError("ThermoML expanded uncertainty is missing.")
        if key in rows:
            raise ValueError("duplicate ThermoML (T, x) key.")
        rows[key] = (number, float(prop["nPropValue"]), float(uncertainty))
    return rows


def extract(document: Mapping[str, Any]) -> list[Point]:
    """Pair pressure and vapour rows by (T, x_iC4), never by position."""

    datasets = validate(document)
    points: list[Point] = []
    for pressure_number, vapour_number, expected, _order in DATASETS:
        pressure_set = datasets[pressure_number]
        if _property(pressure_set) != PRESSURE_PROPERTY:
            raise ValueError("ThermoML pressure property or unit is unexpected.")
        pressures = _rows(pressure_set, expected)
        vapours: dict[tuple[float, float], tuple[int, float, float]] = {}
        if vapour_number is not None:
            vapour_set = datasets[vapour_number]
            if _property(vapour_set) != VAPOUR_PROPERTY:
                raise ValueError("ThermoML vapour property is unexpected.")
            vapours = _rows(vapour_set, expected)
            if set(vapours) != set(pressures):
                raise ValueError("pressure and vapour rows do not pair one to one.")
        for (temperature, x_isobutane), (row, kpa, u_kpa) in pressures.items():
            vapour = vapours.get((temperature, x_isobutane))
            points.append(
                Point(
                    point_id="",
                    temperature_k=temperature,
                    liquid_methane=round(1.0 - x_isobutane, 10),
                    pressure_kpa=kpa,
                    pressure_pa=kpa * 1000.0,
                    pressure_u_kpa=u_kpa,
                    vapor_isobutane=None if vapour is None else vapour[1],
                    vapor_isobutane_u=None if vapour is None else vapour[2],
                    pressure_dataset=pressure_number,
                    pressure_row=row,
                    vapor_dataset=None if vapour is None else vapour_number,
                    vapor_row=None if vapour is None else vapour[0],
                )
            )
    points.sort(key=lambda p: (p.temperature_k, p.liquid_methane))
    return [
        Point(**{**asdict(p), "point_id": f"kandil2010_ch4_ic4_{i:03d}"})
        for i, p in enumerate(points, start=1)
    ]


POINT_FIELDS: Final = tuple(Point.__dataclass_fields__)


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return repr(value)
    return str(value)


def _write_csv(
    path: Path, fields: Sequence[str], rows: Sequence[Mapping[str, object]]
) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(fields)
        for row in rows:
            writer.writerow([_cell(row[name]) for name in fields])


def _float_or_none(text: str) -> float | None:
    return None if text == "" else float(text)


def _int_or_none(text: str) -> int | None:
    return None if text == "" else int(text)


def read_points(root: Path) -> list[Point]:
    with (root / POINTS_FILE).open(encoding="utf-8", newline="") as stream:
        return [
            Point(
                point_id=r["point_id"],
                temperature_k=float(r["temperature_k"]),
                liquid_methane=float(r["liquid_methane"]),
                pressure_kpa=float(r["pressure_kpa"]),
                pressure_pa=float(r["pressure_pa"]),
                pressure_u_kpa=float(r["pressure_u_kpa"]),
                vapor_isobutane=_float_or_none(r["vapor_isobutane"]),
                vapor_isobutane_u=_float_or_none(r["vapor_isobutane_u"]),
                pressure_dataset=int(r["pressure_dataset"]),
                pressure_row=int(r["pressure_row"]),
                vapor_dataset=_int_or_none(r["vapor_dataset"]),
                vapor_row=_int_or_none(r["vapor_row"]),
            )
            for r in csv.DictReader(stream)
        ]


def manifest(root: Path) -> dict[str, object]:
    points_bytes = (root / POINTS_FILE).read_bytes()
    return {
        "source_id": "kandil_et_al_2010_thermoml_ch4_ic4",
        "citation": (
            "M. E. Kandil, E. F. May, B. F. Graham, K. N. Marsh, M. A. Trebble, "
            "R. D. Trengove, and S. H. Huang, Vapor-Liquid Equilibria "
            "Measurements of Methane + 2-Methylpropane (Isobutane) at "
            "Temperatures from (150 to 250) K and Pressures to 9 MPa, "
            "J. Chem. Eng. Data 2010, 55(8), 2725-2731."
        ),
        "doi": EXPECTED_DOI,
        "archive_name": "NIST ThermoML",
        "thermoml_page_url": SOURCE_PAGE,
        "thermoml_json_url": SOURCE_URL,
        "access_date": ACCESS_DATE,
        "raw_json_bytes": SOURCE_BYTES,
        "raw_json_sha256": SOURCE_SHA256,
        "raw_snapshot_retained": False,
        "raw_snapshot_policy": (
            "Same policy as data/experimental/may_2015_*_manifest.json: the NIST "
            "JSON was inspected and hashed but is not redistributed. The "
            "normalized numbers, URL, SHA-256 and deterministic extractor are kept."
        ),
        "independence": (
            "Same research group as May et al. (2015) (May, Graham, Marsh, "
            "Huang) but a different cell, campaign and year; partly independent."
        ),
        "composition_convention": (
            "The record gives the liquid and vapour isobutane mole fraction "
            "(compound 2); liquid_methane = 1 - x_iC4."
        ),
        "pressure_measurement_method": PRESSURE_PROPERTY[1],
        "vapor_composition_measurement_method": VAPOUR_PROPERTY[1],
        "confidence_level_percent": 95.0,
        "datasets": [
            {
                "pressure_dataset_number": p,
                "vapor_dataset_number": v,
                "point_count": n,
            }
            for p, v, n, _ in DATASETS
        ],
        "point_count": len(read_points(root)),
        "points_csv": POINTS_FILE,
        "points_csv_sha256": hashlib.sha256(points_bytes).hexdigest().upper(),
        "status": (
            "Investigation data only; not part of data/ or the validation gates."
        ),
    }


def extract_from_file(root: Path, record: Path) -> None:
    raw = record.read_bytes()
    digest = hashlib.sha256(raw).hexdigest().upper()
    if digest != SOURCE_SHA256 or len(raw) != SOURCE_BYTES:
        raise ValueError(f"record hash {digest} does not match {SOURCE_SHA256}.")
    points = extract(json.loads(raw))
    _write_csv(root / POINTS_FILE, POINT_FIELDS, [asdict(p) for p in points])
    text = json.dumps(manifest(root), indent=2) + "\n"
    (root / MANIFEST_FILE).write_text(text, encoding="utf-8", newline="\n")


# --- solving --------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Row:
    point_id: str
    model: str
    kij: float
    temperature_k: float
    measured_pressure_pa: float
    pressure_u_pa: float
    status: str
    diagnostic_codes: str
    predicted_pressure_pa: float | None
    percent_error: float | None
    measured_vapor_isobutane: float | None
    vapor_isobutane_u: float | None
    predicted_vapor_isobutane: float | None


def bubble(point: Point, kij: float) -> tuple[str, str, float | None, float | None]:
    """(status, codes, pressure or None, incipient-vapour isobutane or None)."""

    methane = COMPONENT_OBJECTS["methane"]
    isobutane = COMPONENT_OBJECTS["isobutane"]
    result = calculate_saturation_pressure(
        FluidMixture(
            (
                MixtureComponent(methane, point.liquid_methane),
                MixtureComponent(isobutane, 1.0 - point.liquid_methane),
            )
        ),
        point.temperature_k,
        SaturationKind.BUBBLE_POINT,
        binary_interactions=(
            None
            if kij == 0.0
            else {
                (methane.name, isobutane.name): kij,
                (isobutane.name, methane.name): kij,
            }
        ),
    )
    converged = (
        result.status is SaturationStatus.CONVERGED and result.pressure_pa is not None
    )
    return (
        result.status.value,
        "|".join(sorted({item.code for item in result.diagnostics})),
        result.pressure_pa if converged else None,
        result.incipient_composition[1] if converged else None,
    )


def solve(point: Point, model: str, kij: float) -> Row:
    status, codes, pressure, vapour = bubble(point, kij)
    return Row(
        point_id=point.point_id,
        model=model,
        kij=kij,
        temperature_k=point.temperature_k,
        measured_pressure_pa=point.pressure_pa,
        pressure_u_pa=point.pressure_u_kpa * 1000.0,
        status=status,
        diagnostic_codes=codes,
        predicted_pressure_pa=pressure,
        percent_error=(
            None
            if pressure is None
            else 100.0 * (pressure - point.pressure_pa) / point.pressure_pa
        ),
        measured_vapor_isobutane=point.vapor_isobutane,
        vapor_isobutane_u=point.vapor_isobutane_u,
        predicted_vapor_isobutane=None if point.vapor_isobutane is None else vapour,
    )


def model_kij(point: Point, model: str, fitted: float) -> float:
    if model == "zero":
        return 0.0
    if model == "fitted":
        return fitted
    return ppr78_kij("methane", "isobutane", point.temperature_k, model)


def _bisect(function: Callable[[float], float | None]) -> float | None:
    """Root of a function that rises with kij, or None if not bracketed.

    The upper end steps through KIJ_UPPER_STEPS; if the function stops being
    defined (no converged bubble pressure) before the sign changes, None.
    """

    low = KIJ_BRACKET[0]
    f_low = function(low)
    if f_low is None or f_low > 0.0:
        return None
    high = math.nan
    for upper in KIJ_UPPER_STEPS:
        f_high = function(upper)
        if f_high is None:
            return None
        if f_high >= 0.0:
            high = upper
            break
    if math.isnan(high):
        return None
    while high - low > KIJ_TOLERANCE:
        middle = 0.5 * (low + high)
        value = function(middle)
        if value is None:
            return None
        if value < 0.0:
            low = middle
        else:
            high = middle
    return 0.5 * (low + high)


def kij_needed(point: Point, target_pa: float) -> float | None:
    """The kij at which the bubble pressure equals target_pa (bisection)."""

    def residual(kij: float) -> float | None:
        pressure = bubble(point, kij)[2]
        return None if pressure is None else pressure - target_pa

    return _bisect(residual)


@dataclass(frozen=True, slots=True)
class Needed:
    point_id: str
    temperature_k: float
    kij_low: float | None
    kij_best: float | None
    kij_high: float | None


def needed(point: Point) -> Needed:
    """kij reproducing p, p - U and p + U (bubble pressure rises with kij)."""

    u = point.pressure_u_kpa * 1000.0
    return Needed(
        point_id=point.point_id,
        temperature_k=point.temperature_k,
        kij_low=kij_needed(point, point.pressure_pa - u),
        kij_best=kij_needed(point, point.pressure_pa),
        kij_high=kij_needed(point, point.pressure_pa + u),
    )


def _solve_task(task: tuple[Point, str, float]) -> Row:
    return solve(*task)


def compute(root: Path, workers: int) -> tuple[list[Row], list[Needed]]:
    fitted = fitted_kij(root)[SYSTEM]
    points = read_points(root)
    tasks = [(p, m, model_kij(p, m, fitted)) for p in points for m in MODELS]
    if workers <= 1:
        return [_solve_task(t) for t in tasks], [needed(p) for p in points]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        rows = list(pool.map(_solve_task, tasks))
        needs = list(pool.map(needed, points))
    return rows, needs


NEEDED_FILE: Final = "docs/investigations/kandil_2010_kij_needed.csv"
ROW_FIELDS: Final = tuple(Row.__dataclass_fields__)
NEEDED_FIELDS: Final = tuple(Needed.__dataclass_fields__)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


# --- report ---------------------------------------------------------------------


def metrics(rows: Sequence[Mapping[str, str]]) -> dict[str, float | int]:
    errors = [float(r["percent_error"]) for r in rows if r["percent_error"]]
    within = sum(
        1
        for r in rows
        if r["predicted_pressure_pa"]
        and abs(float(r["predicted_pressure_pa"]) - float(r["measured_pressure_pa"]))
        <= float(r["pressure_u_pa"])
    )
    y_pairs = [
        (
            float(r["predicted_vapor_isobutane"]),
            float(r["measured_vapor_isobutane"]),
            float(r["vapor_isobutane_u"]),
        )
        for r in rows
        if r["predicted_vapor_isobutane"]
    ]
    return {
        "n": len(rows),
        "converged": len(errors),
        "aard": sum(abs(e) for e in errors) / len(errors) if errors else math.nan,
        "bias": sum(errors) / len(errors) if errors else math.nan,
        "worst": max(errors, key=abs) if errors else math.nan,
        "within_u": within,
        "y_n": len(y_pairs),
        "y_mean_abs": (
            sum(abs(p - m) for p, m, _ in y_pairs) / len(y_pairs)
            if y_pairs
            else math.nan
        ),
        "y_within_u": sum(1 for p, m, u in y_pairs if abs(p - m) <= u),
    }


def _shared(rows: Sequence[Mapping[str, str]]) -> set[str]:
    sets = [
        {r["point_id"] for r in rows if r["model"] == m and r["percent_error"]}
        for m in MODELS
    ]
    return set.intersection(*sets)


def summary(rows: Sequence[Mapping[str, str]]) -> dict[str, dict[str, object]]:
    shared = _shared(rows)
    out: dict[str, dict[str, object]] = {}
    for model in MODELS:
        chosen = [r for r in rows if r["model"] == model]
        out[model] = {
            **metrics(chosen),
            "shared_aard": metrics([r for r in chosen if r["point_id"] in shared])[
                "aard"
            ],
            "shared_n": len(shared),
        }
    return out


def may_per_state(root: Path) -> list[tuple[float, float]]:
    fit = json.loads((root / MAY_FIT_FILE).read_text(encoding="utf-8"))
    return [
        (float(s["temperature_k"]), float(s["best_kij"]))
        for s in fit["fits"][SYSTEM]["per_state_best_kij"]
    ]


def _fmt(value: float | int | object, digits: int = 2, sign: bool = False) -> str:
    if isinstance(value, float):
        if math.isnan(value):
            return "n/a"
        return f"{value:+.{digits}f}" if sign else f"{value:.{digits}f}"
    return str(value)


def _opt(text: str, spec: str) -> str:
    return "n/a" if text == "" else format(float(text), spec)


def render(root: Path) -> str:
    points = read_points(root)
    rows = read_csv(root / STATES_FILE)
    needs = read_csv(root / NEEDED_FILE)
    table = summary(rows)
    by_id = {p.point_id: p for p in points}
    lines = [
        "# Methane + isobutane against a second data set: Kandil et al. (2010)",
        "",
        "Generated by `python -m tools.run_kandil_2010_check`; do not edit by "
        "hand. Read-only: no engine file, validation file or gate was changed.",
        "",
        "## Why",
        "",
        "Every methane + isobutane number so far was judged against one data set, "
        "May et al. (2015), and the constant kij = 0.012 was fitted to it. This "
        "scores the same models against the earlier Kandil et al. (2010) "
        "measurements (J. Chem. Eng. Data 55, 2725-2731, doi:10.1021/je900971r), "
        "which none of them was fitted to. Same research group, different cell "
        "and campaign: partly independent. It reaches 151 K, 52 K colder than "
        "any May (2015) state.",
        "",
        f"Source: NIST ThermoML JSON, {SOURCE_BYTES:,} bytes, SHA-256 "
        f"`{SOURCE_SHA256}`, read {ACCESS_DATE}. The raw file is not "
        "redistributed; the normalized points are in "
        f"`{POINTS_FILE}`.",
        "",
        f"{len(points)} states, {sum(p.vapor_isobutane is not None for p in points)} "
        "with measured vapour composition. Bubble pressures only (the production "
        "solver, Newton off); dew pressures are left out because Peng-Robinson "
        "has no unique dew pressure for these mixtures (see "
        "`butane_study.md`).",
        "",
        "## Result",
        "",
        "| Model | kij | converged | AARD p | bias p | worst | within U(p) "
        "| AARD, shared states | mean abs y_iC4 error | y within U |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for model in MODELS:
        m = table[model]
        kijs = sorted({float(r["kij"]) for r in rows if r["model"] == model})
        kij_text = (
            f"{kijs[0]:+.4f}"
            if kijs[0] == kijs[-1]
            else f"{kijs[0]:+.4f} to {kijs[-1]:+.4f}"
        )
        lines.append(
            f"| {MODEL_LABELS[model]} | {kij_text} | {m['converged']}/{m['n']} "
            f"| {_fmt(m['aard'])} % | {_fmt(m['bias'], sign=True)} % "
            f"| {_fmt(m['worst'], sign=True)} % | {m['within_u']}/{m['n']} "
            f"| {_fmt(m['shared_aard'])} % ({m['shared_n']}) "
            f"| {_fmt(m['y_mean_abs'], 4)} | {m['y_within_u']}/{m['y_n']} |"
        )
    lines += [
        "",
        "## Every state",
        "",
        "Percent error of the predicted bubble pressure; U(p) is the paper's "
        "95 % expanded uncertainty, also as a percent.",
        "",
        "| State | T / K | x_CH4 | p / MPa | U(p) | "
        + " | ".join(
            MODEL_LABELS[m].split(",")[0].split(" (")[0]
            if m != "fitted"
            else "kij 0.012"
            for m in MODELS
        )
        + " |",
        "|---|---|---|---|---|" + "---|" * len(MODELS),
    ]
    for point in points:
        cells = []
        for model in MODELS:
            row = next(
                r
                for r in rows
                if r["point_id"] == point.point_id and r["model"] == model
            )
            cells.append(
                f"{float(row['percent_error']):+.2f} %"
                if row["percent_error"]
                else f"{row['status']} ({row['diagnostic_codes'] or 'no code'})"
            )
        lines.append(
            f"| {point.point_id[-3:]} | {point.temperature_k:.1f} "
            f"| {point.liquid_methane:.4f} | {point.pressure_kpa / 1000:.3f} "
            f"| {100 * point.pressure_u_kpa / point.pressure_kpa:.1f} % | "
            + " | ".join(cells)
            + " |"
        )
    lines += [
        "",
        "## The kij each state asks for",
        "",
        "For every state, the kij at which the computed bubble pressure equals "
        "the measured pressure (bisection to 1e-7; the search starts at "
        f"{KIJ_BRACKET[0]} and its upper end widens up to {KIJ_UPPER_STEPS[-1]}), "
        "and the range of kij that "
        "keeps it within the measured U(p). Bubble pressure rises with kij, so "
        "the range runs from p - U to p + U. The May (2015) column repeats "
        "that set's per-state best kij (0.001 grid, `butane_study_fit.json`) "
        "for comparison.",
        "",
        "| State | T / K | best kij | kij range within U(p) |",
        "|---|---|---|---|",
    ]
    for need in needs:
        lines.append(
            f"| {need['point_id'][-3:]} | {float(need['temperature_k']):.1f} "
            f"| {_opt(need['kij_best'], '+.4f')} "
            f"| {_opt(need['kij_low'], '+.4f')} to {_opt(need['kij_high'], '+.4f')} |"
        )
    lines += ["", "May (2015) per-state best kij, for comparison:", ""]
    may = may_per_state(root)
    lines.append(", ".join(f"{t:.1f} K: {k:+.3f}" for t, k in sorted(may)))
    lines += ["", "## What this shows", ""]
    rows_by_model = {
        model: {r["point_id"]: r for r in rows if r["model"] == model}
        for model in MODELS
    }
    lines += conclusions(table, rows_by_model, needs, may, by_id)
    lines.append("")
    return "\n".join(lines)


def kij_leverage(
    rows_by_model: Mapping[str, Mapping[str, Mapping[str, str]]],
) -> list[tuple[float, float]]:
    """(T, percent pressure change per 0.01 kij) from the zero and fitted rows."""

    out = []
    for point_id, zero in rows_by_model["zero"].items():
        fitted = rows_by_model["fitted"][point_id]
        if zero["percent_error"] and fitted["percent_error"]:
            p0 = float(zero["predicted_pressure_pa"])
            p1 = float(fitted["predicted_pressure_pa"])
            step = float(fitted["kij"]) - float(zero["kij"])
            out.append(
                (float(zero["temperature_k"]), 100.0 * (p1 - p0) / p0 * 0.01 / step)
            )
    return out


def conclusions(
    table: Mapping[str, Mapping[str, object]],
    rows_by_model: Mapping[str, Mapping[str, Mapping[str, str]]],
    needs: Sequence[Mapping[str, str]],
    may: Sequence[tuple[float, float]],
    by_id: Mapping[str, Point],
) -> list[str]:
    def aard(model: str) -> float:
        return float(table[model]["aard"])  # type: ignore[arg-type]

    best_model = min(MODELS, key=aard)
    out = [
        f"- Lowest bubble-pressure AARD on these states: {MODEL_LABELS[best_model]} "
        f"({aard(best_model):.2f} %). kij = 0 gives {aard('zero'):.2f} %, the "
        f"May-fitted 0.012 gives {aard('fitted'):.2f} %, PPR78 (2004) "
        f"{aard('ppr78_2004'):.2f} %, E-PPR78 (2022) {aard('eppr78'):.2f} %.",
    ]
    best = [
        (float(n["temperature_k"]), float(n["kij_best"]))
        for n in needs
        if n["kij_best"]
    ]
    if best:
        cold = [k for t, k in best if t < COLD_LIMIT_K]
        warm = [k for t, k in best if t >= COLD_LIMIT_K]
        may_values = [k for _, k in may]
        parts = []
        if cold:
            parts.append(
                f"below {COLD_LIMIT_K:.0f} K the states ask for kij "
                f"{min(cold):+.4f} to {max(cold):+.4f}"
            )
        if warm:
            parts.append(
                f"from {COLD_LIMIT_K:.0f} K up they ask for "
                f"{min(warm):+.4f} to {max(warm):+.4f}"
            )
        text = "; ".join(parts)
        out.append(
            "- "
            + text[0].upper()
            + text[1:]
            + f". May (2015) states (203-273 K) ask for {min(may_values):+.3f} to "
            f"{max(may_values):+.3f}."
        )
    sensitivity = kij_leverage(rows_by_model)
    cold_x = [
        p.liquid_methane for p in by_id.values() if p.temperature_k < COLD_LIMIT_K
    ]
    relative_u = [
        (p.temperature_k, 100.0 * p.pressure_u_kpa / p.pressure_kpa)
        for p in sorted(by_id.values(), key=lambda q: q.temperature_k)
    ]
    cold_u = [u for t, u in relative_u if t < COLD_LIMIT_K]
    warm_u = [u for t, u in relative_u if t >= COLD_LIMIT_K]
    cold_s = [v for t, v in sensitivity if t < COLD_LIMIT_K]
    warm_s = [v for t, v in sensitivity if t >= COLD_LIMIT_K]
    if cold_s and warm_s:
        out.append(
            "- Leverage: raising kij by 0.01 moves the bubble pressure by "
            f"{min(cold_s):.2f} to {max(cold_s):.2f} % below {COLD_LIMIT_K:.0f} K, "
            f"against {min(warm_s):.2f} to {max(warm_s):.2f} % from "
            f"{COLD_LIMIT_K:.0f} K up (from the kij = 0 and kij = 0.012 rows). "
            f"The cold states are {100 * min(cold_x):.1f} to "
            f"{100 * max(cold_x):.1f} % methane in the liquid, so the "
            "methane-isobutane interaction barely matters there; "
            "their remaining error is not something a constant kij can or "
            "should fix. Their relative U(p) is "
            + ", ".join(f"{u:.1f}" for u in cold_u)
            + f" %, against {min(warm_u):.1f} to {max(warm_u):.1f} % for the rest."
        )
    unscored = [n["point_id"][-3:] for n in needs if not n["kij_best"]]
    if unscored:
        out.append(
            f"- No kij from {KIJ_BRACKET[0]} up to {KIJ_UPPER_STEPS[-1]} "
            "reproduces the pressure of state(s) "
            + ", ".join(unscored)
            + " (the bubble pressure stopped converging, or the target was not "
            "reached)."
        )
    failed = [
        (model, int(table[model]["n"]) - int(table[model]["converged"]))  # type: ignore[call-overload]
        for model in MODELS
        if int(table[model]["converged"]) < int(table[model]["n"])  # type: ignore[call-overload]
    ]
    if failed:
        out.append(
            "- States without a converged bubble pressure: "
            + ", ".join(f"{MODEL_LABELS[m]}: {n}" for m, n in failed)
            + ". The engine's own status and codes are in the table above."
        )
    else:
        out.append("- Every state converged under every model.")
    out.append(
        "- Nothing here changes a default. kij = 0 stays the validated default; "
        "this is evidence for a later, owner-approved decision."
    )
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", type=Path, help="the NIST ThermoML JSON record")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--render-only", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if not args.render_only:
        if args.input is not None:
            extract_from_file(root, args.input)
        rows, needs = compute(root, args.workers)
        _write_csv(root / STATES_FILE, ROW_FIELDS, [asdict(r) for r in rows])
        _write_csv(root / NEEDED_FILE, NEEDED_FIELDS, [asdict(n) for n in needs])
    (root / REPORT_FILE).write_text(render(root), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
