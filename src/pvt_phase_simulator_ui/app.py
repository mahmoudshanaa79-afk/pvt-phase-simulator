"""Application shell, navigation, and explicit scientific input boundary."""

from __future__ import annotations

import logging
from collections.abc import MutableMapping
from pathlib import Path
from typing import Any

import streamlit as st

from pvt_phase_simulator.eos.flash import calculate_two_phase_flash
from pvt_phase_simulator_ui.adapters import (
    BUTANE_NOTE,
    COMPONENT_NAMES,
    GAS_NOTE,
    KIJ_HELP,
    KIJ_KEYS,
    KIJ_MAXIMUM,
    KIJ_MINIMUM,
    KIJ_PAIR_LABELS,
    KIJ_STEP,
    InputValidationError,
    ScientificInputs,
    composition_total,
    validate_scientific_inputs,
)
from pvt_phase_simulator_ui.case_files import (
    CaseFileError,
    OpenPhaseCase,
    apply_case_to_state,
    case_from_state,
    load_case,
    serialize_case,
)
from pvt_phase_simulator_ui.context import session
from pvt_phase_simulator_ui.learn import render_learn_toggle
from pvt_phase_simulator_ui.state import (
    INPUT_EXAMPLES,
    apply_selected_input_example,
    begin_result_attempt,
    failure_with_engine_reason,
    initialize_session,
    store_result,
    store_result_action_failure,
    synchronize_unit_inputs,
)
from pvt_phase_simulator_ui.styles import apply_focus_styles
from pvt_phase_simulator_ui.units import (
    PRESSURE_UNITS,
    TEMPERATURE_UNITS,
    PressureUnit,
    TemperatureUnit,
)
from pvt_phase_simulator_ui.volume_translation_view import (
    render_volume_translation_option,
)

PAGES_DIRECTORY = Path(__file__).with_name("pages")
LOGGER = logging.getLogger(__name__)

#: Added to every refused case file: how to get a file that loads.
CASE_LOAD_HINT = (
    "Choose a .json file made with Save case in OpenPhase, or enter the inputs "
    "in the form instead."
)
FLASH_ACTION_FAILURE = (
    "The flash calculation stopped unexpectedly and did not return a result. "
    "Any earlier flash result was removed so it cannot be mistaken for the "
    "current calculation. Review the inputs and try again."
)
PAGE_RENDER_FAILURE = (
    "This view could not be displayed because the application encountered an "
    "unexpected error. No failed calculation has been presented as a result. "
    "Return to Overview or retry the action."
)
INPUT_PANEL_FAILURE = (
    "The input panel could not be prepared because the application encountered "
    "an unexpected error. No calculation was run. Refresh the page and try again."
)
CASE_LOAD_FAILURE = (
    "Case load unavailable because the file could not be processed safely. "
    "No inputs were changed and no calculation was run."
)
USER_KIJ_BADGE = "user-supplied kij"
#: The Reservoir Oil page has its own fluid, so the sidebar mixture is not
#: described there.
RESERVOIR_OIL_HEADER = "Peng-Robinson EOS - components and kij of the oil chosen below"
CASE_SAVE_FAILURE = (
    "Case save unavailable because the current inputs could not be serialized "
    "safely. Review the inputs and try again."
)


@st.cache_resource(show_spinner=False, max_entries=16)
def _cached_flash(inputs: ScientificInputs) -> object:
    """Cache an unchanged submitted case without changing its calculations.

    The flash result is deeply immutable, so the cached object is returned as
    is (see ``LARGE_RESULT_CACHE_ENTRIES`` in ``views.py``).
    """

    return calculate_two_phase_flash(
        inputs.mixture(),
        inputs.temperature_k,
        inputs.pressure_pa,
        binary_interactions=inputs.binary_interactions(),
    )


def _load_case_inputs(
    data: bytes | str, state: MutableMapping[str, Any]
) -> OpenPhaseCase:
    """Validate a complete file before atomically restoring input state."""

    case = load_case(data)
    apply_case_to_state(case, state)
    return case


def _case_controls() -> None:
    """Render input-only case persistence without submitting a calculation."""

    with st.expander("Save or load case"):
        st.caption(
            "Cases are versioned JSON inputs only. Loading validates the entire "
            "file and never runs a calculation."
        )
        uploaded = st.file_uploader(
            "OpenPhase case file",
            type="json",
            max_upload_size=1,
            key="openphase_case_file",
        )
        load_requested = st.button(
            "Load case",
            disabled=uploaded is None,
            key="load_openphase_case",
            icon=":material/upload_file:",
        )
        if load_requested and uploaded is not None:
            try:
                _load_case_inputs(uploaded.getvalue(), session())
            except CaseFileError as error:
                st.error(f"Case load unavailable: {error} {CASE_LOAD_HINT}")
            except Exception:  # noqa: BLE001 - uploaded data must not expose internals
                LOGGER.exception("Unexpected failure while loading a case file")
                st.error(CASE_LOAD_FAILURE)
            else:
                st.success("Case loaded. Inputs restored; no calculation was run.")

        try:
            payload = serialize_case(case_from_state(session()))
        except CaseFileError as error:
            st.caption(f"Save unavailable until all case inputs are valid: {error}")
        except Exception:  # noqa: BLE001 - session data must not expose internals
            LOGGER.exception("Unexpected failure while serializing a case file")
            st.caption(CASE_SAVE_FAILURE)
        else:
            st.download_button(
                "Save case",
                data=payload,
                file_name="openphase-case.json",
                mime="application/json",
                key="save_openphase_case",
                on_click="ignore",
                width="content",
                icon=":material/download:",
            )


def _kij_inputs(values: tuple[float, ...]) -> tuple[float, float, float]:
    """The optional, collapsed kij inputs; pairs absent from the mixture are off."""

    present = (
        values[0] > 0.0 and values[1] > 0.0,
        values[0] > 0.0 and values[2] > 0.0,
        values[1] > 0.0 and values[2] > 0.0,
    )
    with st.expander("Advanced: binary interaction (kij)", expanded=False):
        st.caption(
            "kij = 0 unless you change it. Only pairs present in the mixture "
            "can be set."
        )
        entered = [
            float(
                st.number_input(
                    f"kij {label}" + ("" if present[index] else " (not in mixture)"),
                    min_value=KIJ_MINIMUM,
                    max_value=KIJ_MAXIMUM,
                    step=KIJ_STEP,
                    format="%.4f",
                    key=KIJ_KEYS[index],
                    help=KIJ_HELP,
                    disabled=not present[index],
                )
            )
            for index, label in enumerate(KIJ_PAIR_LABELS)
        ]
    return (entered[0], entered[1], entered[2])


def _butane_inputs() -> tuple[float, float]:
    """The optional butane amounts, with what is known about their accuracy."""

    with st.expander("More components: butanes", expanded=False):
        isobutane = st.number_input(
            "Isobutane (mol %)", format="%.15g", key="isobutane_pct"
        )
        n_butane = st.number_input(
            "n-Butane (mol %)", format="%.15g", key="n_butane_pct"
        )
        st.caption(BUTANE_NOTE)
    return isobutane, n_butane


def _gas_inputs() -> tuple[float, float, float]:
    """The optional gas amounts, with what is known about their accuracy."""

    with st.expander("More components: CO2, N2, H2S", expanded=False):
        carbon_dioxide = st.number_input(
            "Carbon dioxide, CO2 (mol %)", format="%.15g", key="carbon_dioxide_pct"
        )
        nitrogen = st.number_input(
            "Nitrogen, N2 (mol %)", format="%.15g", key="nitrogen_pct"
        )
        hydrogen_sulfide = st.number_input(
            "Hydrogen sulfide, H2S (mol %)",
            format="%.15g",
            key="hydrogen_sulfide_pct",
        )
        st.caption(GAS_NOTE)
    return carbon_dioxide, nitrogen, hydrogen_sulfide


def _input_form() -> tuple[ScientificInputs | None, bool]:
    with st.sidebar:
        # Capture any field edits from the prior browser event before building
        # the downloadable case, and before any load can replace widget state.
        synchronize_unit_inputs(session())
        render_learn_toggle()
        _case_controls()
        st.subheader("Fluid inputs")
        st.caption("Display and entry units")
        st.segmented_control(
            "Temperature unit",
            options=[unit.value for unit in TEMPERATURE_UNITS],
            required=True,
            key="temperature_unit",
            on_change=synchronize_unit_inputs,
            args=(session(),),
        )
        st.segmented_control(
            "Pressure unit",
            options=[unit.value for unit in PRESSURE_UNITS],
            required=True,
            key="pressure_unit",
            on_change=synchronize_unit_inputs,
            args=(session(),),
        )
        synchronize_unit_inputs(session())
        st.selectbox(
            "Example case",
            options=[example.label for example in INPUT_EXAMPLES],
            index=None,
            placeholder="Choose an example",
            key="input_example",
            on_change=apply_selected_input_example,
            args=(session(),),
        )
        selected_label = session().get("input_example")
        prior_label = session().get("rendered_input_example")
        selected_example = next(
            (
                example
                for example in INPUT_EXAMPLES
                if example.label == selected_label and selected_label != prior_label
            ),
            None,
        )
        st.caption("Examples fill the inputs only; they do not run a calculation.")
        temperature_unit = str(session()["temperature_unit"])
        pressure_unit = str(session()["pressure_unit"])
        st.caption(
            "Verified components · precise mol % entry · "
            f"{temperature_unit} and {pressure_unit} field units"
        )
        with st.form("scientific_inputs", border=True):
            methane = st.number_input(
                "Methane (mol %)", format="%.15g", key="methane_pct"
            )
            ethane = st.number_input("Ethane (mol %)", format="%.15g", key="ethane_pct")
            propane = st.number_input(
                "Propane (mol %)", format="%.15g", key="propane_pct"
            )
            temperature = st.number_input(
                f"Temperature ({temperature_unit})",
                format="%.17g",
                key="temperature_value",
            )
            pressure = st.number_input(
                f"Pressure ({pressure_unit})",
                format="%.17g",
                key="pressure_value",
            )
            if selected_example is None:
                values: tuple[float, ...] = (methane, ethane, propane)
            else:
                values = (
                    selected_example.methane_pct,
                    selected_example.ethane_pct,
                    selected_example.propane_pct,
                )
                temperature = float(session()["temperature_value"])
                pressure = float(session()["pressure_value"])
            kij = _kij_inputs(values)
            butanes = _butane_inputs()
            if selected_example is not None:
                butanes = (
                    selected_example.isobutane_pct,
                    selected_example.n_butane_pct,
                )
            gases = _gas_inputs()
            if selected_example is not None:
                gases = (
                    selected_example.carbon_dioxide_pct,
                    selected_example.nitrogen_pct,
                    selected_example.hydrogen_sulfide_pct,
                )
            values += butanes + gases
            try:
                # Validate the displayed fields, but construct scientific identity
                # from the authoritative SI state maintained by the unit callback.
                validate_scientific_inputs(
                    values,
                    temperature,
                    pressure,
                    temperature_unit=temperature_unit,
                    pressure_unit=pressure_unit,
                    kij=kij,
                    supported_range=True,
                )
                validated = validate_scientific_inputs(
                    values,
                    float(session()["temperature_k"]),
                    float(session()["pressure_pa"]),
                    temperature_unit=TemperatureUnit.KELVIN,
                    pressure_unit=PressureUnit.PA,
                    kij=kij,
                    supported_range=True,
                )
                validation_error = None
            except InputValidationError as error:
                validated = None
                validation_error = str(error)
            total = composition_total(values)
            if validation_error is None:
                st.caption(f"Composition total: {total:.12g} mol % · ready")
            else:
                st.error(
                    f"Submission unavailable: {validation_error} "
                    f"Current total: {total:.12g} mol %."
                )
            submitted = st.form_submit_button(
                "RUN FLASH",
                type="primary",
                width="stretch",
                icon=":material/play_arrow:",
            )
        st.caption("A submit converts field values to internal K and Pa exactly once.")
        render_volume_translation_option()
    session()["rendered_input_example"] = session().get("input_example")
    session()["current_inputs"] = validated
    if submitted:
        session()["submitted_inputs"] = validated
        session()["input_error"] = validation_error
        if validated is not None:
            session()["temperature_k"] = validated.temperature_k
            session()["pressure_pa"] = validated.pressure_pa
            session()["pressure_mpa"] = validated.pressure_mpa
    return validated, bool(submitted and validated is not None)


def _header(*, on_reservoir_oil_page: bool) -> None:
    """The title, and what the page below it is calculated from."""

    st.caption("OPENPHASE")
    st.title("Hydrocarbon Phase Behavior")
    if on_reservoir_oil_page:
        st.caption(RESERVOIR_OIL_HEADER)
        return
    submitted = session().get("submitted_inputs")
    count = len(COMPONENT_NAMES)
    if isinstance(submitted, ScientificInputs):
        count = len(submitted.component_names)
    if isinstance(submitted, ScientificInputs) and (
        submitted.uses_kij or submitted.uses_gases
    ):
        if submitted.uses_kij:
            st.badge(USER_KIJ_BADGE, icon=":material/tune:", color="orange")
        st.caption(
            f"Peng-Robinson EOS - {count} verified components - "
            f"{submitted.binary_interaction_assumption}"
        )
    else:
        st.caption(f"Peng-Robinson EOS - {count} verified components - kij = 0")
    if isinstance(submitted, ScientificInputs) and submitted.uses_butanes:
        st.warning(BUTANE_NOTE, icon=":material/info:")
    if isinstance(submitted, ScientificInputs) and submitted.uses_gases:
        st.warning(GAS_NOTE, icon=":material/info:")


def run_app() -> None:
    """Render the installed UI and run heavy flash work after stable page chrome."""

    st.set_page_config(
        page_title="OpenPhase",
        page_icon=":material/science:",
        layout="wide",
        # Expanded on a desktop, collapsed on a phone where it would cover the page.
        initial_sidebar_state="auto",
    )
    apply_focus_styles()
    try:
        initialize_session(session())
        inputs, run_flash = _input_form()
    except Exception:  # noqa: BLE001 - never expose Streamlit's raw exception UI
        LOGGER.exception("Unexpected error while preparing the scientific input panel")
        st.error(INPUT_PANEL_FAILURE, icon=":material/error:")
        return
    if run_flash:
        begin_result_attempt(session(), "flash")
    reservoir_oil_page = st.Page(
        PAGES_DIRECTORY / "reservoir_oil.py",
        title="Reservoir Oil",
        icon=":material/oil_barrel:",
    )
    page = st.navigation(
        [
            st.Page(
                PAGES_DIRECTORY / "overview.py",
                title="Overview",
                icon=":material/dashboard:",
                default=True,
            ),
            st.Page(
                PAGES_DIRECTORY / "phase_envelope.py",
                title="Phase Envelope",
                icon=":material/show_chart:",
            ),
            st.Page(
                PAGES_DIRECTORY / "critical_point.py",
                title="Critical Point",
                icon=":material/target:",
            ),
            st.Page(
                PAGES_DIRECTORY / "engineering_sweeps.py",
                title="Engineering Sweeps",
                icon=":material/ssid_chart:",
            ),
            reservoir_oil_page,
            st.Page(
                PAGES_DIRECTORY / "second_model.py",
                title="Second Model",
                icon=":material/compare:",
            ),
            st.Page(
                PAGES_DIRECTORY / "validation.py",
                title="Validation",
                icon=":material/fact_check:",
            ),
            st.Page(
                PAGES_DIRECTORY / "diagnostics.py",
                title="Diagnostics",
                icon=":material/monitoring:",
            ),
        ],
        position="sidebar",
    )
    # Compared as an object: without a Streamlit server a page has no title.
    _header(on_reservoir_oil_page=page is reservoir_oil_page)
    try:
        page.run()
    except Exception:  # noqa: BLE001 - never expose Streamlit's raw exception UI
        LOGGER.exception("Unexpected error while rendering Streamlit page %s", page)
        st.error(PAGE_RENDER_FAILURE, icon=":material/error:")
    if run_flash:
        assert inputs is not None
        with st.sidebar.status("Running production flash…", expanded=True) as status:
            status.write("Evaluating stability and phase split for the submitted case.")
            status.caption("An unchanged submitted case reuses the bounded UI cache.")
            try:
                result = _cached_flash(inputs)
                store_result(session(), "flash", result, inputs)
                status.update(label="Flash complete", state="complete", expanded=False)
            except Exception as error:  # noqa: BLE001 - a safe application boundary
                LOGGER.exception("Unexpected failure in the production flash action")
                message = failure_with_engine_reason(FLASH_ACTION_FAILURE, error)
                store_result_action_failure(session(), "flash", message)
                status.update(label="Flash failed", state="error", expanded=True)
                st.error(message, icon=":material/error:")
            else:
                st.rerun()
