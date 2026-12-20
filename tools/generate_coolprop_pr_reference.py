"""Independent Peng-Robinson reference values from CoolProp (offline generator).

Verification, not validation: this asks whether OpenPhase solves the
Peng-Robinson equations correctly, by solving the same equations with a second,
independently written program. CoolProp (MIT licence; Bell, Wronski, Quoilin,
Lemort, Ind. Eng. Chem. Res. 53 (2014) 2498-2508) has its own cubic-EOS
backend, its own critical-point algorithm (Heidemann-Khalil type) and its own
saturation solver.

To compare like with like, every component is loaded into CoolProp as a custom
cubic fluid with the *engine's own* Tc, Pc and acentric factor, read from
``data/component_properties.csv``; kij is set to zero explicitly. Remaining
differences in constants between the two programs (CoolProp's unrounded
Omega_a and Omega_b against the engine's 0.45724 and 0.07780, and its gas
constant) are small and are part of what the comparison measures.

Run offline (CoolProp is not a project dependency, so CI never needs it):

    uv run --no-project --python 3.12 --with "CoolProp==6.6.0" \
        python tools/generate_coolprop_pr_reference.py

It writes ``docs/investigations/coolprop_pr_reference.csv`` and
``docs/investigations/coolprop_pr_reference_provenance.json``. A case CoolProp
cannot solve is written with its error message, never dropped.
"""

from __future__ import annotations

import csv
import hashlib
import itertools
import json
from pathlib import Path

import CoolProp  # type: ignore[import-not-found]
import CoolProp.CoolProp as CP  # type: ignore[import-not-found]  # noqa: N811

ROOT = Path(__file__).resolve().parents[1]
PROPERTIES = ROOT / "data" / "component_properties.csv"
OUTPUT = ROOT / "docs" / "investigations" / "coolprop_pr_reference.csv"
PROVENANCE = ROOT / "docs" / "investigations" / "coolprop_pr_reference_provenance.json"
COMPONENTS = ("methane", "ethane", "propane", "isobutane", "n_butane")
#: Molar masses only label the custom fluids; PR phase equilibrium in mole
#: units does not depend on them. kg/mol.
MOLAR_MASS = {
    "methane": 0.0160428,
    "ethane": 0.03006904,
    "propane": 0.04409562,
    "isobutane": 0.0581222,
    "n_butane": 0.0581222,
}
BINARY_FRACTIONS = (0.1, 0.3, 0.5, 0.7, 0.9)
#: Saturation temperatures as fractions of the mole-fraction-weighted Tc.
SATURATION_REDUCED_T = (0.6, 0.75, 0.9)
#: Multicomponent cases: a lean natural gas (Cristancho et al. 2010 feed) and
#: an equimolar five-component mixture.
MULTICOMPONENT = {
    "natural_gas_c1_c2_c3": {"methane": 0.95039, "ethane": 0.03961, "propane": 0.01},
    "equimolar_five": {name: 0.2 for name in COMPONENTS},
}
FIELDS = (
    "case_id",
    "kind",
    "components",
    "mole_fractions",
    "temperature_k",
    "reference_temperature_k",
    "reference_pressure_pa",
    "reference_status",
    "reference_message",
)


def engine_constants() -> dict[str, dict[str, float]]:
    constants: dict[str, dict[str, float]] = {name: {} for name in COMPONENTS}
    with PROPERTIES.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["component_id"] in constants:
                constants[row["component_id"]][row["property"]] = float(row["value"])
    return constants


def register(constants: dict[str, dict[str, float]]) -> None:
    fluids = [
        {
            "name": f"OP_{name}",
            "CAS": f"OP-{name}",
            "Tc": values["critical_temperature"],
            "Tc_units": "K",
            "pc": values["critical_pressure"],
            "pc_units": "Pa",
            "acentric": values["acentric_factor"],
            "molemass": MOLAR_MASS[name],
            "molemass_units": "kg/mol",
            "aliases": [],
        }
        for name, values in constants.items()
    ]
    CP.add_fluids_as_JSON("PR", json.dumps(fluids))


def state(names: tuple[str, ...], fractions: tuple[float, ...]) -> object:
    backend = CP.AbstractState("PR", "&".join(f"OP_{n}" for n in names))
    for i, j in itertools.combinations(range(len(names)), 2):
        backend.set_binary_interaction_double(i, j, "kij", 0.0)
    backend.set_mole_fractions(list(fractions))
    return backend


def critical_row(
    case_id: str, names: tuple[str, ...], fractions: tuple[float, ...]
) -> dict[str, object]:
    row: dict[str, object] = {
        "case_id": case_id,
        "kind": "critical",
        "components": "|".join(names),
        "mole_fractions": "|".join(repr(f) for f in fractions),
        "temperature_k": "",
    }
    try:
        points = state(names, fractions).all_critical_points()  # type: ignore[attr-defined]
    except Exception as error:  # noqa: BLE001 - CoolProp raises ValueError/RuntimeError
        return {
            **row,
            "reference_temperature_k": "",
            "reference_pressure_pa": "",
            "reference_status": "error",
            "reference_message": str(error)[:200],
        }
    stable = [p for p in points if p.stable and p.p > 0.0]
    if len(stable) != 1:
        return {
            **row,
            "reference_temperature_k": "",
            "reference_pressure_pa": "",
            "reference_status": "not_unique",
            "reference_message": "; ".join(
                f"T={p.T!r} p={p.p!r} stable={p.stable}" for p in points
            )[:200],
        }
    point = stable[0]
    return {
        **row,
        "reference_temperature_k": repr(float(point.T)),
        "reference_pressure_pa": repr(float(point.p)),
        "reference_status": "converged",
        "reference_message": "",
    }


def saturation_row(
    case_id: str,
    kind: str,
    names: tuple[str, ...],
    fractions: tuple[float, ...],
    temperature_k: float,
) -> dict[str, object]:
    row: dict[str, object] = {
        "case_id": case_id,
        "kind": kind,
        "components": "|".join(names),
        "mole_fractions": "|".join(repr(f) for f in fractions),
        "temperature_k": repr(temperature_k),
        "reference_temperature_k": repr(temperature_k),
    }
    try:
        backend = state(names, fractions)
        backend.update(CP.QT_INPUTS, 0.0 if kind == "bubble" else 1.0, temperature_k)  # type: ignore[attr-defined]
        pressure = float(backend.p())  # type: ignore[attr-defined]
    except Exception as error:  # noqa: BLE001
        return {
            **row,
            "reference_pressure_pa": "",
            "reference_status": "error",
            "reference_message": str(error)[:200],
        }
    return {
        **row,
        "reference_pressure_pa": repr(pressure),
        "reference_status": "converged",
        "reference_message": "",
    }


def cases(constants: dict[str, dict[str, float]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for first, second in itertools.combinations(COMPONENTS, 2):
        for z in BINARY_FRACTIONS:
            names = (first, second)
            fractions = (z, round(1.0 - z, 10))
            tag = f"{first}+{second}@{z:.1f}"
            rows.append(critical_row(f"crit:{tag}", names, fractions))
            weighted_tc = sum(
                f * constants[n]["critical_temperature"]
                for n, f in zip(names, fractions, strict=True)
            )
            for reduced in SATURATION_REDUCED_T:
                temperature = round(reduced * weighted_tc, 3)
                for kind in ("bubble", "dew"):
                    rows.append(
                        saturation_row(
                            f"{kind}:{tag}:Tr{reduced}",
                            kind,
                            names,
                            fractions,
                            temperature,
                        )
                    )
    for label, feed in MULTICOMPONENT.items():
        names = tuple(feed)
        fractions = tuple(feed.values())
        rows.append(critical_row(f"crit:{label}", names, fractions))
        weighted_tc = sum(
            f * constants[n]["critical_temperature"]
            for n, f in zip(names, fractions, strict=True)
        )
        for reduced in SATURATION_REDUCED_T:
            temperature = round(reduced * weighted_tc, 3)
            for kind in ("bubble", "dew"):
                rows.append(
                    saturation_row(
                        f"{kind}:{label}:Tr{reduced}",
                        kind,
                        names,
                        fractions,
                        temperature,
                    )
                )
    return rows


def main() -> None:
    constants = engine_constants()
    register(constants)
    rows = cases(constants)
    with OUTPUT.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    provenance = {
        "generator": "tools/generate_coolprop_pr_reference.py",
        "coolprop_version": CoolProp.__version__,
        "coolprop_gitrevision": CoolProp.__gitrevision__,
        "backend": (
            "PR (CoolProp cubic backend), custom fluids with the engine's constants"
        ),
        "kij": 0.0,
        "component_properties_sha256": hashlib.sha256(PROPERTIES.read_bytes())
        .hexdigest()
        .upper(),
        "constants_used": constants,
        "binary_fractions": BINARY_FRACTIONS,
        "saturation_reduced_temperatures": SATURATION_REDUCED_T,
        "multicomponent_feeds": MULTICOMPONENT,
        "case_count": len(rows),
        "converged_count": sum(r["reference_status"] == "converged" for r in rows),
    }
    PROVENANCE.write_text(
        json.dumps(provenance, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"{len(rows)} cases, {provenance['converged_count']} converged")


if __name__ == "__main__":
    main()
