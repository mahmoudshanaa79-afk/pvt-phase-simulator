"""Deterministic, calculation-free exports for the submitted UI case."""

from __future__ import annotations

import csv
import json
from collections.abc import Iterator, Mapping, Sequence
from io import StringIO
from typing import Final, Literal

from pvt_phase_simulator.eos.critical_point import MixtureCriticalPointResult
from pvt_phase_simulator.eos.flash import TwoPhaseFlashResult
from pvt_phase_simulator.eos.phase_envelope import (
    PhaseEnvelopeBranchResult,
    PhaseEnvelopePoint,
    PhaseEnvelopeResult,
)
from pvt_phase_simulator.eos.saturation_pressure import SaturationPressureResult
from pvt_phase_simulator_ui.adapters import (
    ALL_COMPONENT_NAMES,
    KIJ_PAIR_LABELS,
    ScientificInputs,
    adapt_critical_result,
    adapt_flash_result,
    binary_interaction_assumption,
    effective_kij,
    pairs_present,
)
from pvt_phase_simulator_ui.solver_codes import explain_codes
from pvt_phase_simulator_ui.sweeps import SweepPoint, SweepResult
from pvt_phase_simulator_ui.units import (
    DEFAULT_UNITS,
    UnitPreferences,
    pressure_from_pa,
    temperature_from_k,
)

EXPORT_SCHEMA_NAME = "pvt-phase-simulator-current-case"
EXPORT_SCHEMA_VERSION = "1.2.0"


def _enum_value(value: object) -> str:
    return str(value.value if hasattr(value, "value") else value)


def _available(value: object) -> dict[str, object]:
    return {"status": "available", "value": value}


def _missing(
    status: Literal["not_applicable", "unavailable"], reason: str
) -> dict[str, object]:
    return {"status": status, "value": None, "reason": reason}


def _optional_result_value(
    value: object | None, *, not_applicable: bool, reason: str
) -> dict[str, object]:
    if value is not None:
        return _available(value)
    if not_applicable:
        return _missing("not_applicable", reason)
    return _missing(
        "unavailable", "The calculated production result did not supply it."
    )


def _flash_export(result: TwoPhaseFlashResult) -> dict[str, object]:
    view = adapt_flash_result(result)
    phase_state = _enum_value(view.phase_state)
    single_phase = phase_state == "single_phase"
    two_phase = phase_state == "two_phase"
    split_reason = "No two-phase split was required for this single-phase result."
    single_reason = "A selected single-phase Z is not applicable to a two-phase result."
    split_required: object
    if single_phase:
        split_required = False
    elif two_phase:
        split_required = True
    else:
        split_required = _missing(
            "unavailable",
            "The phase classification does not establish whether a split is required.",
        )
    return {
        "calculation_status": "calculated",
        "phase_classification": phase_state,
        "phase_stability_status": _enum_value(result.phase_stability.status),
        "solver_status": _enum_value(view.convergence_status),
        "termination_or_failure_reason": view.failure_reason,
        "two_phase_split_required": split_required,
        "iteration_count": view.iteration_count,
        "vapor_fraction": _optional_result_value(
            view.vapor_fraction, not_applicable=single_phase, reason=split_reason
        ),
        "liquid_fraction": _optional_result_value(
            view.liquid_fraction, not_applicable=single_phase, reason=split_reason
        ),
        "liquid_z": _optional_result_value(
            view.liquid_z, not_applicable=single_phase, reason=split_reason
        ),
        "vapor_z": _optional_result_value(
            view.vapor_z, not_applicable=single_phase, reason=split_reason
        ),
        "selected_single_phase_z": _optional_result_value(
            view.single_phase_z, not_applicable=two_phase, reason=single_reason
        ),
        "liquid_composition": _optional_result_value(
            view.liquid_composition, not_applicable=single_phase, reason=split_reason
        ),
        "vapor_composition": _optional_result_value(
            view.vapor_composition, not_applicable=single_phase, reason=split_reason
        ),
        "k_values": _optional_result_value(
            view.final_k_values, not_applicable=single_phase, reason=split_reason
        ),
        "equilibrium_residuals": _optional_result_value(
            view.equilibrium_residuals or None,
            not_applicable=single_phase,
            reason=split_reason,
        ),
        "material_balance_residuals": _optional_result_value(
            view.material_balance_residuals or None,
            not_applicable=single_phase,
            reason=split_reason,
        ),
    }


def _display_state(
    temperature_k: float, pressure_pa: float, units: UnitPreferences
) -> dict[str, object]:
    return {
        "temperature": temperature_from_k(temperature_k, units.temperature),
        "temperature_unit": units.temperature.value,
        "pressure": pressure_from_pa(pressure_pa, units.pressure),
        "pressure_unit": units.pressure.value,
        "temperature_k": temperature_k,
        "pressure_pa": pressure_pa,
    }


def _kij_parameters(
    fractions: Sequence[float], kij: Sequence[float]
) -> dict[str, object]:
    """The kij used per pair, only when one is non-zero (kij = 0 adds nothing)."""

    used = effective_kij(fractions, kij)
    if not any(value != 0.0 for value in used):
        return {}
    present = pairs_present(fractions)
    return {
        "binary_interaction_parameters": {
            label: value
            for label, value, here in zip(KIJ_PAIR_LABELS, used, present, strict=True)
            if here
        }
    }


def _diagnostic_fields(codes: Sequence[str]) -> dict[str, object]:
    """The engine's codes verbatim, and plain-language text for explained ones."""

    return {
        "diagnostic_codes": list(codes),
        "diagnostic_explanations": [
            {"codes": item.label, "text": item.text} for item in explain_codes(codes)
        ],
    }


def _saturation_direction_export(
    result: SaturationPressureResult, units: UnitPreferences
) -> dict[str, object]:
    reason = "The production solver reported no unique saturation pressure."
    pressure = result.pressure_pa if result.status.value == "converged" else None
    return {
        "solver_status": _enum_value(result.status),
        "failure_reason": result.failure_reason,
        "pressure_pa": _optional_result_value(
            pressure, not_applicable=False, reason=reason
        ),
        "pressure": _optional_result_value(
            None if pressure is None else pressure_from_pa(pressure, units.pressure),
            not_applicable=False,
            reason=reason,
        ),
        "pressure_unit": units.pressure.value,
        **_diagnostic_fields(tuple(item.code for item in result.diagnostics)),
    }


def _saturation_export(
    results: tuple[SaturationPressureResult, SaturationPressureResult],
    units: UnitPreferences,
) -> dict[str, object]:
    bubble, dew = results
    return {
        "calculation_status": "calculated",
        "temperature_k": bubble.temperature_k,
        "bubble_point": _saturation_direction_export(bubble, units),
        "dew_point": _saturation_direction_export(dew, units),
    }


def _envelope_point_export(
    point: PhaseEnvelopePoint, units: UnitPreferences
) -> dict[str, object]:
    saturation = point.saturation_result
    return {
        "status": _enum_value(point.status),
        **_display_state(point.temperature_k, point.pressure_pa, units),
        "parent_composition": saturation.parent_composition,
        "incipient_composition": saturation.incipient_composition,
        "k_values": saturation.k_values,
        "equilibrium_residuals": saturation.fugacity_equilibrium_residuals,
        "maximum_equilibrium_residual": (
            saturation.maximum_fugacity_equilibrium_residual
        ),
        "composition_sum_residual": saturation.composition_sum_residual,
        "pressure_residual": saturation.pressure_residual,
    }


def _envelope_branch_export(
    branch: PhaseEnvelopeBranchResult, units: UnitPreferences
) -> dict[str, object]:
    return {
        "branch_kind": _enum_value(branch.branch_kind),
        "termination_status": _enum_value(branch.termination_reason),
        "termination_message": branch.termination_message,
        "accepted_point_count": len(branch.points),
        "rejected_attempt_count": len(branch.rejected_attempts),
        **_diagnostic_fields(tuple(item.code for item in branch.diagnostics)),
        "points": [_envelope_point_export(point, units) for point in branch.points],
    }


def _envelope_export(
    result: PhaseEnvelopeResult, units: UnitPreferences
) -> dict[str, object]:
    return {
        "calculation_status": "calculated",
        "bubble_branch": _envelope_branch_export(result.bubble_branch, units),
        "dew_branch": _envelope_branch_export(result.dew_branch, units),
    }


def _critical_export(
    result: MixtureCriticalPointResult, units: UnitPreferences
) -> dict[str, object]:
    view = adapt_critical_result(result)
    reason = "No certified critical value is available from this production result."
    display_temperature = (
        None
        if view.temperature_k is None
        else temperature_from_k(view.temperature_k, units.temperature)
    )
    display_pressure = (
        None
        if view.pressure_pa is None
        else pressure_from_pa(view.pressure_pa, units.pressure)
    )
    return {
        "calculation_status": "calculated",
        "solver_status": _enum_value(view.status),
        "certified": view.certified,
        "termination_reason": view.termination_reason,
        "iteration_count": view.iterations,
        "temperature_k": _optional_result_value(
            view.temperature_k, not_applicable=False, reason=reason
        ),
        "pressure_pa": _optional_result_value(
            view.pressure_pa, not_applicable=False, reason=reason
        ),
        "temperature": _optional_result_value(
            display_temperature, not_applicable=False, reason=reason
        ),
        "temperature_unit": units.temperature.value,
        "pressure": _optional_result_value(
            display_pressure, not_applicable=False, reason=reason
        ),
        "pressure_unit": units.pressure.value,
        "lambda_min": _optional_result_value(
            result.lambda_min, not_applicable=False, reason=reason
        ),
        "cubic_coefficient": _optional_result_value(
            result.cubic_coefficient, not_applicable=False, reason=reason
        ),
        "scaled_residual_norm": _optional_result_value(
            result.scaled_residual_norm, not_applicable=False, reason=reason
        ),
        "critical_direction": _optional_result_value(
            result.critical_direction, not_applicable=False, reason=reason
        ),
    }


def build_export_document(
    inputs: ScientificInputs,
    *,
    flash_result: TwoPhaseFlashResult | None = None,
    envelope_result: PhaseEnvelopeResult | None = None,
    critical_result: MixtureCriticalPointResult | None = None,
    saturation_results: (
        tuple[SaturationPressureResult, SaturationPressureResult] | None
    ) = None,
    units: UnitPreferences = DEFAULT_UNITS,
) -> dict[str, object]:
    """Build an export solely from submitted inputs and already-held results."""

    components = [
        {
            "name": name,
            "overall_mole_fraction": mole_fraction,
            "composition_mol_percent": mol_percent,
        }
        for name, mole_fraction, mol_percent in zip(
            inputs.component_names,
            inputs.mole_fractions,
            inputs.composition_mol_percent,
            strict=True,
        )
    ]
    return {
        "schema": {
            "name": EXPORT_SCHEMA_NAME,
            "version": EXPORT_SCHEMA_VERSION,
        },
        "metadata": {
            "eos": "Peng-Robinson",
            "unit_system": "SI",
            "engine_units": {"temperature": "K", "pressure": "Pa"},
            "presentation_units": {
                "temperature": units.temperature.value,
                "pressure": units.pressure.value,
            },
            "binary_interaction_assumption": inputs.binary_interaction_assumption,
            **_kij_parameters(inputs.mole_fractions, inputs.kij),
            "verified_component_scope": list(inputs.component_names),
            "export_timestamp": {
                "status": "omitted",
                "reason": "Omitted to keep exports reproducible.",
            },
        },
        "case": {
            **_display_state(inputs.temperature_k, inputs.pressure_pa, units),
            "pressure_mpa": inputs.pressure_mpa,
            "model": "Peng-Robinson",
            "binary_interaction_assumption": inputs.binary_interaction_assumption,
            "components": components,
        },
        "results": {
            "flash": (
                {"calculation_status": "not_calculated"}
                if flash_result is None
                else _flash_export(flash_result)
            ),
            "phase_envelope": (
                {"calculation_status": "not_calculated"}
                if envelope_result is None
                else _envelope_export(envelope_result, units)
            ),
            "critical_point": (
                {"calculation_status": "not_calculated"}
                if critical_result is None
                else _critical_export(critical_result, units)
            ),
            "saturation_at_operating_temperature": (
                {"calculation_status": "not_calculated"}
                if saturation_results is None
                else _saturation_export(saturation_results, units)
            ),
        },
    }


def export_json_bytes(document: Mapping[str, object]) -> bytes:
    """Serialize deterministic, round-trippable JSON without float rounding."""

    return (
        json.dumps(
            document,
            ensure_ascii=False,
            allow_nan=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")


def _flatten(value: object, path: str = "") -> Iterator[tuple[str, str, object]]:
    if isinstance(value, Mapping):
        for key in sorted(value, key=str):
            child = f"{path}.{key}" if path else str(key)
            yield from _flatten(value[key], child)
        return
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        if not value:
            section, _, nested_path = path.partition(".")
            yield section, nested_path, "[]"
            return
        for index, item in enumerate(value):
            yield from _flatten(item, f"{path}[{index}]")
        return
    section, _, nested_path = path.partition(".")
    yield section, nested_path, value


def _csv_value(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return repr(value)
    return str(value)


def export_csv_bytes(document: Mapping[str, object]) -> bytes:
    """Serialize a deterministic path/value CSV with Excel-friendly UTF-8 BOM."""

    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(("section", "path", "value"))
    for section, path, value in _flatten(document):
        writer.writerow((section, path, _csv_value(value)))
    return output.getvalue().encode("utf-8-sig")


SWEEP_EXPORT_SCHEMA_NAME = "pvt-phase-simulator-engineering-sweep"
SWEEP_EXPORT_SCHEMA_VERSION = "1.1.0"

#: Ordered CSV columns for the tabular sweep export. Engineers read a sweep as a
#: table of states, so this export is one row per point rather than the
#: path/value shape used for a single case.
SWEEP_CSV_COLUMNS: Final = (
    "index",
    "status",
    "temperature",
    "temperature_unit",
    "pressure",
    "pressure_unit",
    "temperature_k",
    "pressure_mpa",
    "pressure_pa",
    "phase_state",
    "convergence_status",
    "stability_status",
    "vapor_fraction",
    "liquid_fraction",
    "liquid_z",
    "vapor_z",
    "single_phase_z",
    "iteration_count",
    "failure_reason",
    "error",
)


def _sweep_point_export(point: SweepPoint, units: UnitPreferences) -> dict[str, object]:
    """Export one point without inventing a value the result did not supply."""

    failed = point.status == "failed"
    two_phase = point.phase_state == "two_phase"
    single_phase = point.phase_state == "single_phase"
    split_reason = "No two-phase split was required for this single-phase result."
    failed_reason = "The point failed, so no phase quantity is reported."

    def phase_field(value: float | None, *, not_applicable: bool) -> dict[str, object]:
        if failed:
            return _missing("not_applicable", failed_reason)
        return _optional_result_value(
            value, not_applicable=not_applicable, reason=split_reason
        )

    return {
        "index": point.index,
        "status": point.status,
        **_display_state(point.temperature_k, point.pressure_pa, units),
        "pressure_mpa": point.pressure_mpa,
        "phase_state": _optional_result_value(
            point.phase_state, not_applicable=failed, reason=failed_reason
        ),
        "convergence_status": _optional_result_value(
            point.convergence_status, not_applicable=failed, reason=failed_reason
        ),
        "stability_status": _optional_result_value(
            point.stability_status, not_applicable=failed, reason=failed_reason
        ),
        "vapor_fraction": phase_field(
            point.vapor_fraction, not_applicable=single_phase
        ),
        "liquid_fraction": phase_field(
            point.liquid_fraction, not_applicable=single_phase
        ),
        "liquid_z": phase_field(point.liquid_z, not_applicable=single_phase),
        "vapor_z": phase_field(point.vapor_z, not_applicable=single_phase),
        "single_phase_z": phase_field(point.single_phase_z, not_applicable=two_phase),
        "iteration_count": _optional_result_value(
            point.iteration_count, not_applicable=failed, reason=failed_reason
        ),
        "failure_reason": point.failure_reason,
        "error": point.error,
    }


def build_sweep_export_document(
    result: SweepResult, units: UnitPreferences | None = None
) -> dict[str, object]:
    """Build a sweep export from an already-computed sweep, calculating nothing."""

    request = result.request
    fractions = tuple(value / 100.0 for value in request.composition_mol_percent)
    selected_units = units or UnitPreferences(
        temperature=request.temperature_unit, pressure=request.pressure_unit
    )
    names = ALL_COMPONENT_NAMES[: len(request.composition_mol_percent)]
    components = [
        {"name": name, "composition_mol_percent": mol_percent}
        for name, mol_percent in zip(
            names, request.composition_mol_percent, strict=True
        )
    ]
    return {
        "schema": {
            "name": SWEEP_EXPORT_SCHEMA_NAME,
            "version": SWEEP_EXPORT_SCHEMA_VERSION,
        },
        "metadata": {
            "eos": "Peng-Robinson",
            "unit_system": "SI",
            "engine_units": {"temperature": "K", "pressure": "Pa"},
            "presentation_units": {
                "temperature": selected_units.temperature.value,
                "pressure": selected_units.pressure.value,
            },
            "binary_interaction_assumption": binary_interaction_assumption(
                fractions, request.kij
            ),
            **_kij_parameters(fractions, request.kij),
            "verified_component_scope": list(names),
            "export_timestamp": {
                "status": "omitted",
                "reason": "Omitted to keep exports reproducible.",
            },
        },
        "request": {
            "kind": request.kind,
            "fixed_temperature": request.fixed_temperature,
            "fixed_temperature_unit": request.temperature_unit.value,
            "fixed_pressure": request.fixed_pressure,
            "fixed_pressure_unit": request.pressure_unit.value,
            "start": request.start,
            "end": request.end,
            "sweep_unit": (
                request.pressure_unit.value
                if request.kind == "pressure"
                else request.temperature_unit.value
            ),
            "points": request.points,
            "components": components,
        },
        "summary": {
            "requested_points": request.points,
            "calculated_points": result.calculated_count,
            "failed_points": result.failed_count,
        },
        "points": [
            _sweep_point_export(point, selected_units) for point in result.points
        ],
    }


def export_sweep_csv_bytes(
    result: SweepResult, units: UnitPreferences | None = None
) -> bytes:
    """Serialize one full-precision row per swept point, failures included."""

    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(SWEEP_CSV_COLUMNS)
    selected_units = units or UnitPreferences(
        temperature=result.request.temperature_unit,
        pressure=result.request.pressure_unit,
    )
    for point in result.points:
        exported = _sweep_point_export(point, selected_units)
        row = []
        for column in SWEEP_CSV_COLUMNS:
            value = exported.get(column)
            if isinstance(value, Mapping) and "value" in value:
                value = value["value"]
            row.append(value)
        writer.writerow([_csv_value(value) for value in row])
    return output.getvalue().encode("utf-8-sig")
