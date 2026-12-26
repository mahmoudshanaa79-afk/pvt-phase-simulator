"""Engineering page presentations over immutable public scientific results."""

from __future__ import annotations

import json
import logging
import re
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any, Final, Literal, cast

import pandas as pd  # type: ignore[import-untyped]
import plotly.graph_objects as go  # type: ignore[import-untyped]
import streamlit as st

from pvt_phase_simulator.eos.critical_point import (
    CriticalPointScanResult,
    CriticalPointScanSettings,
    MixtureCriticalPointResult,
    scan_mixture_criticality,
)
from pvt_phase_simulator.eos.flash import TwoPhaseFlashResult
from pvt_phase_simulator.eos.phase_envelope import (
    EnvelopeContinuationSettings,
    PhaseEnvelopeBranchResult,
    PhaseEnvelopeResult,
    calculate_phase_envelope,
)
from pvt_phase_simulator.eos.saturation_pressure import (
    SaturationKind,
    SaturationPressureResult,
    SaturationStatus,
    calculate_saturation_pressure,
)
from pvt_phase_simulator.fluid_models import FluidMixture
from pvt_phase_simulator.plotting import (
    CompositionDisplay,
    plot_critical_solver_conditioning,
    plot_critical_solver_convergence,
    plot_critical_solver_path,
    plot_criticality_map,
    plot_phase_compositions,
    plot_phase_envelope,
    plot_validation_composition_parity,
    plot_validation_pressure_error,
    plot_validation_pressure_parity,
    plot_validation_retrospective_diagnostics,
    plot_validation_status,
)
from pvt_phase_simulator.plotting import (
    PressureUnit as PlotPressureUnit,
)
from pvt_phase_simulator_ui.adapters import (
    CARBON_DIOXIDE_INDEX,
    GAS_PAIRS_ASSUMPTION,
    MAXIMUM_PRESSURE_PA,
    MAXIMUM_TEMPERATURE_K,
    MINIMUM_PRESSURE_PA,
    MINIMUM_TEMPERATURE_K,
    ScientificInputs,
    adapt_critical_result,
    adapt_flash_result,
    binary_interaction_assumption,
    flash_presentation_kind,
    load_module17_records,
    location_relative_to_envelope,
    stability_verdict_note,
    status_text,
    uses_user_kij,
    validation_error_by_system,
    validation_pressure_error_summary,
)
from pvt_phase_simulator_ui.context import session, unit_preferences
from pvt_phase_simulator_ui.critical_start import (
    CriticalPointSearch,
    CriticalStartAttempt,
    find_critical_point,
)
from pvt_phase_simulator_ui.envelope_extension import (
    CLOSURE_NOTE,
    DISPLAY_ONLY_NOTE,
    PARTIAL_NOTE,
    ExtendedEnvelope,
    add_extended_branches,
    describe_branch,
    trace_extended_envelope,
)
from pvt_phase_simulator_ui.exports import (
    build_export_document,
    build_sweep_export_document,
    export_csv_bytes,
    export_json_bytes,
    export_sweep_csv_bytes,
)
from pvt_phase_simulator_ui.learn import render_learn_panel
from pvt_phase_simulator_ui.model_scope import (
    ModelScope,
    load_model_scope,
    validation_dataset_sentence,
    validation_system_name,
)
from pvt_phase_simulator_ui.reports import export_engineering_report_html
from pvt_phase_simulator_ui.solver_codes import (
    CODE_GLOSSARY,
    EXPLAINED_CODES,
    explain_codes,
    explanation_text,
    glossary_rows,
    record_solver_outcomes,
)
from pvt_phase_simulator_ui.state import (
    SWEEP_END_WIDGET_KEY,
    SWEEP_KIND_WIDGET_KEY,
    SWEEP_POINTS_WIDGET_KEY,
    SWEEP_START_WIDGET_KEY,
    begin_result_attempt,
    failure_with_engine_reason,
    get_result,
    get_result_action_failure,
    initialize_sweep_widget_state,
    result_is_stale,
    store_result,
    store_result_action_failure,
    synchronize_sweep_inputs,
    synchronize_sweep_widget_inputs,
)
from pvt_phase_simulator_ui.styles import phase_split_bar
from pvt_phase_simulator_ui.sweeps import (
    DEFAULT_SWEEP_POINTS,
    MAX_SWEEP_POINTS,
    MIN_SWEEP_POINTS,
    SweepKind,
    SweepRequest,
    SweepResult,
    SweepValidationError,
    run_sweep,
    validate_sweep_request,
)
from pvt_phase_simulator_ui.units import (
    DEFAULT_UNITS,
    UnitPreferences,
    pressure_from_pa,
    temperature_from_k,
)
from pvt_phase_simulator_ui.validation_evidence import render_further_evidence
from pvt_phase_simulator_ui.volume_translation_view import render_translated_volumes

ROOT = Path(__file__).resolve().parents[2]
LOGGER = logging.getLogger(__name__)

ENVELOPE_ACTION_FAILURE: Final = (
    "The phase-envelope calculation stopped unexpectedly and did not return a "
    "result. Any earlier envelope result was removed so it cannot be mistaken "
    "for the current calculation. Review the inputs and try again."
)
EXTENSION_ACTION_FAILURE: Final = (
    "The extended envelope branches stopped unexpectedly and were not drawn. The "
    "standard envelope shown here is unaffected."
)
SATURATION_ACTION_FAILURE: Final = (
    "The bubble- and dew-pressure solves at the operating temperature stopped "
    "unexpectedly and returned no result. The envelope shown here is unaffected."
)
CRITICAL_ACTION_FAILURE: Final = (
    "The critical-point calculation stopped unexpectedly and did not return a "
    "result. Any earlier critical-point result was removed so it cannot be "
    "mistaken for the current calculation. Review the seed and try again."
)
CRITICAL_SCAN_ACTION_FAILURE: Final = (
    "The criticality map stopped unexpectedly and did not return a result. Any "
    "earlier map was removed so it cannot be mistaken for the current calculation. "
    "Review the inputs and try again."
)
SWEEP_ACTION_FAILURE: Final = (
    "The engineering sweep stopped unexpectedly and did not return a complete "
    "result. Any earlier sweep was removed so it cannot be mistaken for the "
    "current calculation. Review the bounds and try again."
)

_CRITICAL_TEMPERATURE_TEXT: Final = re.compile(
    r"(?P<label>(?:^|<br>)T=)"
    r"(?P<value>[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?) K"
)
_CRITICAL_PRESSURE_TEXT: Final = re.compile(
    r"(?P<label>(?:^|<br>)P=)"
    r"(?P<value>[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?) Pa"
)


def _display_temperature(value_k: float, units: UnitPreferences) -> float:
    return temperature_from_k(value_k, units.temperature)


def _display_pressure(value_pa: float, units: UnitPreferences) -> float:
    return pressure_from_pa(value_pa, units.pressure)


def _format_plot_hover_value(value: float) -> str:
    return f"{value:.12g}"


def _convert_critical_hover_text(text: str, units: UnitPreferences) -> str:
    def replace_temperature(match: re.Match[str]) -> str:
        value = _display_temperature(float(match.group("value")), units)
        return (
            f"{match.group('label')}{_format_plot_hover_value(value)} "
            f"{units.temperature.value}"
        )

    def replace_pressure(match: re.Match[str]) -> str:
        value = _display_pressure(float(match.group("value")), units)
        return (
            f"{match.group('label')}{_format_plot_hover_value(value)} "
            f"{units.pressure.value}"
        )

    text = _CRITICAL_TEMPERATURE_TEXT.sub(replace_temperature, text)
    return _CRITICAL_PRESSURE_TEXT.sub(replace_pressure, text)


def _convert_axis_values(values: Any, converter: Any) -> tuple[object, ...]:
    if values is None:
        return ()
    return tuple(None if value is None else converter(float(value)) for value in values)


#: The engine labels a branch that ended at its near-critical guard "<Branch>
#: Near-critical termination". The standard dew branch can end that way at the
#: cricondentherm, where there is no critical point, so the label would mislead.
ENGINE_DEW_STOP_MARKER_NAME = "Dew Near-critical termination"
DEW_STOP_MARKER_NAME = "Dew branch stopped (engine near-critical guard)"


def _neutral_dew_stop_label(figure: go.Figure) -> go.Figure:
    """Say what happened at the dew stop marker instead of implying a critical point.

    Only the display label and its hover text change; the marker's position and
    the engine's termination reason are untouched.
    """

    for trace in figure.data:
        if getattr(trace, "name", None) != ENGINE_DEW_STOP_MARKER_NAME:
            continue
        trace.name = DEW_STOP_MARKER_NAME
        template = getattr(trace, "hovertemplate", None)
        if isinstance(template, str):
            trace.hovertemplate = template.replace(
                ENGINE_DEW_STOP_MARKER_NAME, DEW_STOP_MARKER_NAME
            )
    return figure


def _presentation_figure(
    figure: go.Figure,
    units: UnitPreferences,
    *,
    x_quantity: Literal["temperature", "pressure"] | None = None,
    y_quantity: Literal["temperature", "pressure"] | None = None,
) -> go.Figure:
    """Convert a source figure's SI axes once at the presentation boundary."""

    converters = {
        "temperature": lambda value: _display_temperature(value, units),
        "pressure": lambda value: _display_pressure(value, units),
    }
    labels = {
        "temperature": f"Temperature ({units.temperature.value})",
        "pressure": f"Pressure ({units.pressure.value})",
    }
    for trace in figure.data:
        if x_quantity is not None and getattr(trace, "x", None) is not None:
            trace.x = _convert_axis_values(trace.x, converters[x_quantity])
        if y_quantity is not None and getattr(trace, "y", None) is not None:
            trace.y = _convert_axis_values(trace.y, converters[y_quantity])
        text = getattr(trace, "text", None)
        if getattr(trace, "name", None) == "Certified critical point":
            if isinstance(text, str):
                trace.text = _convert_critical_hover_text(text, units)
            elif text is not None:
                trace.text = tuple(
                    _convert_critical_hover_text(value, units)
                    if isinstance(value, str)
                    else value
                    for value in text
                )
        template = getattr(trace, "hovertemplate", None)
        if isinstance(template, str):
            trace.hovertemplate = template.replace(
                " K", f" {units.temperature.value}"
            ).replace(" Pa", f" {units.pressure.value}")
    if x_quantity is not None:
        figure.update_xaxes(title_text=labels[x_quantity])
    if y_quantity is not None:
        figure.update_yaxes(title_text=labels[y_quantity])
    return figure


def _value(item: object) -> str:
    return str(item.value if hasattr(item, "value") else item)


def _optional(value: float | None, digits: int = 6) -> str:
    return "Unavailable" if value is None else f"{value:.{digits}g}"


def _full_precision(value: float | None) -> str:
    return "Unavailable" if value is None else repr(float(value))


def _action_requirement(inputs: ScientificInputs | None) -> None:
    if inputs is None:
        st.caption(
            ":material/lock: Submit RUN FLASH to enable this action. RUN FLASH is "
            "at the bottom of the fluid inputs in the sidebar (open it with » on a "
            "phone)."
        )


def _action_inputs(inputs: ScientificInputs | None) -> ScientificInputs | None:
    if inputs is None or get_result(session(), "flash") is None:
        return None
    if result_is_stale(session(), "flash", inputs):
        return None
    return inputs


#: Engine results are cached with ``st.cache_resource``: a cache hit returns
#: the stored object itself, where ``st.cache_data`` unpickled a fresh copy of
#: hundreds of thousands of dataclasses on every hit (about 4.6 s for a repeated
#: envelope). This is safe only because every cached result is deeply immutable
#: (frozen dataclasses, tuples, frozen pydantic components), which
#: tests/test_app_performance.py checks, and the app never mutates a result.
#: Keys are the complete ``ScientificInputs`` (composition, T, P and kij);
#: units only change the display. An envelope is about 16 MB and a saturation
#: pair about 7 MB in memory, so those caches hold 4 entries; the rest are tiny.
LARGE_RESULT_CACHE_ENTRIES: Final = 4
SMALL_RESULT_CACHE_ENTRIES: Final = 8
SWEEP_CACHE_ENTRIES: Final = 8


class _SweepStore:
    """A thread-safe, bounded store of sweep results, oldest evicted first."""

    def __init__(self, maximum_entries: int) -> None:
        self._maximum_entries = maximum_entries
        self._lock = threading.Lock()
        self._results: OrderedDict[SweepRequest, SweepResult] = OrderedDict()

    def __len__(self) -> int:
        with self._lock:
            return len(self._results)

    def get(self, request: SweepRequest) -> SweepResult | None:
        with self._lock:
            result = self._results.get(request)
            if result is not None:
                self._results.move_to_end(request)
            return result

    def put(self, request: SweepRequest, result: SweepResult) -> None:
        with self._lock:
            self._results[request] = result
            self._results.move_to_end(request)
            while len(self._results) > self._maximum_entries:
                self._results.popitem(last=False)


@st.cache_resource(show_spinner=False, max_entries=1)
def _sweep_store() -> _SweepStore:
    return _SweepStore(SWEEP_CACHE_ENTRIES)


def _calculate_sweep(
    request: SweepRequest, progress: Callable[[int, int], None] | None = None
) -> SweepResult:
    """A sweep for one complete request; ``progress`` is not part of the key.

    This is deliberately not an ``st.cache_resource`` function. ``progress``
    updates a Streamlit element created outside the call, and Streamlit cannot
    replay such an element on a cache hit, so every repeat of a sweep failed.
    """

    store = _sweep_store()
    cached = store.get(request)
    if cached is not None:
        return cached
    result = run_sweep(request, progress=progress)
    store.put(request, result)
    return result


#: Above the glossary table on the Diagnostics page.
DIAGNOSTIC_GLOSSARY_CAPTION: Final = (
    "Every diagnostic code the engine can report, in plain language. The code "
    "and the engine's own message are always shown verbatim; this table only "
    "explains them."
)
#: Shown on Overview before the first result: what to do first.
START_HERE: Final = (
    "**Start here.** 1. In the sidebar, choose an **Example case** or enter a "
    "composition (mol %), temperature and pressure. 2. Press **RUN FLASH** at the "
    "bottom of the sidebar inputs (on a phone, open the sidebar with »). 3. Then "
    "open **Phase Envelope**, **Critical Point** or **Engineering Sweeps** for "
    "more calculations. Turn on Learn mode for explanations, exercises and "
    "the teaching labs."
)
#: The envelope's first run is engine time: 35-48 s for the shipped examples
#: after P9 (78-107 s before; median of 3 on a 2.1 GHz machine,
#: docs/investigations/app_performance_after_p9.csv), longer on a shared server.
#: tests/test_app_usability.py checks the note against that file.
EMPTY_ENVELOPE_NOTE: Final = (
    "No chart: the solver accepted no point on either branch near this "
    "temperature. Its reason for each branch is given below. A temperature "
    "between the components' boiling points usually gives an envelope."
)
ENVELOPE_TIME_NOTE: Final = (
    "The curve appears first, while the rest is still running. "
    "The first run of a case takes about one to three minutes, depending on how "
    "busy the server is. With CO2, N2 or H2S it takes several minutes, and about "
    "20 minutes with all eight components. Running the same case again is "
    "answered from the cache at once."
)


#: Shown above the first view of the curve while the slower part still runs.
ENVELOPE_PREVIEW_NOTE: Final = (
    "**First view.** This is the extended curve from this run. The standard trace, "
    "which exports and the report use, is still running; the full results replace "
    "this view when it finishes."
)


CRITICAL_START_NOTE: Final = (
    "The solver needs a start close to the answer, so the app follows the dew curve, "
    "then the bubble curve, towards the critical region and starts from where the "
    "engine stops the curve. The submitted temperature and pressure are tried last. "
    "Every start is listed with its outcome."
)
CRITICAL_TIME_NOTE: Final = (
    "This usually takes seconds, and longer for mixtures of very similar components "
    "such as the two butanes, where every start may fail."
)


def phase_split_text(liquid: float | None, vapor: float | None) -> str:
    """The phase split in words, so it never depends on colour alone."""

    return f"Liquid {_optional(liquid)} · Vapor {_optional(vapor)} (mole fractions)"


#: Plotly titles never wrap. Beyond this length a "Name — detail" title is split
#: onto two lines so it stays inside the figure at phone width.
TITLE_WRAP_LENGTH: Final = 32
TITLE_DETAIL_LINE_LENGTH: Final = 64


def _wrapped_figure_text(text: str, width: int) -> str:
    """Break figure text into lines: Plotly cuts off a line that is too long.

    Lines end only after a space or a slash, and no character is dropped.
    """

    lines = [""]
    for part in re.findall(r"[^ /]*[ /]?", text):
        if lines[-1] and len(lines[-1]) + len(part.rstrip()) > width:
            lines.append("")
        lines[-1] += part
    return "<br>".join(lines)


def _responsive_title(figure: Any) -> Any:
    """Return a copy whose long ``Name — detail`` title is split over two lines."""

    text = figure.layout.title.text
    if not text or "<br>" in text or len(text) <= TITLE_WRAP_LENGTH:
        return figure
    head, separator, tail = text.partition(" — ")
    if not separator:
        return figure
    tail = _wrapped_figure_text(tail, TITLE_DETAIL_LINE_LENGTH)
    extra_lines = tail.count("<br>")
    wrapped = go.Figure(figure)
    bottom = wrapped.layout.margin.b or 0
    wrapped.update_layout(
        title={"text": f"{head}<br><span style='font-size:0.78em'>{tail}</span>"},
        # A legend left above the axes would collide with the second title line
        # once it wraps on a narrow screen.
        legend={
            "orientation": "h",
            "yanchor": "top",
            "y": -0.2,
            "xanchor": "left",
            "x": 0.0,
        },
        margin={"t": 96 + 18 * extra_lines, "b": max(bottom, 150)},
    )
    return wrapped


def _wide_chart(figure: Any, *, key: str | None = None) -> None:
    st.plotly_chart(_responsive_title(figure), width="stretch", height=500, key=key)


def _square_chart(figure: Any, *, key: str) -> None:
    with st.container(horizontal_alignment="center"):
        st.plotly_chart(_responsive_title(figure), width=680, height=640, key=key)


OPERATING_POINT_NAME: Final = "Operating point (submitted case)"


def add_operating_point(
    figure: go.Figure, temperature_k: float, pressure_pa: float
) -> go.Figure:
    """Mark the submitted case on an SI envelope figure (before unit conversion).

    A labelled cross, so the point never depends on colour alone. Its hover
    text uses K and Pa, which the presentation step converts with the axes.
    """

    figure.add_trace(
        go.Scatter(
            x=[temperature_k],
            y=[pressure_pa],
            mode="markers",
            name=OPERATING_POINT_NAME,
            marker={
                "symbol": "x-thin-open",
                "size": 14,
                "line": {"width": 3},
                "color": "#142B43",
            },
            hovertemplate=(
                "Operating point<br>T = %{x:.6g} K<br>P = %{y:.6g} Pa<extra></extra>"
            ),
        )
    )
    return figure


def _missing_envelope_branch_notes(result: PhaseEnvelopeResult) -> tuple[str, ...]:
    """Say which branch has no curve, with the solver's own reason.

    Shown above the chart: a box inside it hid the operating point and was cut
    off on a narrow screen.
    """

    return tuple(
        f"{status_text(branch.branch_kind)} branch not plotted — "
        f"{status_text(branch.termination_reason)}: {branch.termination_message}"
        for branch in (result.bubble_branch, result.dew_branch)
        if not branch.points
    )


def _stale(name: str, inputs: ScientificInputs | None) -> bool:
    stale = result_is_stale(session(), name, inputs)
    if stale:
        st.warning(
            "Stale result — submitted scientific inputs changed. "
            "Run this calculation again before use.",
            icon=":material/history:",
        )
    return stale


def _show_action_failure(name: str) -> bool:
    message = get_result_action_failure(session(), name)
    if message is None:
        return False
    st.error(message, icon=":material/error:")
    return True


def _status_rows(rows: list[tuple[str, object, str]]) -> None:
    st.dataframe(
        pd.DataFrame(rows, columns=("Field", "Value", "Units / meaning")),
        hide_index=True,
        width="stretch",
        column_config={
            "Field": st.column_config.TextColumn(width="medium"),
            "Value": st.column_config.TextColumn(width="medium"),
            "Units / meaning": st.column_config.TextColumn(width="large"),
        },
    )


def _names(mixture: FluidMixture) -> tuple[str, ...]:
    """Component names of a result, in the order of its compositions."""

    return tuple(item.component.name for item in mixture.components)


def _composition_table(result: TwoPhaseFlashResult) -> None:
    names = _names(result.feed_mixture)
    rows: dict[str, tuple[float, ...]] = {
        "Feed": tuple(
            100.0 * item.mole_fraction for item in result.feed_mixture.components
        )
    }
    if result.liquid_phase is not None:
        rows["Liquid"] = tuple(
            100.0 * value for value in result.liquid_phase.composition
        )
    if result.vapor_phase is not None:
        rows["Vapor"] = tuple(100.0 * value for value in result.vapor_phase.composition)
    st.dataframe(
        pd.DataFrame(rows, index=names).T,
        width="stretch",
        column_config={
            name: st.column_config.NumberColumn(name, format="%.6g mol %%")
            for name in names
        },
    )


def _flash_details(result: TwoPhaseFlashResult) -> None:
    view = adapt_flash_result(result)
    _status_rows(
        [
            ("Solver status", status_text(view.convergence_status), "Public status"),
            (
                "Converged",
                str(_value(view.convergence_status) == "converged"),
                "Boolean evidence",
            ),
            (
                "Termination / failure",
                view.failure_reason or "None reported",
                "Verbatim public reason",
            ),
            (
                "Iterations",
                str(view.iteration_count),
                "Successive-substitution iterations",
            ),
            (
                "Single-phase root",
                _full_precision(view.single_phase_z),
                "Z, dimensionless",
            ),
        ]
    )
    component_rows: list[dict[str, object]] = []
    for index, name in enumerate(_names(result.feed_mixture)):
        component_rows.append(
            {
                "Component": name,
                "K value": _full_precision(
                    None if view.final_k_values is None else view.final_k_values[index]
                ),
                "Equilibrium residual": _full_precision(
                    view.equilibrium_residuals[index]
                    if index < len(view.equilibrium_residuals)
                    else None
                ),
                "Material-balance residual": _full_precision(
                    view.material_balance_residuals[index]
                    if index < len(view.material_balance_residuals)
                    else None
                ),
                "Liquid fugacity coefficient": _full_precision(
                    None
                    if result.liquid_phase is None
                    else result.liquid_phase.component_fugacity_coefficients[index]
                ),
                "Vapor fugacity coefficient": _full_precision(
                    None
                    if result.vapor_phase is None
                    else result.vapor_phase.component_fugacity_coefficients[index]
                ),
            }
        )
    st.dataframe(
        pd.DataFrame(component_rows),
        hide_index=True,
        width="stretch",
    )
    phase_rows = []
    for name, phase in (("Liquid", result.liquid_phase), ("Vapor", result.vapor_phase)):
        if phase is not None:
            phase_rows.append(
                {
                    "Phase": name,
                    "Selected Z": phase.selected_compressibility_factor,
                    "Mechanical class": _value(phase.mechanical_classification),
                    "Root policy": _value(phase.root_selection.trial_kind),
                    "Candidate roots": ", ".join(
                        repr(float(root.compressibility_factor))
                        for root in phase.root_selection.candidates
                    ),
                }
            )
    if phase_rows:
        st.dataframe(pd.DataFrame(phase_rows), hide_index=True, width="stretch")


@st.cache_data(show_spinner=False, max_entries=1)
def _model_scope() -> ModelScope:
    return load_model_scope(ROOT)


def _doi_link(doi: str | None) -> str:
    if doi is None:
        return "DOI unavailable"
    return f"[DOI {doi}](https://doi.org/{doi})"


def short_citation(citation: str) -> str:
    """'First-author et al. (year)' from a recorded citation, or the citation."""

    first_author = citation.split(",", 1)[0].split()
    year = re.search(r"\b(19|20)\d{2}\b", citation)
    if not first_author or year is None:
        return citation
    return f"{first_author[-1]} et al. ({year.group(0)})"


def _render_model_scope_panel() -> None:
    scope = _model_scope()
    units = unit_preferences()
    components = ", ".join(scope.verified_component_names)
    systems = ", ".join(scope.validation_system_names)
    temperature_min, temperature_max = (
        _display_temperature(value, units)
        for value in scope.validation_temperature_range_k
    )
    pressure_min, pressure_max = (
        _display_pressure(value, units) for value in scope.validation_pressure_range_pa
    )

    with st.container(border=True):
        st.subheader("Model and limitations", anchor="model-and-limitations")
        submitted = session().get("submitted_inputs")
        if isinstance(submitted, ScientificInputs) and submitted.uses_kij:
            interactions = (
                f"This case uses **{submitted.binary_interaction_assumption}**, "
                "a user choice; pairs left at 0 keep kij = 0. The validation "
                "record and Learn mode use kij = 0."
            )
        else:
            interactions = (
                "No fitted interaction parameters are used for hydrocarbon pairs."
            )
        st.markdown(
            f"**Model.** {scope.eos_name} for {len(scope.verified_component_names)} "
            f"property-verified components: **{components}**. The default "
            "interaction policy is "
            f"`{scope.interaction_policy.value}`: every omitted off-diagonal "
            f"binary interaction is **kij = 0**, except that pairs with CO2, N2 "
            "or H2S use a **kij fitted to measurements** where it was better on "
            "data left out of the fit, and the predicted **PPR78 kij(T)** "
            f"otherwise. {interactions}"
        )
        st.markdown(
            "**Supported calculations.** Phase stability and isothermal flash; "
            "bubble/dew phase-envelope tracing; mixture critical-point solving and "
            "criticality scans; bounded pressure/temperature flash sweeps; and "
            "repository-backed validation figures, diagnostics, and exports. "
            "**Reservoir Oil** describes a black oil with C7+ and calculates its "
            "laboratory tests; **Second Model** compares with GERG-2008."
        )
        st.markdown(
            f"**Validation scope.** The protected Module 17 artifact contains "
            f"**{scope.validation_state_count} experimental VLE states** for "
            f"**{systems}**, spanning {temperature_min:g}–{temperature_max:g} "
            f"{units.temperature.value} and {pressure_min:g}–{pressure_max:g} "
            f"{units.pressure.value} in the recorded states, from one source: "
            f"{short_citation(scope.validation_source.citation)}, via "
            f"{scope.validation_source.name}. This "
            "does not establish accuracy for other components, mixtures, or "
            "conditions."
        )
        st.markdown(
            "**Known limitations.** Envelope continuation is bounded and may return "
            "unavailable branches or structured terminations. Unavailable values "
            "remain unavailable and are never fabricated or interpolated. Only "
            "`CriticalPointStatus.CONVERGED` is a certified critical point. The "
            "application provides no gas condensates with C7+, reservoir depletion "
            "(CVD), viscosity, general EOS tuning, kij fitting, new-component "
            "support, or arbitrary reservoir-fluid validation. Inputs are limited "
            f"to the supported range of {MINIMUM_TEMPERATURE_K:g}–"
            f"{MAXIMUM_TEMPERATURE_K:g} K and {MINIMUM_PRESSURE_PA:g} Pa–"
            f"{MAXIMUM_PRESSURE_PA / 1e9:g} GPa."
        )
        st.warning(
            "This is not a commercial PVT package and is not a substitute for "
            "engineering review.",
            icon=":material/warning:",
        )
        with st.expander("Recorded provenance", icon=":material/source:"):
            for source in scope.property_sources:
                st.markdown(
                    f"**Component-property source — {source.name}.** "
                    f"{source.citation} {_doi_link(source.doi)}"
                )
            st.markdown(
                f"**Experimental-validation source — "
                f"{scope.validation_source.name}.** "
                f"{scope.validation_source.citation} "
                f"{_doi_link(scope.validation_source.doi)}"
            )
            st.caption(
                "Validation evidence is read from "
                f"`{scope.validation_artifact.as_posix()}`; citations and component "
                "verification status are read from repository-owned provenance "
                "records."
            )


def render_overview(inputs: ScientificInputs | None) -> None:
    st.header("Overview")
    render_learn_panel("overview")
    units = unit_preferences()
    raw = get_result(session(), "flash")
    if raw is None:
        if not _show_action_failure("flash"):
            st.info(START_HERE, icon=":material/flag:")
        _render_model_scope_panel()
        return
    result = cast(TwoPhaseFlashResult, raw)
    view = adapt_flash_result(result)
    flash_stale = _stale("flash", inputs)
    with st.container(border=True):
        st.subheader(status_text(view.phase_state))
        presentation = flash_presentation_kind(result)
        if presentation == "success":
            st.success(
                f"Solver status: {status_text(view.convergence_status)}",
                icon=":material/check_circle:",
            )
        elif presentation == "information":
            st.info(
                "Phase stability is conclusive. No two-phase split was required. "
                f"Selected single-phase Z = {_full_precision(view.single_phase_z)}.",
                icon=":material/info:",
            )
            verdict_note = stability_verdict_note(result)
            if verdict_note is not None:
                st.caption(verdict_note)
        else:
            st.error(
                f"Solver status: {status_text(view.convergence_status)} · "
                f"{view.failure_reason or 'No failure reason supplied'}",
                icon=":material/error:",
            )
    state_columns = st.columns(4, vertical_alignment="top")
    state_columns[0].metric(
        "Temperature",
        f"{_display_temperature(view.temperature_k, units):.6g} "
        f"{units.temperature.value}",
    )
    state_columns[1].metric(
        "Pressure",
        f"{_display_pressure(view.pressure_pa, units):.6g} {units.pressure.value}",
    )
    state_columns[2].metric("Model", "Peng-Robinson")
    state_columns[3].metric(
        "Interactions",
        _interaction_label(_result_assumption("flash")),
    )
    _kij_result_note("flash")
    phase_columns = st.columns(4, vertical_alignment="top")
    phase_columns[0].metric("Vapor fraction", _optional(view.vapor_fraction))
    phase_columns[1].metric("Liquid fraction", _optional(view.liquid_fraction))
    phase_columns[2].metric("Vapor Z", _optional(view.vapor_z))
    phase_columns[3].metric("Liquid Z", _optional(view.liquid_z))
    if view.vapor_fraction is not None and view.liquid_fraction is not None:
        st.caption(
            "Engineering phase split · "
            + phase_split_text(view.liquid_fraction, view.vapor_fraction)
        )
        phase_split_bar(view.vapor_fraction, view.liquid_fraction)
    if view.single_phase_z is not None:
        st.info(
            f"Single-phase selected root: Z = {view.single_phase_z:.6g}. "
            "It is not relabelled as a liquid or vapor root."
        )
    st.subheader("Source-provided phase compositions")
    _composition_table(result)
    render_translated_volumes(result)
    envelope = cast(PhaseEnvelopeResult | None, get_result(session(), "envelope"))
    if result_is_stale(session(), "envelope", inputs):
        envelope = None
    st.subheader("Operating point")
    st.write(
        location_relative_to_envelope(envelope, view.temperature_k, view.pressure_pa)
    )
    if envelope is None:
        st.caption("Calculate a phase envelope to establish this relationship.")
    if inputs is not None and not flash_stale:
        envelope_export = cast(
            PhaseEnvelopeResult | None, get_result(session(), "envelope")
        )
        if result_is_stale(session(), "envelope", inputs):
            envelope_export = None
        critical_export = cast(
            MixtureCriticalPointResult | None, get_result(session(), "critical")
        )
        if result_is_stale(session(), "critical", inputs):
            critical_export = None
        saturation_export = cast(
            tuple[SaturationPressureResult, SaturationPressureResult] | None,
            get_result(session(), "saturation"),
        )
        if result_is_stale(session(), "saturation", inputs):
            saturation_export = None
        sweep_export = cast(SweepResult | None, get_result(session(), "sweep"))
        if result_is_stale(session(), "sweep", inputs):
            sweep_export = None
        document = build_export_document(
            inputs,
            flash_result=None if flash_stale else result,
            envelope_result=envelope_export,
            critical_result=critical_export,
            saturation_results=saturation_export,
            units=units,
        )
        sweep_document = (
            None
            if sweep_export is None
            else build_sweep_export_document(sweep_export, units)
        )
        st.subheader("Export current case")
        with st.container(horizontal=True):
            st.download_button(
                "Download report",
                data=export_engineering_report_html(
                    document,
                    scope=_model_scope(),
                    sweep_document=sweep_document,
                ),
                file_name="openphase-engineering-report.html",
                mime="text/html;charset=utf-8",
                key="download_engineering_report",
                on_click="ignore",
                width="content",
                icon=":material/description:",
            )
            st.download_button(
                "Download CSV",
                data=export_csv_bytes(document),
                file_name="openphase-current-case.csv",
                mime="text/csv;charset=utf-8",
                key="download_current_case_csv",
                on_click="ignore",
                width="content",
                icon=":material/download:",
            )
            st.download_button(
                "Download JSON",
                data=export_json_bytes(document),
                file_name="openphase-current-case.json",
                mime="application/json",
                key="download_current_case_json",
                on_click="ignore",
                width="content",
                icon=":material/download:",
            )
    elif flash_stale:
        st.caption(
            ":material/lock: Downloads are unavailable until RUN FLASH recalculates "
            "the changed inputs."
        )
    details = st.expander("Technical details", icon=":material/table_view:")
    with details:
        _flash_details(result)
        if st.toggle("Show advanced public-object inspection", key="overview_raw"):
            st.json(asdict(result))
    # The result comes first; the model panel follows it.
    _render_model_scope_panel()


@st.cache_resource(show_spinner=False, max_entries=LARGE_RESULT_CACHE_ENTRIES)
def _calculate_envelope(inputs: ScientificInputs) -> PhaseEnvelopeResult:
    # Never start below the lowest temperature the engine accepts for this
    # mixture (216.6 K with CO2); the branches may still stop there.
    start_temperature_k = max(
        inputs.temperature_k - 30.0, inputs.minimum_model_temperature_k
    )
    settings = EnvelopeContinuationSettings(
        target_temperature_k=inputs.temperature_k + 30.0,
        initial_temperature_step_k=5.0,
        maximum_points=15,
    )
    return calculate_phase_envelope(
        inputs.mixture(),
        settings,
        settings,
        start_temperature_k,
        start_temperature_k,
        binary_interactions=inputs.binary_interactions(),
    )


@st.cache_resource(show_spinner=False, max_entries=LARGE_RESULT_CACHE_ENTRIES)
def _calculate_operating_saturation(
    inputs: ScientificInputs,
) -> tuple[SaturationPressureResult, SaturationPressureResult]:
    """Bubble and dew pressure at the operating temperature, production defaults."""

    mixture = inputs.mixture()
    interactions = inputs.binary_interactions()
    return (
        calculate_saturation_pressure(
            mixture,
            inputs.temperature_k,
            SaturationKind.BUBBLE_POINT,
            binary_interactions=interactions,
        ),
        calculate_saturation_pressure(
            mixture,
            inputs.temperature_k,
            SaturationKind.DEW_POINT,
            binary_interactions=interactions,
        ),
    )


def _result_assumption(name: str) -> str:
    """The kij a stored result was calculated with, from its input signature."""

    signature = cast(dict[str, Any], session().get("result_signatures", {})).get(name)
    if not signature or len(signature) < 4:
        return "kij = 0"
    return binary_interaction_assumption(signature[0], signature[3])


def _interaction_label(assumption: str) -> str:
    """Short label of a result's kij: none, the user's, or the gas pairs'."""

    if assumption.startswith("user-supplied"):
        return "user-supplied kij"
    if GAS_PAIRS_ASSUMPTION in assumption:
        return "Fitted or PPR78 for gas pairs"
    return "kij = 0"


def _result_metadata(name: str) -> str:
    assumption = _result_assumption(name)
    if assumption == "kij = 0":
        return "Peng-Robinson EOS; kij=0"
    return f"Peng-Robinson EOS; {assumption}"


def _kij_result_note(name: str) -> None:
    """Say so beside any result calculated with a user-supplied kij."""

    signature = cast(dict[str, Any], session().get("result_signatures", {})).get(name)
    if not signature or len(signature) < 4:
        return
    if uses_user_kij(signature[0], signature[3]):
        st.warning(
            f"Calculated with {_result_assumption(name)}. A user-supplied kij is "
            "a fitted, non-predictive choice; kij = 0 is the validated default.",
            icon=":material/tune:",
        )
    elif len(signature[0]) > CARBON_DIOXIDE_INDEX:
        st.info(
            f"Calculated with {_result_assumption(name)}.",
            icon=":material/science:",
        )


def _codes(diagnostics: Any) -> tuple[str, ...]:
    return tuple(item.code for item in diagnostics)


def _render_code_explanations(codes: tuple[str, ...]) -> None:
    """Plain-language lines for the explained codes, with each code shown verbatim."""

    for item in explain_codes(codes):
        st.markdown(
            f"`{item.label}` — {item.text}",
            help="The engine's own diagnostic code, with a plain-language reading.",
        )


def _saturation_value(result: SaturationPressureResult, units: UnitPreferences) -> str:
    if result.status is SaturationStatus.CONVERGED and result.pressure_pa is not None:
        return (
            f"{_display_pressure(result.pressure_pa, units):.6g} {units.pressure.value}"
        )
    return f"No pressure reported ({status_text(result.status)})"


def _incipient_text(result: SaturationPressureResult) -> str:
    """The incipient phase of a converged root, in mol %, for P–x–y reading."""

    if result.status is not SaturationStatus.CONVERGED:
        return ""
    phase = (
        "vapour"
        if result.saturation_kind is SaturationKind.BUBBLE_POINT
        else ("liquid")
    )
    composition = " / ".join(
        f"{name} {100.0 * value:.4g}"
        for name, value in zip(
            _names(result.feed_mixture),
            result.incipient_composition,
            strict=True,
        )
    )
    return f"Incipient {phase}: {composition} mol % · "


def _render_operating_saturation(
    results: tuple[SaturationPressureResult, SaturationPressureResult],
    units: UnitPreferences,
    assumption: str = "kij = 0",
) -> None:
    st.subheader("Bubble and dew pressure at the operating temperature")
    st.caption(
        "One saturation solve per direction with the production defaults "
        f"(scanning solver, Newton refinement off, {assumption}). The engine's "
        "status, "
        "reason and diagnostic codes are shown as reported."
    )
    _status_rows(
        [
            (
                f"{label} pressure",
                _saturation_value(result, units),
                f"{status_text(result.status)} · "
                f"{result.failure_reason or 'No failure reason reported'} · "
                f"{_incipient_text(result)}"
                f"Codes: {', '.join(_codes(result.diagnostics)) or 'none'}",
            )
            for label, result in zip(("Bubble", "Dew"), results, strict=True)
        ]
    )
    for label, result in zip(("Bubble", "Dew"), results, strict=True):
        codes = _codes(result.diagnostics)
        if EXPLAINED_CODES & set(codes):
            st.markdown(f"**{label} pressure:**")
            _render_code_explanations(codes)


@st.cache_resource(show_spinner=False, max_entries=SMALL_RESULT_CACHE_ENTRIES)
def _calculate_extended_envelope(inputs: ScientificInputs) -> ExtendedEnvelope:
    return trace_extended_envelope(
        inputs.mixture(),
        inputs.temperature_k,
        binary_interactions=inputs.binary_interactions(),
        minimum_temperature_k=inputs.minimum_model_temperature_k,
    )


def _envelope_preview_figure(
    extension: ExtendedEnvelope, inputs: ScientificInputs, units: UnitPreferences
) -> go.Figure | None:
    """The extended curve alone, or ``None`` when neither branch has a point."""

    if not (extension.bubble.points or extension.dew.points):
        return None
    figure = add_operating_point(
        add_extended_branches(go.Figure(), extension),
        inputs.temperature_k,
        inputs.pressure_pa,
    )
    figure.update_layout(title="Phase Envelope — first view", hovermode="closest")
    return _presentation_figure(
        figure, units, x_quantity="temperature", y_quantity="pressure"
    )


def render_phase_envelope(inputs: ScientificInputs | None) -> None:
    st.header("Phase envelope")
    render_learn_panel("phase_envelope")
    units = unit_preferences()
    st.caption(
        "Independent bounded bubble and dew continuation · "
        "turning points are not critical points"
    )
    action_inputs = _action_inputs(inputs)
    if st.button(
        "RUN PHASE ENVELOPE",
        type="primary",
        width="stretch",
        disabled=action_inputs is None,
        icon=":material/play_arrow:",
    ):
        assert action_inputs is not None
        begin_result_attempt(session(), "envelope")
        begin_result_attempt(session(), "envelope_extension")
        begin_result_attempt(session(), "saturation")
        preview = st.empty()  # above the status box, so the curve is on screen
        status = st.status("Tracing bubble and dew branches…", expanded=True)
        with status:
            status.write(ENVELOPE_TIME_NOTE)
            status.caption("An unchanged submitted case reuses the bounded UI cache.")
            # The extension takes seconds and the standard trace much longer, so
            # the extension runs first and its curve is shown while the rest runs.
            status.write("Following both branches through their turning points…")
            extension_result: ExtendedEnvelope | None = None
            extension_failure: str | None = None
            try:
                extension_result = _calculate_extended_envelope(action_inputs)
            except Exception as error:  # noqa: BLE001 - the envelope stays valid
                LOGGER.exception("Unexpected failure extending the phase envelope")
                extension_failure = failure_with_engine_reason(
                    EXTENSION_ACTION_FAILURE, error
                )
            if extension_result is not None:
                first_view = _envelope_preview_figure(
                    extension_result, action_inputs, units
                )
                if first_view is not None:
                    with preview.container():
                        st.caption(ENVELOPE_PREVIEW_NOTE)
                        _wide_chart(first_view, key="phase_envelope_preview_chart")
            status.write(
                "Running the standard trace: cold-starting below the operating "
                "point, then continuing both branches through its temperature."
            )
            try:
                result = _calculate_envelope(action_inputs)
                store_result(session(), "envelope", result, action_inputs)
                if extension_failure is None:
                    store_result(
                        session(),
                        "envelope_extension",
                        extension_result,
                        action_inputs,
                    )
                else:
                    store_result_action_failure(
                        session(), "envelope_extension", extension_failure
                    )
                status.write("Solving bubble and dew pressure at the operating point…")
                try:
                    store_result(
                        session(),
                        "saturation",
                        _calculate_operating_saturation(action_inputs),
                        action_inputs,
                    )
                except Exception as error:  # noqa: BLE001 - the envelope stays valid
                    LOGGER.exception("Unexpected failure in the saturation solves")
                    store_result_action_failure(
                        session(),
                        "saturation",
                        failure_with_engine_reason(SATURATION_ACTION_FAILURE, error),
                    )
                status.update(label="Envelope trace complete", state="complete")
            except Exception as error:  # noqa: BLE001 - a safe application boundary
                LOGGER.exception("Unexpected failure in the phase-envelope action")
                store_result_action_failure(
                    session(),
                    "envelope",
                    failure_with_engine_reason(ENVELOPE_ACTION_FAILURE, error),
                )
                status.update(label="Envelope trace failed", state="error")
        preview.empty()
    _action_requirement(action_inputs)
    raw = get_result(session(), "envelope")
    if raw is None:
        if not _show_action_failure("envelope"):
            st.info(
                "No calculated envelope is available. Press RUN PHASE ENVELOPE "
                "above. " + ENVELOPE_TIME_NOTE,
                icon=":material/info:",
            )
        return
    result = cast(PhaseEnvelopeResult, raw)
    _stale("envelope", inputs)
    _kij_result_note("envelope")
    critical = cast(
        MixtureCriticalPointResult | None, get_result(session(), "critical")
    )
    if result_is_stale(session(), "critical", inputs):
        critical = None
    extension = cast(
        ExtendedEnvelope | None, get_result(session(), "envelope_extension")
    )
    if result_is_stale(session(), "envelope_extension", inputs):
        extension = None
    if result.bubble_branch.points or result.dew_branch.points:
        envelope_figure = _neutral_dew_stop_label(
            plot_phase_envelope(
                result,
                pressure_unit=PlotPressureUnit.PA,
                critical_point=critical,
                metadata={"model": _result_metadata("envelope")},
            )
        )
        if extension is not None:
            envelope_figure = add_extended_branches(envelope_figure, extension)
        if inputs is not None and not result_is_stale(session(), "envelope", inputs):
            envelope_figure = add_operating_point(
                envelope_figure, inputs.temperature_k, inputs.pressure_pa
            )
        for note in _missing_envelope_branch_notes(result):
            st.warning(note, icon=":material/warning:")
        _wide_chart(
            _presentation_figure(
                envelope_figure,
                units,
                x_quantity="temperature",
                y_quantity="pressure",
            ),
            key="phase_envelope_chart",
        )
    else:
        # Not an application error: the solver ran and accepted no point.
        st.warning(EMPTY_ENVELOPE_NOTE, icon=":material/warning:")
    _status_rows(
        [
            (
                "Bubble branch",
                status_text(result.bubble_branch.termination_reason),
                f"{len(result.bubble_branch.points)} accepted; "
                f"{len(result.bubble_branch.rejected_attempts)} rejected; "
                f"{result.bubble_branch.termination_message}",
            ),
            (
                "Dew branch",
                status_text(result.dew_branch.termination_reason),
                f"{len(result.dew_branch.points)} accepted; "
                f"{len(result.dew_branch.rejected_attempts)} rejected; "
                f"{result.dew_branch.termination_message}",
            ),
        ]
    )
    for traced in (result.bubble_branch, result.dew_branch):
        codes = _codes(traced.diagnostics)
        if EXPLAINED_CODES & set(codes):
            st.markdown(
                f"**{traced.branch_kind.value.capitalize()} branch** solver codes:"
            )
            _render_code_explanations(codes)
    saturation = cast(
        tuple[SaturationPressureResult, SaturationPressureResult] | None,
        get_result(session(), "saturation"),
    )
    if saturation is not None and not result_is_stale(session(), "saturation", inputs):
        _render_operating_saturation(
            saturation, units, _result_assumption("saturation")
        )
    else:
        _show_action_failure("saturation")
    if extension is None:
        _show_action_failure("envelope_extension")
    else:
        bubble_status, bubble_detail = describe_branch(extension.bubble)
        dew_status, dew_detail = describe_branch(extension.dew)
        _status_rows(
            [
                ("Extended bubble branch", bubble_status, bubble_detail),
                ("Extended dew branch", dew_status, dew_detail),
            ]
        )
        st.caption(
            (CLOSURE_NOTE if extension.both_reached_critical_region else PARTIAL_NOTE)
            + " "
            + DISPLAY_ONLY_NOTE
        )
    # A stale envelope belongs to another case, so it says nothing about this one.
    if inputs is not None and not result_is_stale(session(), "envelope", inputs):
        st.info(
            "Operating point: "
            + location_relative_to_envelope(
                result, inputs.temperature_k, inputs.pressure_pa
            )
        )
    st.caption(
        "Pressure or temperature turning indicators are continuation geometry, "
        "not certified critical points."
    )
    names = _names(result.feed_mixture)
    component = st.selectbox("Composition component", names)
    branch = cast(
        Literal["bubble", "dew"],
        st.segmented_control(
            "Composition branch",
            ("bubble", "dew"),
            default="bubble",
            required=True,
        ),
    )
    if st.button("SHOW PHASE COMPOSITIONS", icon=":material/show_chart:"):
        try:
            _wide_chart(
                _presentation_figure(
                    plot_phase_compositions(
                        result,
                        branch=branch,
                        component_index=names.index(component),
                        display=CompositionDisplay.MOL_PERCENT,
                        pressure_unit=PlotPressureUnit.PA,
                    ),
                    units,
                    x_quantity="temperature",
                ),
                key="phase_compositions_chart",
            )
        except ValueError as error:
            st.info(f"Phase-composition figure unavailable: {error}")


@st.cache_resource(show_spinner=False, max_entries=SMALL_RESULT_CACHE_ENTRIES)
def _calculate_critical(inputs: ScientificInputs) -> CriticalPointSearch:
    return find_critical_point(
        inputs.mixture(),
        inputs.temperature_k,
        inputs.pressure_pa,
        binary_interactions=inputs.binary_interactions(),
        minimum_temperature_k=inputs.minimum_model_temperature_k,
    )


@st.cache_resource(show_spinner=False, max_entries=SMALL_RESULT_CACHE_ENTRIES)
def _calculate_scan(inputs: ScientificInputs) -> CriticalPointScanResult:
    return scan_mixture_criticality(
        inputs.mixture(),
        CriticalPointScanSettings(
            max(0.8 * inputs.temperature_k, inputs.minimum_model_temperature_k),
            1.2 * inputs.temperature_k,
            0.5 * inputs.pressure_pa,
            1.5 * inputs.pressure_pa,
            temperature_points=7,
            pressure_points=7,
        ),
        binary_interactions=inputs.binary_interactions(),
    )


def _critical_attempts_table(units: UnitPreferences) -> None:
    """List every start that was tried, failed ones included."""

    attempts = cast(
        tuple[CriticalStartAttempt, ...] | None,
        get_result(session(), "critical_attempts"),
    )
    if not attempts:
        return
    st.markdown("**Starts tried, in order**")
    st.dataframe(
        [
            {
                "Start": attempt.start,
                "Trace ended": (
                    "not traced"
                    if attempt.trace_outcome == "not_traced"
                    else status_text(attempt.trace_outcome)
                ),
                f"Start T ({units.temperature.value})": (
                    None
                    if attempt.start_temperature_k is None
                    else _display_temperature(attempt.start_temperature_k, units)
                ),
                f"Start P ({units.pressure.value})": (
                    None
                    if attempt.start_pressure_pa is None
                    else _display_pressure(attempt.start_pressure_pa, units)
                ),
                "Solver": (
                    "not run"
                    if attempt.solver_status is None
                    else status_text(attempt.solver_status)
                ),
                "Engine reason": attempt.reason,
            }
            for attempt in attempts
        ],
        hide_index=True,
        width="stretch",
    )


def render_critical_point(inputs: ScientificInputs | None) -> None:
    st.header("Critical point")
    render_learn_panel("critical_point")
    units = unit_preferences()
    st.caption(
        "Certification requires solver convergence on both criticality conditions. "
        "A zero minimum stability eigenvalue alone identifies a spinodal condition, "
        "not a critical point."
    )
    st.caption(CRITICAL_START_NOTE)
    action_inputs = _action_inputs(inputs)
    with st.container(horizontal=True):
        run_solver = st.button(
            "RUN CRITICAL SOLVER",
            type="primary",
            disabled=action_inputs is None,
            icon=":material/play_arrow:",
        )
        run_map = st.button(
            "RUN CRITICALITY MAP",
            disabled=action_inputs is None,
            icon=":material/grid_on:",
        )
    _action_requirement(action_inputs)
    if run_solver:
        assert action_inputs is not None
        begin_result_attempt(session(), "critical")
        begin_result_attempt(session(), "critical_attempts")
        with st.status("Solving production critical conditions…") as status:
            status.caption(CRITICAL_TIME_NOTE)
            try:
                search = _calculate_critical(action_inputs)
                store_result(session(), "critical", search.result, action_inputs)
                store_result(
                    session(), "critical_attempts", search.attempts, action_inputs
                )
                status.update(label="Critical solver complete", state="complete")
            except Exception as error:  # noqa: BLE001 - a safe application boundary
                LOGGER.exception("Unexpected failure in the critical-point action")
                store_result_action_failure(
                    session(),
                    "critical",
                    failure_with_engine_reason(CRITICAL_ACTION_FAILURE, error),
                )
                status.update(label="Critical solver failed", state="error")
    if run_map:
        assert action_inputs is not None
        begin_result_attempt(session(), "critical_scan")
        with st.status("Evaluating bounded diagnostic map…") as status:
            try:
                store_result(
                    session(),
                    "critical_scan",
                    _calculate_scan(action_inputs),
                    action_inputs,
                )
                status.update(label="Criticality map complete", state="complete")
            except Exception as error:  # noqa: BLE001 - a safe application boundary
                LOGGER.exception("Unexpected failure in the criticality-map action")
                store_result_action_failure(
                    session(),
                    "critical_scan",
                    failure_with_engine_reason(CRITICAL_SCAN_ACTION_FAILURE, error),
                )
                status.update(label="Criticality map failed", state="error")
    raw = get_result(session(), "critical")
    if raw is None:
        if not _show_action_failure("critical"):
            st.info(
                "No production critical-point solve has been requested. Press RUN "
                "CRITICAL SOLVER above; RUN CRITICALITY MAP shows the stability "
                "map around the submitted state."
            )
    else:
        result = cast(MixtureCriticalPointResult, raw)
        _kij_result_note("critical")
        view = adapt_critical_result(result)
        _stale("critical", inputs)
        if view.certified:
            st.success("CERTIFIED CRITICAL POINT", icon=":material/verified:")
            certified = st.columns(2)
            certified[0].metric(
                "Tc",
                f"{_display_temperature(cast(float, view.temperature_k), units):.6g} "
                f"{units.temperature.value}",
            )
            certified[1].metric(
                "Pc",
                f"{_display_pressure(cast(float, view.pressure_pa), units):.6g} "
                f"{units.pressure.value}",
            )
        else:
            st.error(
                f"NOT CERTIFIED — {view.termination_reason}",
                icon=":material/cancel:",
            )
        _status_rows(
            [
                ("Production status", status_text(view.status), "Public enum"),
                ("Termination", view.termination_reason, "Production reason"),
                ("Iterations", str(view.iterations), "Solver iterations"),
                (
                    "lambda_min",
                    _full_precision(result.lambda_min),
                    "Dimensionless critical residual",
                ),
                (
                    "C",
                    _full_precision(result.cubic_coefficient),
                    "Critical cubic coefficient",
                ),
                (
                    "Scaled residual",
                    _full_precision(result.scaled_residual_norm),
                    "Dimensionless",
                ),
                (
                    "Jacobian conditioning",
                    _full_precision(
                        result.jacobian_condition_history[-1]
                        if result.jacobian_condition_history
                        else None
                    ),
                    "Final recorded condition estimate",
                ),
                (
                    "Critical direction",
                    "Unavailable"
                    if result.critical_direction is None
                    else str(result.critical_direction),
                    "Composition tangent basis",
                ),
            ]
        )
        _critical_attempts_table(units)
        if st.toggle("Show critical solver figures", key="critical_figures"):
            if result.history:
                _wide_chart(
                    plot_critical_solver_convergence(result),
                    key="critical_convergence_chart",
                )
                _wide_chart(
                    _presentation_figure(
                        plot_critical_solver_path(
                            result, pressure_unit=PlotPressureUnit.PA
                        ),
                        units,
                        x_quantity="temperature",
                        y_quantity="pressure",
                    ),
                    key="critical_path_chart",
                )
            if result.jacobian_condition_history:
                _wide_chart(
                    plot_critical_solver_conditioning(result),
                    key="critical_conditioning_chart",
                )
    scan_raw = get_result(session(), "critical_scan")
    if scan_raw is not None:
        _kij_result_note("critical_scan")
        _stale("critical_scan", inputs)
        overlay = cast(MixtureCriticalPointResult | None, raw)
        if result_is_stale(session(), "critical", inputs):
            overlay = None
        _wide_chart(
            _presentation_figure(
                plot_criticality_map(
                    cast(CriticalPointScanResult, scan_raw),
                    pressure_unit=PlotPressureUnit.PA,
                    critical_point=overlay,
                    metadata={"model": _result_metadata("critical_scan")},
                ),
                units,
                x_quantity="temperature",
                y_quantity="pressure",
            ),
            key="criticality_map_chart",
        )
    else:
        _show_action_failure("critical_scan")


@st.cache_data(show_spinner=False, max_entries=2)
def _records() -> tuple[Any, ...]:
    return load_module17_records(ROOT)


def render_validation() -> None:
    st.header("Validation")
    render_learn_panel("validation")
    units = unit_preferences()
    st.info(
        f"{validation_dataset_sentence(_model_scope())} "
        "The predictions on this page use kij = 0 with no fitted interaction "
        "parameters. "
        "Figures report only fields present in the protected Module 17 records."
    )
    submitted = session().get("submitted_inputs")
    if isinstance(submitted, ScientificInputs) and submitted.uses_kij:
        st.warning(
            f"Your case uses {submitted.binary_interaction_assumption}. This page "
            "always shows the kij = 0 validation record; your kij is not applied "
            "here.",
            icon=":material/tune:",
        )
    direction = cast(
        Literal["bubble", "dew"],
        st.segmented_control(
            "Prediction direction",
            ("bubble", "dew"),
            default="bubble",
            required=True,
            # Labels only: the stored value stays "bubble" or "dew".
            format_func=lambda value: value.capitalize(),
        ),
    )
    if st.button(
        "GENERATE VALIDATION FIGURES",
        type="primary",
        icon=":material/analytics:",
    ):
        session()["validation_direction"] = direction
    requested = session().get("validation_direction")
    if requested is None:
        st.caption("Figures are generated only after the explicit action above.")
        render_further_evidence(ROOT)
        return
    selected = cast(Literal["bubble", "dew"], requested)
    if selected != direction:
        st.warning(
            "Displayed figures are stale for the selected direction. Generate again."
        )
    records = _records()
    state_count, error_count, median_error, worst_error = (
        validation_pressure_error_summary(records, selected)
    )
    summary = st.columns(4)
    summary[0].metric("Module 17 states", str(state_count))
    summary[1].metric(f"{selected.capitalize()} error records", str(error_count))
    summary[2].metric("Median absolute pressure error", _optional(median_error) + "%")
    summary[3].metric("Worst absolute pressure error", _optional(worst_error) + "%")
    st.dataframe(
        pd.DataFrame(
            {
                "System": validation_system_name(system),
                "States": states,
                "Converged": converged,
                "Average error, AARD (%)": aard,
                "Bias (%)": bias,
                "Worst error (%)": worst,
            }
            for system, states, converged, aard, bias, worst in (
                validation_error_by_system(records, selected)
            )
        ).round(2),
        hide_index=True,
        width="stretch",
        key="validation_by_system",
    )
    st.caption(
        f"{selected.capitalize()} pressure errors over converged states only. "
        "An empty error means no state converged to a unique pressure."
    )
    with st.status("Rendering Module 21 validation figures…") as status:
        figures = (
            _presentation_figure(
                plot_validation_pressure_parity(
                    records,
                    direction=selected,
                    pressure_unit=PlotPressureUnit.PA,
                ),
                units,
                x_quantity="pressure",
                y_quantity="pressure",
            ),
            _presentation_figure(
                plot_validation_pressure_error(records, direction=selected),
                units,
                x_quantity="temperature",
            ),
            plot_validation_status(records, direction=selected),
        )
        composition_error: str | None
        try:
            composition_figure = plot_validation_composition_parity(
                records,
                direction=selected,
                component_index=0,
                display=CompositionDisplay.MOL_PERCENT,
            )
        except (ValueError, IndexError) as error:
            composition_figure = None
            composition_error = str(error)
        else:
            composition_error = None
        status.update(label="Production validation figures ready", state="complete")
    _square_chart(figures[0], key="validation_pressure_parity")
    _wide_chart(figures[1], key="validation_pressure_error")
    _wide_chart(figures[2], key="validation_status")
    if composition_figure is not None:
        _square_chart(composition_figure, key="validation_composition_parity")
    elif composition_error is not None:
        st.info(f"Composition parity unavailable: {composition_error}")
    outcomes = record_solver_outcomes(ROOT, selected)
    if outcomes:
        st.subheader("Solver codes in the record")
        st.caption(
            f"{len(outcomes)} {selected} states whose engine codes need a word of "
            "explanation, read from the committed Module 17 record."
        )
        st.dataframe(
            pd.DataFrame(
                {
                    "State": item.source_point_id,
                    "T (K)": item.temperature_k,
                    "Status": item.status,
                    "Codes": ", ".join(item.codes),
                    "Plain language": item.explanation,
                }
                for item in outcomes
            ),
            hide_index=True,
            width="stretch",
        )
    st.subheader("Retrospective nearest-root diagnostics")
    st.error(
        "NOT PRODUCTION PREDICTIONS — retrospective nearest-root diagnostics only.",
        icon=":material/warning:",
    )
    try:
        _wide_chart(
            _presentation_figure(
                plot_validation_retrospective_diagnostics(
                    records, pressure_unit=PlotPressureUnit.PA
                ),
                units,
                x_quantity="pressure",
                y_quantity="pressure",
            ),
            key="validation_retrospective",
        )
    except ValueError as error:
        st.info(f"Retrospective diagnostics unavailable: {error}")
    st.caption("Signed relative pressure error = 100*(P_pred-P_exp)/P_exp.")
    render_further_evidence(ROOT)


def render_diagnostics(inputs: ScientificInputs | None) -> None:
    st.header("Diagnostics")
    render_learn_panel("diagnostics")
    st.caption("Public engineering evidence; structured failures remain failures.")
    flash_raw = get_result(session(), "flash")
    envelope_raw = get_result(session(), "envelope")
    critical_raw = get_result(session(), "critical")
    if flash_raw is not None:
        result = cast(TwoPhaseFlashResult, flash_raw)
        _stale("flash", inputs)
        st.subheader("Flash and stability")
        _status_rows(
            [
                ("Phase", status_text(result.phase_state), "Public phase state"),
                (
                    "Solver status",
                    status_text(result.convergence_status),
                    "Public convergence status",
                ),
                (
                    "Termination / failure",
                    result.failure_reason or "None reported",
                    "Verbatim public reason",
                ),
                ("Iterations", str(len(result.iteration_history)), "Flash iterations"),
                (
                    "Stability",
                    status_text(result.phase_stability.status),
                    "Bounded stability result",
                ),
            ]
        )
        _flash_details(result)
        # The flash diagnostics, then any about the stability verdict (P12 b).
        listed = (*result.diagnostics, *result.phase_stability.verdict_diagnostics)
        if listed:
            st.dataframe(
                pd.DataFrame(
                    {
                        "Code": item.code,
                        "Severity": _value(item.severity),
                        "Category": _value(item.category),
                        "Message": item.message,
                        "Meaning": CODE_GLOSSARY.get(item.code, ""),
                        "Value": item.value,
                    }
                    for item in listed
                ),
                hide_index=True,
                width="stretch",
            )
        if result.iteration_history:
            latest = result.iteration_history[-1]
            _status_rows(
                [
                    ("Latest iteration", str(latest.iteration), "Iteration index"),
                    (
                        "Maximum log-K residual",
                        _full_precision(latest.maximum_log_k_residual),
                        "Dimensionless",
                    ),
                    (
                        "Maximum equilibrium residual",
                        _full_precision(latest.maximum_fugacity_equilibrium_residual),
                        "Dimensionless",
                    ),
                    (
                        "Maximum material-balance residual",
                        _full_precision(
                            latest.phase_compositions.maximum_material_balance_residual
                        ),
                        "Mole fraction",
                    ),
                    (
                        "Rachford-Rice status",
                        status_text(latest.rachford_rice.status),
                        f"{latest.rachford_rice.iterations} iterations",
                    ),
                ]
            )
    if envelope_raw is not None:
        envelope = cast(PhaseEnvelopeResult, envelope_raw)
        _stale("envelope", inputs)
        st.subheader("Envelope continuation")
        _status_rows(
            [
                (
                    branch.branch_kind.value,
                    status_text(branch.termination_reason),
                    f"{len(branch.points)} accepted · "
                    f"{len(branch.rejected_attempts)} rejected · "
                    f"{branch.termination_message}",
                )
                for branch in (envelope.bubble_branch, envelope.dew_branch)
            ]
        )
        st.caption("Turning indicators are continuation geometry, not critical points.")
        for branch in (envelope.bubble_branch, envelope.dew_branch):
            _render_code_explanations(_codes(branch.diagnostics))
    saturation_raw = get_result(session(), "saturation")
    if saturation_raw is not None:
        saturation = cast(
            tuple[SaturationPressureResult, SaturationPressureResult], saturation_raw
        )
        _stale("saturation", inputs)
        st.subheader("Saturation at the operating temperature")
        st.dataframe(
            pd.DataFrame(
                {
                    "Direction": label,
                    "Status": _value(result.status),
                    "Pressure (Pa)": _optional(result.pressure_pa),
                    "Failure reason": result.failure_reason or "None reported",
                    "Codes": ", ".join(_codes(result.diagnostics)),
                    "Plain language": explanation_text(_codes(result.diagnostics)),
                }
                for label, result in zip(("bubble", "dew"), saturation, strict=True)
            ),
            hide_index=True,
            width="stretch",
        )
    if critical_raw is not None:
        critical = cast(MixtureCriticalPointResult, critical_raw)
        _stale("critical", inputs)
        st.subheader("Critical solver")
        _status_rows(
            [
                ("Status", status_text(critical.status), "Production status"),
                (
                    "Certified",
                    str(adapt_critical_result(critical).certified),
                    "Requires exact CONVERGED status",
                ),
                ("Termination", critical.termination_reason, "Production reason"),
                ("Iterations", str(critical.iterations), "Solver iterations"),
                (
                    "Accepted / rejected",
                    f"{critical.accepted_steps} / {critical.rejected_steps}",
                    "Line-search evidence",
                ),
                ("Function evaluations", str(critical.function_evaluations), "Count"),
            ]
        )
    if (
        flash_raw is None
        and envelope_raw is None
        and critical_raw is None
        and saturation_raw is None
    ):
        st.info("Run a calculation to populate diagnostics.")
    st.subheader("What the diagnostic codes mean")
    st.caption(DIAGNOSTIC_GLOSSARY_CAPTION)
    st.dataframe(pd.DataFrame(glossary_rows()), hide_index=True, width="stretch")
    if st.toggle("Show advanced raw public objects", key="diagnostics_raw"):
        if flash_raw is not None:
            st.json(asdict(cast(TwoPhaseFlashResult, flash_raw)))
        if envelope_raw is not None:
            _raw_envelope(cast(PhaseEnvelopeResult, envelope_raw))
        if critical_raw is not None:
            st.json(asdict(cast(MixtureCriticalPointResult, critical_raw)))


def envelope_summary(result: PhaseEnvelopeResult) -> dict[str, object]:
    """The envelope's top-level fields, without its per-step histories."""

    def branch(traced: PhaseEnvelopeBranchResult) -> dict[str, object]:
        return {
            "branch_kind": traced.branch_kind.value,
            "termination_reason": traced.termination_reason.value,
            "termination_message": traced.termination_message,
            "accepted_points": len(traced.points),
            "rejected_attempts": len(traced.rejected_attempts),
            "diagnostic_codes": list(_codes(traced.diagnostics)),
        }

    return {
        "bubble_branch": branch(result.bubble_branch),
        "dew_branch": branch(result.dew_branch),
        "diagnostic_codes": list(_codes(result.diagnostics)),
    }


def raw_envelope_json(result: PhaseEnvelopeResult) -> bytes:
    """The complete raw envelope object as JSON (tens of megabytes)."""

    return json.dumps(asdict(result), default=str).encode("utf-8")


def _raw_envelope(result: PhaseEnvelopeResult) -> None:
    # The full object holds every saturation solve of every step: about 40 MB
    # of JSON for the default case. Drawn as a JSON tree it froze the browser
    # tab, so the page shows a summary and the full object is a download that
    # is built only when it is clicked.
    st.markdown("**Phase envelope** (summary; the full object is a download)")
    st.json(envelope_summary(result))
    st.download_button(
        "Download raw envelope (JSON)",
        data=lambda: raw_envelope_json(result),
        file_name="openphase-raw-envelope.json",
        mime="application/json",
        key="download_raw_envelope",
        on_click="ignore",
        icon=":material/download:",
    )


SWEEP_TABLE_COLUMNS: Final = (
    "Point",
    "Status",
    "Temperature (K)",
    "Pressure (MPa)",
    "Phase",
    "Convergence",
    "Stability",
    "Vapor fraction",
    "Liquid fraction",
    "Liquid Z",
    "Vapor Z",
    "Single-phase Z",
    "Iterations",
)


def _rounded(value: float | None, digits: int) -> str:
    """Round for reading. Exports keep full precision; this display does not.

    Every display cell is text, so a column that mixes values with the "—"
    placeholder still has one Arrow type and renders without a conversion
    warning.
    """

    return "—" if value is None else f"{float(value):.{digits}f}"


def _sweep_table(
    result: SweepResult, units: UnitPreferences = DEFAULT_UNITS
) -> pd.DataFrame:
    temperature_column = f"Temperature ({units.temperature.value})"
    pressure_column = f"Pressure ({units.pressure.value})"
    columns = list(SWEEP_TABLE_COLUMNS)
    columns[2] = temperature_column
    columns[3] = pressure_column
    rows = []
    for point in result.points:
        rows.append(
            {
                "Point": point.index + 1,
                "Status": "FAILED" if point.status == "failed" else "Calculated",
                temperature_column: _rounded(
                    _display_temperature(point.temperature_k, units), 4
                ),
                pressure_column: _rounded(
                    _display_pressure(point.pressure_pa, units), 5
                ),
                "Phase": point.phase_state or "—",
                "Convergence": point.convergence_status or "—",
                "Stability": point.stability_status or "—",
                "Vapor fraction": _rounded(point.vapor_fraction, 5),
                "Liquid fraction": _rounded(point.liquid_fraction, 5),
                "Liquid Z": _rounded(point.liquid_z, 5),
                "Vapor Z": _rounded(point.vapor_z, 5),
                "Single-phase Z": _rounded(point.single_phase_z, 5),
                "Iterations": (
                    "—" if point.iteration_count is None else str(point.iteration_count)
                ),
            }
        )
    return pd.DataFrame(rows, columns=columns)


def _sweep_series(
    result: SweepResult,
    attribute: str,
    units: UnitPreferences = DEFAULT_UNITS,
) -> tuple[list[float], list[float | None]]:
    """Return every abscissa, with ``None`` wherever the quantity is absent.

    Dropping absent points would hand Plotly a contiguous array and it would
    draw a straight segment from the last good point to the next one, silently
    interpolating across a failed or unavailable calculation. Keeping the
    abscissa and emitting ``None`` is what makes ``connectgaps=False`` break the
    line exactly where the science stops.
    """

    x: list[float] = []
    y: list[float | None] = []
    for point in result.points:
        value = (
            _display_pressure(point.pressure_pa, units)
            if result.request.kind == "pressure"
            else _display_temperature(point.temperature_k, units)
        )
        x.append(value)
        if point.status == "failed":
            y.append(None)
            continue
        quantity = getattr(point, attribute)
        y.append(None if quantity is None else float(quantity))
    return x, y


def _sweep_failure_marks(
    result: SweepResult, units: UnitPreferences = DEFAULT_UNITS
) -> list[float]:
    return [
        (
            _display_pressure(point.pressure_pa, units)
            if result.request.kind == "pressure"
            else _display_temperature(point.temperature_k, units)
        )
        for point in result.points
        if point.status == "failed"
    ]


def _sweep_axis_title(result: SweepResult, units: UnitPreferences) -> str:
    unit = units.pressure if result.request.kind == "pressure" else units.temperature
    return f"{result.request.kind.capitalize()} ({unit.value})"


def _mark_failed_points(
    figure: go.Figure, result: SweepResult, units: UnitPreferences
) -> go.Figure:
    """Draw failed abscissae explicitly so a gap is never read as smooth."""

    failures = _sweep_failure_marks(result, units)
    for index, value in enumerate(failures):
        figure.add_vline(
            x=value,
            line_width=1,
            line_dash="dot",
            line_color="#B3261E",
            annotation_text="failed" if index == 0 else None,
            annotation_position="top",
        )
    return figure


def _vapor_fraction_figure(
    result: SweepResult, units: UnitPreferences = DEFAULT_UNITS
) -> go.Figure:
    x, y = _sweep_series(result, "vapor_fraction", units)
    figure = go.Figure()
    figure.add_trace(
        go.Scatter(
            x=x,
            y=y,
            mode="lines+markers",
            name="Vapor fraction",
            connectgaps=False,
        )
    )
    figure.update_layout(
        title="Vapor fraction",
        xaxis_title=_sweep_axis_title(result, units),
        yaxis_title="Vapor fraction (-)",
    )
    return _mark_failed_points(figure, result, units)


def _z_factor_figure(
    result: SweepResult, units: UnitPreferences = DEFAULT_UNITS
) -> go.Figure:
    figure = go.Figure()
    for attribute, label in (
        ("liquid_z", "Liquid Z"),
        ("vapor_z", "Vapor Z"),
        ("single_phase_z", "Single-phase Z"),
    ):
        x, y = _sweep_series(result, attribute, units)
        if all(value is None for value in y):
            continue
        figure.add_trace(
            go.Scatter(x=x, y=y, mode="lines+markers", name=label, connectgaps=False)
        )
    figure.update_layout(
        title="Compressibility factors",
        xaxis_title=_sweep_axis_title(result, units),
        yaxis_title="Z (-)",
    )
    return _mark_failed_points(figure, result, units)


def _sweep_controls(
    inputs: ScientificInputs, units: UnitPreferences
) -> tuple[SweepKind, float, float, int]:
    """Collect sweep bounds; the fixed variable comes from the submitted case."""

    synchronize_sweep_inputs(session())
    initialize_sweep_widget_state(session())
    kind = cast(
        SweepKind,
        st.segmented_control(
            "Swept variable",
            options=["pressure", "temperature"],
            required=True,
            format_func=lambda value: value.capitalize(),
            key=SWEEP_KIND_WIDGET_KEY,
            on_change=synchronize_sweep_widget_inputs,
            args=(session(),),
        )
        or "pressure",
    )
    if kind == "pressure":
        st.caption(
            f"Pressure is swept at the submitted temperature of "
            f"{_display_temperature(inputs.temperature_k, units):g} "
            f"{units.temperature.value}."
        )
        label_start = f"Start pressure ({units.pressure.value})"
        label_end = f"End pressure ({units.pressure.value})"
    else:
        st.caption(
            f"Temperature is swept at the submitted pressure of "
            f"{_display_pressure(inputs.pressure_pa, units):g} "
            f"{units.pressure.value}."
        )
        label_start = f"Start temperature ({units.temperature.value})"
        label_end = f"End temperature ({units.temperature.value})"

    with st.container(horizontal=True):
        start = st.number_input(
            label_start,
            step=1.0,
            key=SWEEP_START_WIDGET_KEY,
            on_change=synchronize_sweep_widget_inputs,
            args=(session(),),
        )
        end = st.number_input(
            label_end,
            step=1.0,
            key=SWEEP_END_WIDGET_KEY,
            on_change=synchronize_sweep_widget_inputs,
            args=(session(),),
        )
        points = st.number_input(
            "Points",
            min_value=MIN_SWEEP_POINTS,
            max_value=MAX_SWEEP_POINTS,
            step=1,
            key=SWEEP_POINTS_WIDGET_KEY,
            on_change=synchronize_sweep_widget_inputs,
            args=(session(),),
        )
    return kind, float(start), float(end), int(points)


def render_engineering_sweeps(inputs: ScientificInputs | None) -> None:
    """Bounded sweeps that call the existing verified flash API at every point."""

    st.header("Engineering sweeps")
    render_learn_panel("engineering_sweeps")
    units = unit_preferences()
    st.caption(
        "Every point is one call into the existing verified flash and stability "
        "API. A point that fails stays reported as FAILED and is never "
        "interpolated away."
    )

    action_inputs = _action_inputs(inputs)
    if inputs is None:
        _action_requirement(inputs)
    elif action_inputs is None:
        st.caption(
            ":material/lock: Submit RUN FLASH for the current inputs to enable sweeps."
        )

    kind, start, end, points = (
        _sweep_controls(inputs, units)
        if inputs
        else (
            "pressure",
            1.0,
            20.0,
            DEFAULT_SWEEP_POINTS,
        )
    )

    run = st.button(
        "RUN SWEEP",
        type="primary",
        icon=":material/play_arrow:",
        disabled=action_inputs is None,
        key="run_sweep",
    )

    if run and action_inputs is not None:
        fixed = (
            _display_temperature(action_inputs.temperature_k, units)
            if kind == "pressure"
            else _display_pressure(action_inputs.pressure_pa, units)
        )
        try:
            request = validate_sweep_request(
                kind,
                action_inputs.composition_mol_percent,
                fixed_value=fixed,
                start=start,
                end=end,
                points=points,
                temperature_unit=units.temperature,
                pressure_unit=units.pressure,
                kij=action_inputs.kij,
            )
        except SweepValidationError as error:
            st.error(f"Submission unavailable: {error}")
        else:
            begin_result_attempt(session(), "sweep")
            progress = st.progress(0.0, text="Starting sweep…")

            def _advance(done: int, total: int) -> None:
                progress.progress(
                    done / total,
                    text=f"Evaluated {done} of {total} points…",
                )

            try:
                with st.spinner("Running the sweep…"):
                    result = _calculate_sweep(request, _advance)
            except Exception as error:  # noqa: BLE001 - a safe application boundary
                LOGGER.exception("Unexpected failure in the engineering-sweep action")
                store_result_action_failure(
                    session(),
                    "sweep",
                    failure_with_engine_reason(SWEEP_ACTION_FAILURE, error),
                )
            else:
                store_result(session(), "sweep", result, action_inputs)
            finally:
                progress.empty()

    sweep = cast(SweepResult | None, get_result(session(), "sweep"))
    if sweep is None:
        if not _show_action_failure("sweep"):
            st.info(
                "No sweep has been calculated yet. Choose the swept variable and "
                "its range above, then press RUN SWEEP."
            )
        return
    if _stale("sweep", inputs):
        return
    _kij_result_note("sweep")

    failed = sweep.failed_count
    with st.container(horizontal=True):
        st.metric("Points requested", sweep.request.points)
        st.metric("Calculated", sweep.calculated_count)
        st.metric("Failed", failed)
    if failed:
        st.warning(
            f"{failed} of {sweep.request.points} points failed and are reported "
            "as FAILED. Each one breaks the plotted line instead of being "
            "interpolated across."
        )

    _wide_chart(_vapor_fraction_figure(sweep, units), key="sweep_vapor_fraction")
    _wide_chart(_z_factor_figure(sweep, units), key="sweep_z_factors")

    st.subheader("Phase-state results")
    st.dataframe(_sweep_table(sweep, units), width="stretch", hide_index=True)
    st.caption(
        "Displayed values are rounded for reading. Exports carry full precision."
    )

    document = build_sweep_export_document(sweep, units)
    st.subheader("Export sweep")
    with st.container(horizontal=True):
        st.download_button(
            "Download CSV",
            data=export_sweep_csv_bytes(sweep, units),
            file_name="openphase-engineering-sweep.csv",
            mime="text/csv;charset=utf-8",
            key="download_sweep_csv",
            on_click="ignore",
            width="content",
            icon=":material/download:",
        )
        st.download_button(
            "Download JSON",
            data=export_json_bytes(document),
            file_name="openphase-engineering-sweep.json",
            mime="application/json",
            key="download_sweep_json",
            on_click="ignore",
            width="content",
            icon=":material/download:",
        )
