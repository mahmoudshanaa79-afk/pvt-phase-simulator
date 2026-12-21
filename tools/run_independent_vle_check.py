"""Peng-Robinson against three VLE data sets from outside the May group. (read-only)

Every measured state the project has judged so far came from one research
group (May et al. 2015, and Kandil et al. 2010 from the same group). This tool
scores the engine against three data sets by other authors, two of them on
binaries the project has never been tested on. Seong (2008) and Lim (2004) share
an author (J. S. Lim), so the three sets count as two further research groups:

* ``han2012``: methane + ethane, 126-140 K. X. H. Han, Y. J. Zhang, Z. J. Gao,
  Y. J. Xu, X. J. Zhang, G. M. Chen, J. Chem. Eng. Data 57 (2012) 3242-3246,
  doi:10.1021/je300843n (Zhejiang University).
* ``seong2008``: propane + n-butane, 273-323 K. G. Seong, K.-P. Yoo,
  J. S. Lim, J. Chem. Eng. Data 53 (2008) 2783-2786, doi:10.1021/je800377b.
* ``lim2004``: propane + isobutane, 273-303 K. J. S. Lim, Q. N. Ho, J.-Y. Park,
  B. G. Lee, J. Chem. Eng. Data 49 (2004) 192-198, doi:10.1021/je030106k.

Each NIST ThermoML record was downloaded on 21 December 2026 with the owner's
approval, hashed (SHA-256 in SOURCES), and is not redistributed (the policy of
the May manifests); the normalized numbers and this checked extractor are kept.
The extractor checks the DOI, title, authors, InChIKeys, property, method,
phase and the compound each composition refers to, and pairs pressure and
vapour rows by ``(T, x)``, never by position.

The records list the pure-component ends (x = 0 and x = 1) inside the mixture
tables. Those are pure vapour pressures, not mixture states: they are scored in
their own table and kept out of the mixture statistics.

Models: kij = 0 (the validated default); PPR78 (2004) and E-PPR78 (2022)
predicted kij(T) (tools/run_ppr78_study.py); and, for methane + ethane only, the
constant kij fitted to May (2015), which is out of sample here. Bubble pressure
with the production solver (Newton off); dew pressures are not scored.

    python -m tools.run_independent_vle_check --records DIR   # extract + solve
    python -m tools.run_independent_vle_check --render-only   # report only
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from collections.abc import Mapping, Sequence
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

INCHIKEYS: Final = {
    "methane": "VNWKTOKETHGBQD-UHFFFAOYSA-N",
    "ethane": "OTMSDBZUPAUEDD-UHFFFAOYSA-N",
    "propane": "ATUOYWHBWRKTHZ-UHFFFAOYSA-N",
    "isobutane": "NNPPMTNAJDCUHE-UHFFFAOYSA-N",
    "n_butane": "IJDNQMDRQITEOD-UHFFFAOYSA-N",
}
PRESSURE_PROPERTY: Final = "Vapor or sublimation pressure, kPa"


@dataclass(frozen=True, slots=True)
class Source:
    source_id: str
    system_id: str
    doi: str
    title: str
    authors: tuple[str, ...]
    citation: str
    raw_bytes: int
    raw_sha256: str
    #: ThermoML compound number -> engine component id; light component first.
    compounds: Mapping[int, str]
    pressure_dataset: int
    pressure_method: str
    vapour_dataset: int
    vapour_method: str
    row_count: int


SOURCES: Final = (
    Source(
        source_id="han2012",
        system_id="ch4_c2",
        doi="10.1021/je300843n",
        title=(
            "Vapor Liquid Equilibrium for the Mixture Methane (CH4) + Ethane "
            "(C2H6) over the Temperature Range (126.01 to 140.01) K"
        ),
        authors=(
            "Han, X. H. H.[Xiao Hong]",
            "Zhang, Y. J. J.[Yu Jia]",
            "Gao, Z. J.[Zan Jun]",
            "Xu, Y. J.[Ying Jie]",
            "Zhang, X. J.[Xue Jun]",
            "Chen, G. M.[Guang Ming]",
        ),
        citation="Han et al., J. Chem. Eng. Data 57 (2012) 3242-3246",
        raw_bytes=89625,
        raw_sha256="560EB00C7768F160F3DA4DD7DAD722FE127D85AB384E65BDB24E72DB5ADC077B",
        compounds={1: "methane", 2: "ethane"},
        pressure_dataset=2,
        pressure_method="Ebulliometric method (Recirculating still)",
        vapour_dataset=3,
        vapour_method="Chromatography",
        row_count=68,
    ),
    Source(
        source_id="seong2008",
        system_id="c3_nc4",
        doi="10.1021/je800377b",
        title=(
            "Vapor-Liquid Equilibria for Propane (R290) + n-Butane (R600) at "
            "Various Temperatures"
        ),
        authors=(
            "Seong, G.[Gimyeong]",
            "Yoo, K.-P.[Ki-Pung]",
            "Lim, J. S.[Jong Sung]",
        ),
        citation="Seong, Yoo and Lim, J. Chem. Eng. Data 53 (2008) 2783-2786",
        raw_bytes=110200,
        raw_sha256="39EA795131023F1779FAC78B3CD5F4F0F28882AAC7CA114BA7C17EE6DF8372B2",
        compounds={1: "propane", 2: "n_butane"},
        pressure_dataset=3,
        pressure_method="CCELL:UFactor:4",
        vapour_dataset=4,
        vapour_method="CHROM:UFactor:2",
        row_count=82,
    ),
    Source(
        source_id="lim2004",
        system_id="c3_ic4",
        doi="10.1021/je030106k",
        title=(
            "Measurement of Vapor-Liquid Equilibria for the Binary Mixture of "
            "Propane (R-290) + Isobutane (R-600a)"
        ),
        authors=(
            "Lim, J. S.[Jong Sung]",
            "Ho, Q. N. N.[Quang Nhu]",
            "Park, J. -Y.[Ji-Young]",
            "Lee, B. G.[Byung Gwon]",
        ),
        citation="Lim, Ho, Park and Lee, J. Chem. Eng. Data 49 (2004) 192-198",
        raw_bytes=64747,
        raw_sha256="E941D1514F960D536E9F59970E4E2FAF4F6E0E25A58402ADAD994E31F8120429",
        compounds={1: "propane", 2: "isobutane"},
        pressure_dataset=3,
        pressure_method="EBULLIO:UFactor:32",
        vapour_dataset=4,
        vapour_method="CHROM:UFactor:2",
        row_count=44,
    ),
)
SOURCE_BY_ID: Final = {source.source_id: source for source in SOURCES}
SYSTEM_NAMES: Final = {
    "ch4_c2": "methane + ethane",
    "c3_nc4": "propane + n-butane",
    "c3_ic4": "propane + isobutane",
}
ACCESS_DATE: Final = "2026-12-21"

POINTS_FILE: Final = "docs/investigations/independent_vle_points.csv"
MANIFEST_FILE: Final = "docs/investigations/independent_vle_manifest.json"
STATES_FILE: Final = "docs/investigations/independent_vle_check.csv"
REPORT_FILE: Final = "docs/investigations/independent_vle_check.md"
MODELS: Final = ("zero", "ppr78_2004", "eppr78", "fitted")
MODEL_LABELS: Final = {
    "zero": "kij = 0 (default)",
    "ppr78_2004": "PPR78 (2004)",
    "eppr78": "E-PPR78 (2022)",
    "fitted": "kij fitted to May (2015)",
}


# --- extraction -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Point:
    point_id: str
    source_id: str
    system_id: str
    light: str
    heavy: str
    temperature_k: float
    liquid_light: float
    pressure_kpa: float
    pressure_u_kpa: float
    vapour_light: float
    vapour_light_u: float | None
    pure_end: bool
    pressure_row: int
    vapour_row: int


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


def _variables(dataset: Mapping[str, Any], light_number: int) -> dict[str, int]:
    found: dict[str, int] = {}
    for variable in dataset["Variable"]:
        kind = variable["VariableID"]["VariableType"]
        name = kind[_only_key(kind)]
        phase = variable["VarPhaseID"]["eVarPhase"]
        compound = variable["VariableID"].get("RegNum", {}).get("nOrgNum")
        if name == "Temperature, K" and phase == "Liquid" and compound is None:
            found["T"] = int(variable["nVarNumber"])
        elif name == "Mole fraction" and phase == "Liquid" and compound == light_number:
            found["x"] = int(variable["nVarNumber"])
        else:
            raise ValueError("ThermoML independent variable is unexpected.")
    if set(found) != {"T", "x"}:
        raise ValueError("ThermoML dataset lacks temperature or composition.")
    return found


def _rows(
    dataset: Mapping[str, Any], light_number: int, expected: int
) -> dict[tuple[float, float], tuple[int, float, float | None]]:
    variables = _variables(dataset, light_number)
    values = dataset["NumValues"]
    if len(values) != expected:
        raise ValueError("ThermoML dataset point count is unexpected.")
    rows: dict[tuple[float, float], tuple[int, float, float | None]] = {}
    for number, row in enumerate(values, start=1):
        by_number = {
            int(v["nVarNumber"]): float(v["nVarValue"]) for v in row["VariableValue"]
        }
        key = (by_number[variables["T"]], by_number[variables["x"]])
        prop = row["PropertyValue"][0]
        uncertainty = prop.get("CombinedUncertainty", {}).get("nCombExpandUncertValue")
        if key in rows:
            raise ValueError("duplicate ThermoML (T, x) key.")
        rows[key] = (
            number,
            float(prop["nPropValue"]),
            None if uncertainty is None else float(uncertainty),
        )
    return rows


def extract(source: Source, document: Mapping[str, Any]) -> list[Point]:
    citation = document["Citation"]
    if citation["sDOI"] != source.doi or citation["sTitle"] != source.title:
        raise ValueError(f"ThermoML citation is not {source.citation}.")
    if tuple(citation["sAuthor"]) != source.authors:
        raise ValueError("ThermoML author list does not match.")
    compounds = {int(c["RegNum"]["nOrgNum"]): c for c in document["Compound"]}
    if set(compounds) != set(source.compounds):
        raise ValueError("ThermoML compound list is unexpected.")
    for number, engine_id in source.compounds.items():
        if compounds[number]["sStandardInChIKey"] != INCHIKEYS[engine_id]:
            raise ValueError("ThermoML compound mapping is incorrect.")
    light_number = min(source.compounds)
    light, heavy = (
        source.compounds[light_number],
        source.compounds[max(source.compounds)],
    )
    datasets = {
        int(d["nPureOrMixtureDataNumber"]): d for d in document["PureOrMixtureData"]
    }
    pressure_set = datasets[source.pressure_dataset]
    vapour_set = datasets[source.vapour_dataset]
    for dataset in (pressure_set, vapour_set):
        numbers = {int(c["RegNum"]["nOrgNum"]) for c in dataset["Component"]}
        if numbers != set(source.compounds):
            raise ValueError("ThermoML dataset components are unexpected.")
    if _property(pressure_set) != (
        PRESSURE_PROPERTY,
        source.pressure_method,
        "Liquid",
        None,
    ):
        raise ValueError("ThermoML pressure property is unexpected.")
    if _property(vapour_set) != (
        "Mole fraction",
        source.vapour_method,
        "Gas",
        light_number,
    ):
        raise ValueError("ThermoML vapour property is unexpected.")
    pressures = _rows(pressure_set, light_number, source.row_count)
    vapours = _rows(vapour_set, light_number, source.row_count)
    if set(pressures) != set(vapours):
        raise ValueError("pressure and vapour rows do not pair one to one.")
    points: list[Point] = []
    for key in sorted(pressures):
        temperature, x_light = key
        p_row, kpa, u_kpa = pressures[key]
        y_row, y_light, u_y = vapours[key]
        if u_kpa is None:
            raise ValueError("ThermoML pressure uncertainty is missing.")
        points.append(
            Point(
                point_id=f"{source.source_id}_{len(points) + 1:03d}",
                source_id=source.source_id,
                system_id=source.system_id,
                light=light,
                heavy=heavy,
                temperature_k=temperature,
                liquid_light=x_light,
                pressure_kpa=kpa,
                pressure_u_kpa=u_kpa,
                vapour_light=y_light,
                vapour_light_u=u_y,
                pure_end=x_light in (0.0, 1.0),
                pressure_row=p_row,
                vapour_row=y_row,
            )
        )
    return points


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


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def read_points(root: Path) -> list[Point]:
    return [
        Point(
            point_id=r["point_id"],
            source_id=r["source_id"],
            system_id=r["system_id"],
            light=r["light"],
            heavy=r["heavy"],
            temperature_k=float(r["temperature_k"]),
            liquid_light=float(r["liquid_light"]),
            pressure_kpa=float(r["pressure_kpa"]),
            pressure_u_kpa=float(r["pressure_u_kpa"]),
            vapour_light=float(r["vapour_light"]),
            vapour_light_u=None
            if r["vapour_light_u"] == ""
            else float(r["vapour_light_u"]),
            pure_end=r["pure_end"] == "True",
            pressure_row=int(r["pressure_row"]),
            vapour_row=int(r["vapour_row"]),
        )
        for r in read_csv(root / POINTS_FILE)
    ]


def manifest(root: Path) -> dict[str, object]:
    points = read_points(root)
    return {
        "status": "Investigation data only; not part of data/ or the validation gates.",
        "access_date": ACCESS_DATE,
        "raw_snapshot_retained": False,
        "raw_snapshot_policy": (
            "Same policy as data/experimental/may_2015_*_manifest.json: each NIST "
            "JSON was inspected and hashed but is not redistributed."
        ),
        "points_csv": POINTS_FILE,
        "points_csv_sha256": hashlib.sha256((root / POINTS_FILE).read_bytes())
        .hexdigest()
        .upper(),
        "sources": [
            {
                "source_id": s.source_id,
                "system_id": s.system_id,
                "citation": s.citation,
                "doi": s.doi,
                "thermoml_json_url": f"https://trc.nist.gov/ThermoML/{s.doi}.json",
                "raw_json_bytes": s.raw_bytes,
                "raw_json_sha256": s.raw_sha256,
                "pressure_dataset_number": s.pressure_dataset,
                "vapour_dataset_number": s.vapour_dataset,
                "rows": s.row_count,
                "mixture_states": sum(
                    1 for p in points if p.source_id == s.source_id and not p.pure_end
                ),
                "pure_end_states": sum(
                    1 for p in points if p.source_id == s.source_id and p.pure_end
                ),
            }
            for s in SOURCES
        ],
    }


def extract_from_directory(root: Path, directory: Path) -> None:
    points: list[Point] = []
    for source in SOURCES:
        raw = (directory / f"{source.doi.split('/')[-1]}.json").read_bytes()
        digest = hashlib.sha256(raw).hexdigest().upper()
        if digest != source.raw_sha256 or len(raw) != source.raw_bytes:
            raise ValueError(f"{source.source_id}: record hash {digest} is unexpected.")
        points.extend(extract(source, json.loads(raw)))
    _write_csv(root / POINTS_FILE, POINT_FIELDS, [asdict(p) for p in points])
    (root / MANIFEST_FILE).write_text(
        json.dumps(manifest(root), indent=2) + "\n", encoding="utf-8", newline="\n"
    )


# --- solving --------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Row:
    point_id: str
    model: str
    kij: float
    status: str
    diagnostic_codes: str
    predicted_pressure_pa: float | None
    percent_error: float | None
    predicted_vapour_light: float | None


def models_for(point: Point, fitted: Mapping[str, float]) -> tuple[str, ...]:
    if point.pure_end:
        return ("zero",)
    return tuple(m for m in MODELS if m != "fitted" or point.system_id in fitted)


def model_kij(point: Point, model: str, fitted: Mapping[str, float]) -> float:
    if model == "zero" or point.pure_end:
        return 0.0
    if model == "fitted":
        return fitted[point.system_id]
    return ppr78_kij(point.light, point.heavy, point.temperature_k, model)


def _feed(point: Point) -> FluidMixture:
    if point.pure_end:
        name = point.light if point.liquid_light == 1.0 else point.heavy
        return FluidMixture((MixtureComponent(COMPONENT_OBJECTS[name], 1.0),))
    return FluidMixture(
        (
            MixtureComponent(COMPONENT_OBJECTS[point.light], point.liquid_light),
            MixtureComponent(COMPONENT_OBJECTS[point.heavy], 1.0 - point.liquid_light),
        )
    )


def solve(point: Point, model: str, kij: float) -> Row:
    light = COMPONENT_OBJECTS[point.light].name
    heavy = COMPONENT_OBJECTS[point.heavy].name
    result = calculate_saturation_pressure(
        _feed(point),
        point.temperature_k,
        SaturationKind.BUBBLE_POINT,
        binary_interactions=(
            None if kij == 0.0 else {(light, heavy): kij, (heavy, light): kij}
        ),
    )
    converged = (
        result.status is SaturationStatus.CONVERGED and result.pressure_pa is not None
    )
    pressure = result.pressure_pa if converged else None
    measured = point.pressure_kpa * 1000.0
    return Row(
        point_id=point.point_id,
        model=model,
        kij=kij,
        status=result.status.value,
        diagnostic_codes="|".join(sorted({d.code for d in result.diagnostics})),
        predicted_pressure_pa=pressure,
        percent_error=None
        if pressure is None
        else 100.0 * (pressure - measured) / measured,
        predicted_vapour_light=(
            result.incipient_composition[0]
            if converged and not point.pure_end
            else None
        ),
    )


def _task(task: tuple[Point, str, float]) -> Row:
    return solve(*task)


def compute(root: Path, workers: int) -> list[Row]:
    fitted = fitted_kij(root)
    tasks = [
        (point, model, model_kij(point, model, fitted))
        for point in read_points(root)
        for model in models_for(point, fitted)
    ]
    if workers <= 1:
        return [_task(t) for t in tasks]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_task, tasks, chunksize=4))


ROW_FIELDS: Final = tuple(Row.__dataclass_fields__)


# --- report ---------------------------------------------------------------------


def metrics(
    pairs: Sequence[tuple[Point, Mapping[str, str]]],
) -> dict[str, float | int]:
    errors = [float(r["percent_error"]) for _, r in pairs if r["percent_error"]]
    within = sum(
        1
        for p, r in pairs
        if r["predicted_pressure_pa"]
        and abs(float(r["predicted_pressure_pa"]) - 1000.0 * p.pressure_kpa)
        <= 1000.0 * p.pressure_u_kpa
    )
    y_pairs = [
        (float(r["predicted_vapour_light"]), p.vapour_light, p.vapour_light_u)
        for p, r in pairs
        if r["predicted_vapour_light"]
    ]
    return {
        "n": len(pairs),
        "converged": len(errors),
        "aard": sum(abs(e) for e in errors) / len(errors) if errors else math.nan,
        "bias": sum(errors) / len(errors) if errors else math.nan,
        "worst": max(errors, key=abs) if errors else math.nan,
        "within_u": within,
        "y_mean_abs": (
            sum(abs(a - b) for a, b, _ in y_pairs) / len(y_pairs)
            if y_pairs
            else math.nan
        ),
        "y_within_u": sum(
            1 for a, b, u in y_pairs if u is not None and abs(a - b) <= u
        ),
        "y_n": sum(1 for _, _, u in y_pairs if u is not None),
    }


def raoult(
    points: Sequence[Point], rows: Sequence[Mapping[str, str]]
) -> dict[str, dict[str, float | int]]:
    """Distance of measurement and PR (kij = 0) from Raoult's law, per source.

    Raoult's law with the record's *own* pure vapour pressures at the same
    temperature: P_R = x p1 + (1 - x) p2 and y_R = x p1 / P_R. It needs no
    equation of state, so it is a model-independent yardstick: for mixtures of
    similar alkanes the real behaviour lies close to it.
    """

    pure = {
        (p.source_id, p.temperature_k, p.liquid_light): p.pressure_kpa
        for p in points
        if p.pure_end
    }
    zero = {r["point_id"]: r for r in rows if r["model"] == "zero"}
    out: dict[str, dict[str, float | int]] = {}
    for source in SOURCES:
        dp_measured, dp_model, dy_measured, dy_model = [], [], [], []
        for point in points:
            if point.source_id != source.source_id or point.pure_end:
                continue
            p1 = pure.get((source.source_id, point.temperature_k, 1.0))
            p2 = pure.get((source.source_id, point.temperature_k, 0.0))
            row = zero.get(point.point_id)
            if p1 is None or p2 is None or row is None or not row["percent_error"]:
                continue
            p_raoult = point.liquid_light * p1 + (1.0 - point.liquid_light) * p2
            y_raoult = point.liquid_light * p1 / p_raoult
            dp_measured.append(100.0 * (point.pressure_kpa / p_raoult - 1.0))
            dp_model.append(
                100.0 * (float(row["predicted_pressure_pa"]) / 1000.0 / p_raoult - 1.0)
            )
            dy_measured.append(point.vapour_light - y_raoult)
            dy_model.append(float(row["predicted_vapour_light"]) - y_raoult)
        n = len(dp_measured)
        out[source.source_id] = {
            "n": n,
            "p_measured": sum(dp_measured) / n if n else math.nan,
            "p_model": sum(dp_model) / n if n else math.nan,
            "y_measured": sum(dy_measured) / n if n else math.nan,
            "y_model": sum(dy_model) / n if n else math.nan,
            "y_measured_worst": min(dy_measured, key=lambda v: -abs(v))
            if n
            else math.nan,
            "y_model_worst": min(dy_model, key=lambda v: -abs(v)) if n else math.nan,
        }
    return out


def _fmt(value: float | int, digits: int = 2, sign: bool = False) -> str:
    if isinstance(value, float):
        if math.isnan(value):
            return "n/a"
        return f"{value:+.{digits}f}" if sign else f"{value:.{digits}f}"
    return str(value)


def summary(
    points: Sequence[Point], rows: Sequence[Mapping[str, str]]
) -> dict[str, dict[str, dict[str, float | int]]]:
    by_point = {p.point_id: p for p in points}
    out: dict[str, dict[str, dict[str, float | int]]] = {}
    for source in SOURCES:
        out[source.source_id] = {}
        for model in MODELS:
            pairs = [
                (by_point[r["point_id"]], r)
                for r in rows
                if r["model"] == model
                and by_point[r["point_id"]].source_id == source.source_id
                and not by_point[r["point_id"]].pure_end
            ]
            if pairs:
                out[source.source_id][model] = metrics(pairs)
    return out


def render(root: Path) -> str:
    points = read_points(root)
    rows = read_csv(root / STATES_FILE)
    table = summary(points, rows)
    by_point = {p.point_id: p for p in points}
    lines = [
        "# Peng-Robinson against three independent VLE data sets",
        "",
        "Generated by `python -m tools.run_independent_vle_check`; do not edit by "
        "hand. Read-only: no engine file, validation file or gate was changed.",
        "",
        "## Why",
        "",
        "Every measured state used so far came from one research group (May et al. "
        "2015; Kandil et al. 2010). These three data sets share no author with it, "
        "and two are binaries the project has never been tested on. Seong et al. "
        "(2008) and Lim et al. (2004) share an author (J. S. Lim), so the three "
        "sets count as two further research groups, not three. "
        "Each NIST ThermoML record was hashed and checked field by field; the raw "
        f"files are not redistributed (`{MANIFEST_FILE}`).",
        "",
        "| Source | System | T range / K | mixture states | pure-end states |",
        "|---|---|---|---|---|",
    ]
    for source in SOURCES:
        own = [p for p in points if p.source_id == source.source_id]
        mixture_states = [p for p in own if not p.pure_end]
        temperatures = [p.temperature_k for p in own]
        lines.append(
            f"| {source.citation}, doi:{source.doi} | {SYSTEM_NAMES[source.system_id]} "
            f"| {min(temperatures):.2f}-{max(temperatures):.2f} "
            f"| {len(mixture_states)} | {len(own) - len(mixture_states)} |"
        )
    lines += [
        "",
        "## Bubble pressure of the mixture states",
        "",
        "AARD and bias are percent errors of the predicted bubble pressure; "
        "within U counts states whose error is inside the paper's 95 % expanded "
        "uncertainty. y is the predicted incipient-vapour fraction of the lighter "
        "component against the measured one.",
        "",
        "| System | Model | kij | converged | AARD | bias | worst | within U(p) "
        "| mean abs y error | y within U |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for source in SOURCES:
        for model, m in table[source.source_id].items():
            kijs = sorted(
                {
                    float(r["kij"])
                    for r in rows
                    if r["model"] == model
                    and by_point[r["point_id"]].source_id == source.source_id
                    and not by_point[r["point_id"]].pure_end
                }
            )
            kij_text = (
                f"{kijs[0]:+.4f}"
                if kijs[0] == kijs[-1]
                else f"{kijs[0]:+.4f} to {kijs[-1]:+.4f}"
            )
            lines.append(
                f"| {SYSTEM_NAMES[source.system_id]} | {MODEL_LABELS[model]} "
                f"| {kij_text} "
                f"| {m['converged']}/{m['n']} | {_fmt(m['aard'])} % "
                f"| {_fmt(m['bias'], sign=True)} % | {_fmt(m['worst'], sign=True)} % "
                f"| {m['within_u']}/{m['n']} | {_fmt(m['y_mean_abs'], 4)} "
                f"| {m['y_within_u']}/{m['y_n']} |"
            )
    lines += [
        "",
        "## Pure-component ends",
        "",
        "The x = 0 and x = 1 rows are pure vapour pressures; they test the pure "
        "Peng-Robinson constants and alpha function, with no mixing rule involved.",
        "",
        "| Source | Component | T / K | measured / kPa | U / kPa | PR error |",
        "|---|---|---|---|---|---|",
    ]
    for point in points:
        if not point.pure_end:
            continue
        row = next(r for r in rows if r["point_id"] == point.point_id)
        component = point.light if point.liquid_light == 1.0 else point.heavy
        error = (
            f"{float(row['percent_error']):+.2f} %"
            if row["percent_error"]
            else row["status"]
        )
        lines.append(
            f"| {point.source_id} | {component} | {point.temperature_k:.2f} "
            f"| {point.pressure_kpa:g} | {point.pressure_u_kpa:g} | {error} |"
        )
    yardstick = raoult(points, rows)
    lines += [
        "",
        "## A model-independent yardstick: Raoult's law",
        "",
        "Raoult's law, built from each record's own pure vapour pressures at the "
        "same temperature, needs no equation of state. Mean signed distance from "
        "it, over the mixture states, for the measurement and for Peng-Robinson "
        "(kij = 0). Real mixtures of similar alkanes lie close to it; a data set "
        "far from it while the model is close points at the data, not the model.",
        "",
        "| System | states | p: measured vs Raoult | p: PR vs Raoult "
        "| y: measured vs Raoult | y: PR vs Raoult | largest y: measured "
        "| largest y: PR |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for source in SOURCES:
        r = yardstick[source.source_id]
        lines.append(
            f"| {SYSTEM_NAMES[source.system_id]} | {r['n']} "
            f"| {_fmt(r['p_measured'], sign=True)} % "
            f"| {_fmt(r['p_model'], sign=True)} % "
            f"| {_fmt(r['y_measured'], 4, sign=True)} "
            f"| {_fmt(r['y_model'], 4, sign=True)} "
            f"| {_fmt(r['y_measured_worst'], 4, sign=True)} "
            f"| {_fmt(r['y_model_worst'], 4, sign=True)} |"
        )
    missing = [
        SYSTEM_NAMES[s.system_id] for s in SOURCES if yardstick[s.source_id]["n"] == 0
    ]
    if missing:
        lines += [
            "",
            "n/a: " + ", ".join(missing) + ": the record holds pure vapour pressures "
            "for only one of the two components, so Raoult's law cannot be built "
            "from it.",
        ]
    failed = [(by_point[r["point_id"]], r) for r in rows if not r["percent_error"]]
    lines += ["", "## States without a converged bubble pressure", ""]
    if failed:
        for point, row in failed:
            lines.append(
                f"- {point.point_id} ({point.temperature_k:.2f} K, x = "
                f"{point.liquid_light:g}), {MODEL_LABELS[row['model']]}: "
                f"{row['status']} ({row['diagnostic_codes'] or 'no code'})"
            )
    else:
        lines.append("- None: every state converged under every model.")
    lines += [
        "",
        "## What this shows",
        "",
        *conclusions(table),
        *where_misses(points, rows),
        *yardstick_conclusions(yardstick),
        "- Nothing here changes a default. kij = 0 stays the validated default; "
        "this is evidence for a later, owner-approved decision.",
        "",
    ]
    return "\n".join(lines)


def conclusions(
    table: Mapping[str, Mapping[str, Mapping[str, float | int]]],
) -> list[str]:
    out = []
    for source in SOURCES:
        models = table[source.source_id]
        zero = models["zero"]
        best = min(models, key=lambda m: float(models[m]["aard"]))
        out.append(
            f"- {SYSTEM_NAMES[source.system_id]} ({source.citation}): kij = 0 gives "
            f"{_fmt(zero['aard'])} % AARD with {zero['within_u']}/{zero['n']} "
            f"states within U(p); the lowest AARD is {MODEL_LABELS[best]} "
            f"({_fmt(models[best]['aard'])} %)."
        )
    return out


#: A kij = 0 bubble-pressure error larger than this many times U(p) is a miss.
MISS_FACTOR: Final = 3.0


def where_misses(
    points: Sequence[Point], rows: Sequence[Mapping[str, str]]
) -> list[str]:
    """Where the kij = 0 misses (|error| > MISS_FACTOR x U) are concentrated."""

    by_point = {p.point_id: p for p in points}
    out = []
    for source in SOURCES:
        misses, total = [], 0
        for row in rows:
            point = by_point[row["point_id"]]
            if (
                row["model"] != "zero"
                or point.source_id != source.source_id
                or point.pure_end
                or not row["predicted_pressure_pa"]
            ):
                continue
            total += 1
            error = abs(
                float(row["predicted_pressure_pa"]) / 1000.0 - point.pressure_kpa
            )
            if error > MISS_FACTOR * point.pressure_u_kpa:
                misses.append((point, float(row["percent_error"])))
        if not misses:
            continue
        light = misses[0][0].light
        out.append(
            f"- {SYSTEM_NAMES[source.system_id]}: {len(misses)} of {total} states "
            f"miss by more than {MISS_FACTOR:g} x U(p) at kij = 0, all with "
            f"{light} liquid fraction {min(p.liquid_light for p, _ in misses):.4f}-"
            f"{max(p.liquid_light for p, _ in misses):.4f} and "
            f"T {min(p.temperature_k for p, _ in misses):.2f}-"
            f"{max(p.temperature_k for p, _ in misses):.2f} K "
            f"(errors {min(e for _, e in misses):+.1f} to "
            f"{max(e for _, e in misses):+.1f} %)."
        )
    return out


def yardstick_conclusions(
    yardstick: Mapping[str, Mapping[str, float | int]],
) -> list[str]:
    out = []
    for source in SOURCES:
        r = yardstick[source.source_id]
        if r["n"] == 0:
            continue
        y_measured = abs(float(r["y_measured"]))
        y_model = abs(float(r["y_model"]))
        out.append(
            f"- {SYSTEM_NAMES[source.system_id]}: the measured vapour fraction lies "
            f"{y_measured:.4f} from Raoult's law on average, "
            f"{y_measured / y_model:.1f} times as far as Peng-Robinson "
            f"({y_model:.4f}); the pressures sit {float(r['p_measured']):+.2f} % "
            f"(measured) and {float(r['p_model']):+.2f} % (PR) from it. The "
            "vapour-composition misses therefore say at least as much about the "
            "vapour measurements as about the model; this is a consistency "
            "indication, not proof."
        )
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--records", type=Path, help="directory of ThermoML JSON files")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--render-only", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if not args.render_only:
        if args.records is not None:
            extract_from_directory(root, args.records)
        rows = compute(root, args.workers)
        _write_csv(root / STATES_FILE, ROW_FIELDS, [asdict(r) for r in rows])
    (root / REPORT_FILE).write_text(render(root), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
