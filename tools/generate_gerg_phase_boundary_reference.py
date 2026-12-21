"""GERG-2008 reference values for the phase-boundary check (offline generator).

The measured mixture critical points (Seneviratne et al. 2017) and natural-gas
dew points (Cristancho et al. 2011) are compared with Peng-Robinson in
tools/run_phase_boundary_check.py. To show how much of the remaining error any
equation of state would leave, the same states are also given here for the
GERG-2008 reference model (Kunz & Wagner, J. Chem. Eng. Data 57 (2012) 3032),
as implemented in CoolProp's HEOS backend (MIT licence; Bell et al., Ind. Eng.
Chem. Res. 53 (2014) 2498). CoolProp reports the Kunz-JCED-2012 parameters for
the methane-ethane, methane-propane and ethane-propane pairs.

Run offline (CoolProp is not a project dependency):

    uv run --no-project --python 3.12 --with "CoolProp==6.6.0" \
        python tools/generate_gerg_phase_boundary_reference.py

Writes ``docs/investigations/gerg_phase_boundary_reference.json``.
"""

from __future__ import annotations

import json
from pathlib import Path

import CoolProp  # type: ignore[import-not-found]
import CoolProp.CoolProp as CP  # type: ignore[import-not-found]  # noqa: N811

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs" / "investigations" / "gerg_phase_boundary_reference.json"
#: Methane mole fractions of the measured methane + propane critical points.
CRITICAL_METHANE_FRACTIONS = (0.8344, 0.724, 0.5762)
#: The Cristancho et al. (2011) feed: methane, ethane, propane.
NATURAL_GAS = (0.95039, 0.03961, 0.01)


#: Selection rule: of the stable critical points CoolProp returns, keep the one
#: on the vapour-liquid critical locus, i.e. between the pure-component
#: critical temperatures (methane 190.564 K, propane 369.89 K). Every point
#: CoolProp returned is recorded alongside.
LOCUS_TEMPERATURE_RANGE_K = (190.564, 369.89)


def critical_points() -> list[dict[str, object]]:
    out = []
    low, high = LOCUS_TEMPERATURE_RANGE_K
    for methane in CRITICAL_METHANE_FRACTIONS:
        state = CP.AbstractState("HEOS", "Methane&Propane")
        state.set_mole_fractions([methane, 1.0 - methane])
        everything = state.all_critical_points()
        chosen = [p for p in everything if p.stable and p.p > 0.0 and low < p.T < high]
        if len(chosen) != 1:
            raise RuntimeError(f"expected one locus critical point at {methane}")
        out.append(
            {
                "methane_mole_fraction": methane,
                "temperature_k": float(chosen[0].T),
                "pressure_pa": float(chosen[0].p),
                "all_points_returned": [
                    {
                        "temperature_k": float(p.T),
                        "pressure_pa": float(p.p),
                        "stable": bool(p.stable),
                    }
                    for p in everything
                ],
            }
        )
    return out


def natural_gas() -> dict[str, object]:
    state = CP.AbstractState("HEOS", "Methane&Ethane&Propane")
    state.set_mole_fractions(list(NATURAL_GAS))
    critical = [p for p in state.all_critical_points() if p.stable and p.p > 0.0]
    state.build_phase_envelope("")
    envelope = state.get_phase_envelope_data()
    return {
        "mole_fractions": NATURAL_GAS,
        "critical_points": [
            {"temperature_k": float(p.T), "pressure_pa": float(p.p)} for p in critical
        ],
        "envelope": [
            {"temperature_k": float(t), "pressure_pa": float(p), "vapour_quality": q}
            for t, p, q in zip(envelope.T, envelope.p, envelope.Q, strict=True)
        ],
    }


def main() -> None:
    document = {
        "generator": "tools/generate_gerg_phase_boundary_reference.py",
        "coolprop_version": CoolProp.__version__,
        "coolprop_gitrevision": CoolProp.__gitrevision__,
        "model": (
            "GERG-2008 (CoolProp HEOS backend, Kunz-JCED-2012 mixture parameters)"
        ),
        "critical_point_selection": (
            "stable, positive pressure, and between the pure critical "
            f"temperatures {LOCUS_TEMPERATURE_RANGE_K} K"
        ),
        "methane_propane_critical_points": critical_points(),
        "natural_gas": natural_gas(),
    }
    OUTPUT.write_text(
        json.dumps(document, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"wrote {OUTPUT.name}")


if __name__ == "__main__":
    main()
