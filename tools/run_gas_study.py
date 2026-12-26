"""CO2, N2 and H2S mixtures: the engine against published bubble pressures.

Read-only with respect to the engine and ``data/``. Every bubble pressure in the
14 NIST ThermoML records listed in ``SOURCES`` for a pair that contains CO2, N2
or H2S is solved twice with the production bubble solver (Newton off): with the
engine default ``kij = 0`` and with the PPR78 prediction of
``pvt_phase_simulator.eos.predictive_kij``. Nothing is fitted.

The extractor identifies compounds by InChIKey, reads the phase of every
composition, and pairs vapour compositions with pressures by ``(T, x)``, never by
position. Pure ends (x = 0 or 1) and the liquid-liquid data sets are left out.
The raw records are hashed in the manifest but not redistributed, the policy of
the May et al. manifests.

    python -m tools.run_gas_study --records DIR   # extract, solve and report
    python -m tools.run_gas_study --solve         # solve committed points
    python -m tools.run_gas_study --render-only   # report only
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import fmean, median
from typing import Any, Final

from pvt_phase_simulator.component_database import get_component
from pvt_phase_simulator.eos.mixing_rules import SolidCarbonDioxideError
from pvt_phase_simulator.eos.predictive_kij import predict_binary_interactions
from pvt_phase_simulator.eos.saturation_pressure import (
    SaturationKind,
    SaturationStatus,
    calculate_saturation_pressure,
)
from pvt_phase_simulator.fluid_models import FluidMixture, MixtureComponent

FOLDER: Final = Path("docs/investigations")
POINTS: Final = FOLDER / "gas_vle_points.csv"
MANIFEST: Final = FOLDER / "gas_vle_manifest.json"
RESULTS: Final = FOLDER / "gas_study.csv"
REPORT: Final = FOLDER / "gas_study.md"
MODELS: Final = ("zero", "ppr78")

#: Gases first, so the first component of every pair is a gas.
INCHIKEYS: Final = {
    "CURLTUGMZLYLDI-UHFFFAOYSA-N": "carbon_dioxide",
    "IJGRMHOSHXDMSA-UHFFFAOYSA-N": "nitrogen",
    "RWSOTUBLDIXVET-UHFFFAOYSA-N": "hydrogen_sulfide",
    "VNWKTOKETHGBQD-UHFFFAOYSA-N": "methane",
    "OTMSDBZUPAUEDD-UHFFFAOYSA-N": "ethane",
    "ATUOYWHBWRKTHZ-UHFFFAOYSA-N": "propane",
    "NNPPMTNAJDCUHE-UHFFFAOYSA-N": "isobutane",
    "IJDNQMDRQITEOD-UHFFFAOYSA-N": "n_butane",
}
ORDER: Final = tuple(INCHIKEYS.values())
GASES: Final = ORDER[:3]
LABELS: Final = {
    "carbon_dioxide": "CO2",
    "nitrogen": "N2",
    "hydrogen_sulfide": "H2S",
    "methane": "methane",
    "ethane": "ethane",
    "propane": "propane",
    "isobutane": "isobutane",
    "n_butane": "n-butane",
}
#: source id: (DOI, bubble-pressure or liquid-composition data sets,
#: vapour-composition data sets paired by (T, x)).
SOURCES: Final[Mapping[str, tuple[str, tuple[int, ...], tuple[int, ...]]]] = {
    "kim2005": ("10.1016/j.fluid.2005.09.006", (3,), (4,)),
    "tanaka2009": ("10.1021/je800938s", (1,), (2,)),
    "nagata2011": ("10.1016/j.jct.2010.09.004", (1, 3), (2, 4)),
    "petropoulou2018": ("10.1016/j.fluid.2018.01.011", (1,), ()),
    "ahmad2014": ("10.1016/j.fluid.2013.11.009", (2, 8), ()),
    "susial2019": ("10.1016/j.jct.2019.03.027", (2,), ()),
    "westman2016": ("10.1016/j.fluid.2015.09.034", (2,), ()),
    "lasala2016": ("10.1016/j.fluid.2016.05.015", (2,), (1,)),
    "chapoy2013": ("10.1016/j.fluid.2013.07.050", (1,), (2,)),
    "coquelet2014": ("10.1016/j.fluid.2014.09.025", (3,), (4,)),
    "dicko2012": ("10.1021/je300111m", (4, 5), ()),
    "lobo2006": ("10.1016/j.jct.2006.03.013", (6, 7, 8), ()),
    "han2012": ("10.1021/je201299u", (3,), (4,)),
    "janisch2007": ("10.1021/je700210n", (1, 2, 5, 6), (4, 8)),
}
#: (source, data set) whose record gives the liquid fraction to the wrong
#: component, with the reason. The two fractions are exchanged on extraction.
EXCHANGED: Final[Mapping[tuple[str, int], str]] = {
    ("ahmad2014", 8): (
        "The two components of the CO2 + methane liquid were exchanged: the record "
        "gives 5.27 and 2.6 % CO2, and 94.73 and 97.4 % is used. The states are at "
        "278 to 302 K, far above the critical temperature of methane (190.6 K), "
        "where a liquid of 95 or 97 % methane cannot exist. The paper is about "
        "impurities in captured CO2, and its CO2 + N2 liquids have 94.5 and "
        "97.52 % CO2. The printed table has not been seen."
    ),
}
POINT_FIELDS: Final = (
    "point_id",
    "source_id",
    "component_1",
    "component_2",
    "temperature_k",
    "liquid_fraction_1",
    "pressure_kpa",
    "pressure_u_kpa",
    "vapour_fraction_1",
)


# --- extraction -----------------------------------------------------------------


def _choice(node: Mapping[str, Any]) -> Any:
    return next(value for key, value in node.items() if key != "tml_elements")


def _is_liquid(phase: str | None) -> bool:
    return phase == "Liquid"


def _data_set(
    document: Mapping[str, Any], number: int
) -> tuple[tuple[str, str], list[dict[str, float]]]:
    """Rows of one binary data set: T, P, x (liquid), y (gas), pressure U."""

    names = {
        item["RegNum"]["nOrgNum"]: INCHIKEYS.get(item.get("sStandardInChIKey", ""))
        for item in document["Compound"]
    }
    data = next(
        item
        for item in document["PureOrMixtureData"]
        if item["nPureOrMixtureDataNumber"] == number
    )
    found = [names[item["RegNum"]["nOrgNum"]] for item in data["Component"]]
    if len(found) != 2 or None in found:
        raise ValueError(f"data set {number} is not a binary of known compounds")
    first, second = sorted((str(item) for item in found), key=ORDER.index)
    properties = {item["nPropNumber"]: item for item in data["Property"]}
    variables = {item["nVarNumber"]: item for item in data.get("Variable", [])}

    def fraction(value: float, compound: int) -> float:
        return value if names[compound] == first else 1.0 - value

    rows: list[dict[str, float]] = []
    for entry in data["NumValues"]:
        row: dict[str, float] = {}
        for item in data.get("Constraint", []):
            kind = _choice(item["ConstraintID"]["ConstraintType"])
            if kind != "Temperature, K":
                raise ValueError(f"unexpected constraint {kind}")
            row["temperature_k"] = float(item["nConstraintValue"])
        for item in entry["VariableValue"]:
            variable = variables[item["nVarNumber"]]
            kind = _choice(variable["VariableID"]["VariableType"])
            value = float(item["nVarValue"])
            if kind == "Temperature, K":
                row["temperature_k"] = value
            elif kind == "Pressure, kPa":
                row["pressure_kpa"] = value
            elif kind == "Mole fraction":
                if not _is_liquid(variable["VarPhaseID"]["eVarPhase"]):
                    raise ValueError("the composition variable is not the liquid's")
                compound = variable["VariableID"]["RegNum"]["nOrgNum"]
                row["liquid"] = fraction(value, compound)
            else:
                raise ValueError(f"unexpected variable {kind}")
        for item in entry["PropertyValue"]:
            identity = properties[item["nPropNumber"]]
            method = identity["Property-MethodID"]
            name = _choice(method["PropertyGroup"])["ePropName"]
            value = float(item["nPropValue"])
            if name == "Vapor or sublimation pressure, kPa":
                row["pressure_kpa"] = value
                uncertainty = item.get("CombinedUncertainty", {})
                if "nCombExpandUncertValue" in uncertainty:
                    row["pressure_u_kpa"] = float(uncertainty["nCombExpandUncertValue"])
            elif name == "Mole fraction":
                key = (
                    "liquid"
                    if _is_liquid(identity["PropPhaseID"]["ePropPhase"])
                    else "vapour"
                )
                row[key] = fraction(value, method["RegNum"]["nOrgNum"])
            else:
                raise ValueError(f"unexpected property {name}")
        rows.append(row)
    return (first, second), rows


def _key(pair: tuple[str, str], row: Mapping[str, float]) -> tuple[Any, ...]:
    return (*pair, row["temperature_k"], round(row["liquid"], 6))


def extract(records: Path) -> tuple[list[dict[str, str]], dict[str, Any]]:
    points: list[dict[str, str]] = []
    sources: list[dict[str, Any]] = []
    for source, (doi, liquid_sets, vapour_sets) in SOURCES.items():
        folder = doi.replace("/", "_")
        raw = (records / folder / f"{folder}.json").read_bytes()
        document = json.loads(raw)
        citation = document["Citation"]
        if citation["sDOI"].lower() != doi:
            raise ValueError(f"{source}: the record is {citation['sDOI']}")
        vapour = {
            _key(pair, row): row["vapour"]
            for number in vapour_sets
            for pair, rows in [_data_set(document, number)]
            for row in rows
        }
        count = 0
        for number in liquid_sets:
            pair, rows = _data_set(document, number)
            for row in rows:
                if (source, number) in EXCHANGED:
                    row["liquid"] = 1.0 - row["liquid"]
                if not 0.0 < row["liquid"] < 1.0:
                    continue
                count += 1
                uncertainty = row.get("pressure_u_kpa")
                gas = vapour.get(_key(pair, row))
                points.append(
                    {
                        "point_id": f"{source}_{count:03d}",
                        "source_id": source,
                        "component_1": pair[0],
                        "component_2": pair[1],
                        "temperature_k": repr(row["temperature_k"]),
                        "liquid_fraction_1": f"{row['liquid']:.6g}",
                        "pressure_kpa": repr(row["pressure_kpa"]),
                        "pressure_u_kpa": ""
                        if uncertainty is None
                        else f"{uncertainty:g}",
                        "vapour_fraction_1": "" if gas is None else f"{gas:.6g}",
                    }
                )
        sources.append(
            {
                "source_id": source,
                "doi": doi,
                "title": citation["sTitle"],
                "authors": [name.split("[")[0].strip() for name in citation["sAuthor"]],
                "year": citation.get("yrPubYr"),
                "thermoml_json_url": f"https://trc.nist.gov/ThermoML/{doi}.json",
                "raw_json_bytes": len(raw),
                "raw_json_sha256": hashlib.sha256(raw).hexdigest().upper(),
                "liquid_data_sets": list(liquid_sets),
                "vapour_data_sets": list(vapour_sets),
                "mixture_points": count,
            }
        )
        corrections = [
            {"data_set": number, "what": EXCHANGED[source, number]}
            for number in liquid_sets
            if (source, number) in EXCHANGED
        ]
        if corrections:
            sources[-1]["corrections"] = corrections
    return points, {
        "status": "Investigation data only; not part of data/ or the validation gates.",
        "access_date": "2026-12-21",
        "raw_snapshot_retained": False,
        "raw_snapshot_policy": (
            "Same policy as data/experimental/may_2015_*_manifest.json: each NIST "
            "JSON was inspected and hashed but is not redistributed."
        ),
        "points_csv": POINTS.as_posix(),
        "sources": sources,
    }


# --- solving --------------------------------------------------------------------


def read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def write(path: Path, rows: Sequence[Mapping[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def solve(point: Mapping[str, str], model: str) -> dict[str, str]:
    """The engine's bubble pressure at one measured temperature and liquid."""

    first = float(point["liquid_fraction_1"])
    mixture = FluidMixture(
        (
            MixtureComponent(get_component(point["component_1"]), first),
            MixtureComponent(get_component(point["component_2"]), 1.0 - first),
        )
    )
    temperature = float(point["temperature_k"])
    kij = 0.0
    status, pressure, vapour = "refused_solid_co2", None, None
    try:
        interactions = None
        if model == "ppr78":
            interactions = predict_binary_interactions(mixture, temperature)
            kij = next(iter(interactions.values()))
        result = calculate_saturation_pressure(
            mixture,
            temperature,
            SaturationKind.BUBBLE_POINT,
            binary_interactions=interactions,
        )
        status = result.status.value
        if result.status is SaturationStatus.CONVERGED:
            pressure = result.pressure_pa
            if result.incipient_composition is not None:
                vapour = result.incipient_composition[0]
    except SolidCarbonDioxideError:
        pass
    return {
        "point_id": point["point_id"],
        "model": model,
        "kij": f"{kij:.6f}",
        "status": status,
        "predicted_kpa": "" if pressure is None else f"{pressure / 1e3:.6g}",
        "predicted_vapour_1": "" if vapour is None else f"{vapour:.6g}",
    }


def _solve(task: tuple[Mapping[str, str], str]) -> dict[str, str]:
    return solve(*task)


def solve_all(points: Sequence[Mapping[str, str]]) -> list[dict[str, str]]:
    tasks = [(point, model) for point in points for model in MODELS]
    workers = max(1, (os.cpu_count() or 2) - 2)
    with ProcessPoolExecutor(workers) as pool:
        return list(pool.map(_solve, tasks, chunksize=8))


# --- report ---------------------------------------------------------------------


def statistics(errors: Sequence[float]) -> str:
    if not errors:
        return "– | – | –"
    size = [abs(value) for value in errors]
    return f"{fmean(size):.2f} | {median(size):.2f} | {max(errors, key=abs):+.1f}"


def errors_by_model(
    points: Iterable[Mapping[str, str]], results: Mapping[tuple[str, str], Any]
) -> dict[str, dict[str, float]]:
    """Percent bubble-pressure error per model and converged point."""

    errors: dict[str, dict[str, float]] = {model: {} for model in MODELS}
    for point in points:
        for model in MODELS:
            predicted = results[(point["point_id"], model)]["predicted_kpa"]
            if predicted:
                measured = float(point["pressure_kpa"])
                errors[model][point["point_id"]] = 100.0 * (
                    float(predicted) / measured - 1.0
                )
    return errors


def render(
    points: Sequence[Mapping[str, str]],
    rows: Sequence[Mapping[str, str]],
    manifest: Mapping[str, Any],
) -> str:
    results = {(row["point_id"], row["model"]): row for row in rows}
    refused = sum(
        results[(point["point_id"], "ppr78")]["status"] == "refused_solid_co2"
        for point in points
    )
    pairs = sorted(
        {(point["component_1"], point["component_2"]) for point in points},
        key=lambda pair: (ORDER.index(pair[0]), ORDER.index(pair[1])),
    )
    every = errors_by_model(points, results)
    common = sorted(set(every["zero"]) & set(every["ppr78"]))
    lines = [
        "# CO2, N2 and H2S mixtures: the engine against published bubble pressures",
        "",
        "Generated by `python -m tools.run_gas_study` from `gas_vle_points.csv` and",
        "`gas_study.csv`. The production bubble solver, two kij choices, nothing",
        "fitted: the engine default kij = 0, and the PPR78 prediction of",
        "`pvt_phase_simulator.eos.predictive_kij`.",
        "",
        f"**{len(points)} measured mixture states, {len(pairs)} of the 18 pairs that",
        f"contain one of the three gases, {len(manifest['sources'])} papers.**",
        f"{refused} states with CO2 lie below 216.6 K and are refused by the engine.",
        "",
        "## Result on the states both choices solve",
        "",
        f"{len(common)} states. Error of the bubble pressure, percent.",
        "",
        "| kij | average size | median size | worst | states solved |",
        "|---|---|---|---|---|",
    ]
    names = {"zero": "0 (engine default)", "ppr78": "PPR78 (predicted)"}
    for model in MODELS:
        shared = [every[model][name] for name in common]
        lines.append(
            f"| {names[model]} | {statistics(shared)} | "
            f"{len(every[model])} of {len(points)} |"
        )
    lines += [
        "",
        "## By pair, PPR78",
        "",
        "Each row uses the states PPR78 solves. `U` is the average stated expanded",
        "uncertainty of the measured pressure, where the record gives one.",
        "",
        "| Pair | T (K) | U % | average size | median size | worst | solved | "
        "average size at kij = 0 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for pair in pairs:
        group = [p for p in points if (p["component_1"], p["component_2"]) == pair]
        own = errors_by_model(group, results)
        temperatures = [float(p["temperature_k"]) for p in group]
        uncertainty = [
            100.0 * float(p["pressure_u_kpa"]) / float(p["pressure_kpa"])
            for p in group
            if p["pressure_u_kpa"]
        ]
        zero = [abs(value) for value in own["zero"].values()]
        lines.append(
            f"| {LABELS[pair[0]]} + {LABELS[pair[1]]} | "
            f"{min(temperatures):.0f}–{max(temperatures):.0f} | "
            f"{f'{fmean(uncertainty):.1f}' if uncertainty else 'not given'} | "
            f"{statistics(list(own['ppr78'].values()))} | "
            f"{len(own['ppr78'])} of {len(group)} | "
            f"{f'{fmean(zero):.1f}' if zero else '–'} |"
        )
    measured_pairs = set(pairs)
    missing = [
        f"{LABELS[gas]} + {LABELS[other]}"
        for gas in GASES
        for other in ORDER[ORDER.index(gas) + 1 :]
        if (gas, other) not in measured_pairs
    ]
    statuses: dict[str, int] = {}
    for point in points:
        status = results[(point["point_id"], "ppr78")]["status"]
        statuses[status] = statuses.get(status, 0) + 1
    lines += [
        "",
        "## What is not covered",
        "",
        f"- No bubble pressures were found for {len(missing)} pairs: "
        + ", ".join(missing)
        + ". PPR78 predicts a kij for them; its accuracy there is not checked here,"
        " but in the later [fitted kij study](fitted_kij_study.md).",
        "- Every solver outcome with PPR78: "
        + ", ".join(f"{name} {count}" for name, count in sorted(statuses.items()))
        + ". States that are not solved are counted, never scored as zero error.",
        "- The worst state, `coquelet2014_004` (methane + H2S at 186 K, +75 %), is",
        "  not a failed solve: the new phase the engine finds there is dense",
        "  (compressibility about 0.20), a second liquid. Below about 200 K the",
        "  model predicts two liquids for this pair, and Coquelet et al. measured",
        "  liquid-liquid equilibrium there as well; those data sets are left out.",
        "- Only binaries are compared. Mixtures of three components are in the",
        "  fitted kij study.",
        "- Bubble pressures only; dew pressures are not scored.",
        "- PPR78 was fitted by its authors to a large literature database, which may",
        "  include the papers here published before 2008. The later ones are",
        "  predictions.",
        "",
        "## Sources",
        "",
    ]
    for source in manifest["sources"]:
        authors = ", ".join(name.split(",")[0] for name in source["authors"][:3])
        more = " and others" if len(source["authors"]) > 3 else ""
        lines.append(
            f"- `{source['source_id']}`: {authors}{more} ({source['year']}), "
            f"{source['title'].rstrip('.')}, doi:{source['doi']} "
            f"({source['mixture_points']} states)."
            + "".join(
                f" Corrected here: {item['what'][0].lower()}{item['what'][1:]}"
                for item in source.get("corrections", ())
            )
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--records", type=Path)
    mode.add_argument("--solve", action="store_true")
    mode.add_argument("--render-only", action="store_true")
    arguments = parser.parse_args()
    if arguments.records is not None:
        points, manifest = extract(arguments.records)
        write(POINTS, points)
        manifest["points_csv_sha256"] = (
            hashlib.sha256(POINTS.read_bytes()).hexdigest().upper()
        )
        MANIFEST.write_bytes((json.dumps(manifest, indent=2) + "\n").encode())
    if not arguments.render_only:
        write(RESULTS, solve_all(read(POINTS)))
    REPORT.write_bytes(
        render(
            read(POINTS),
            read(RESULTS),
            json.loads(MANIFEST.read_text(encoding="utf-8")),
        ).encode()
    )


if __name__ == "__main__":
    main()
