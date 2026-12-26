"""Pure validation and lossless presentation adapters for the UI boundary."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from math import fsum, isfinite
from pathlib import Path
from statistics import median
from typing import Final, Literal

from pvt_phase_simulator.eos.critical_point import (
    CriticalPointStatus,
    MixtureCriticalPointResult,
)
from pvt_phase_simulator.eos.fitted_kij import FittedGasInteractions
from pvt_phase_simulator.eos.flash import TwoPhaseFlashResult, calculate_two_phase_flash
from pvt_phase_simulator.eos.mixing_rules import (
    CARBON_DIOXIDE_MINIMUM_TEMPERATURE_K,
    BinaryInteractionInput,
)
from pvt_phase_simulator.eos.phase_envelope import (
    PhaseEnvelopePoint,
    PhaseEnvelopeResult,
)
from pvt_phase_simulator.eos.phase_stability import STABILITY_TRIVIAL_TRIALS_ONLY
from pvt_phase_simulator.experimental_validation import COMPONENT_OBJECTS
from pvt_phase_simulator.fluid_models import (
    CARBON_DIOXIDE,
    ETHANE,
    HYDROGEN_SULFIDE,
    METHANE,
    NITROGEN,
    PROPANE,
    FluidMixture,
    MixtureComponent,
)
from pvt_phase_simulator.plotting import (
    ValidationPlotRecord,
    load_validation_plot_records,
)
from pvt_phase_simulator_ui.units import (
    PressureUnit,
    TemperatureUnit,
    pressure_from_pa,
    pressure_to_pa,
    temperature_from_k,
    temperature_to_k,
)

COMPONENTS: Final = (METHANE, ETHANE, PROPANE)
COMPONENT_NAMES: Final = tuple(component.name for component in COMPONENTS)
#: Optional components. A case without them is exactly the three-component case:
#: same mixture, files and exports. They join only with a positive amount.
BUTANES: Final = (COMPONENT_OBJECTS["isobutane"], COMPONENT_OBJECTS["n_butane"])
#: Optional gases, after the butanes. A case without them is exactly the case
#: without gases. Their pairs take a kij fitted to measurements, or the predicted
#: PPR78 kij(T) where no fitted value was better.
GASES: Final = (CARBON_DIOXIDE, NITROGEN, HYDROGEN_SULFIDE)
ALL_COMPONENTS: Final = COMPONENTS + BUTANES + GASES
ALL_COMPONENT_NAMES: Final = tuple(component.name for component in ALL_COMPONENTS)
#: What a user of the butanes is told; tests/test_app_butanes.py checks the
#: numbers against the validation record.
BUTANE_NOTE: Final = (
    "Butanes are less accurate here. Against measured methane + butane data, "
    "bubble pressures are off by 3.4 % (isobutane) and 3.6 % (n-butane) on "
    "average, compared with about 1.0 % for ethane and propane. None of the 36 "
    "measured dew points has a single dew pressure in this model. Mixtures of a "
    "butane with ethane or propane have not been compared with data."
)
#: What a user of the gases is told; tests/test_app_gases.py checks the numbers
#: against docs/investigations/fitted_kij_study.md.
GAS_NOTE: Final = (
    "Of the 18 pairs with CO2, N2 or H2S, 8 use a kij fitted to measurements, where "
    "that was better on data left out of the fit; the other 10 use a predicted kij "
    "(PPR78). Hydrocarbon pairs keep kij = 0. Tested on 1521 measured two-component "
    "bubble pressures, each with its own paper left out of the fit, the error is "
    "4.5 % on average (median 2.4 %); on 234 three-component states it is 4.0 %. "
    "19 of the 1521 states have no converged bubble pressure here, nearly all "
    "because the critical point of the model comes first, and are not in these "
    "averages. The weakest case "
    "is N2 + propane below 200 K (20 %). Mixtures with CO2 are refused below "
    "216.6 K, where solid CO2 can form."
)
CARBON_DIOXIDE_INDEX: Final = len(COMPONENTS) + len(BUTANES)
COMPOSITION_TOTAL_MOL_PERCENT: Final = 100.0
COMPOSITION_TOLERANCE_MOL_PERCENT: Final = 1.0e-8

#: The application's supported input range, checked before any engine call.
#: Outside it the engine raises instead of returning a status (below about 1 K
#: and above about 1e12 Pa), and the phase-envelope action, which cold-starts
#: 30 K below the operating temperature, needs more than 30 K. The range is an
#: input limit, not a validated applicability range (that is the Module 17
#: record, shown on the Validation page).
MINIMUM_TEMPERATURE_K: Final = 50.0
MAXIMUM_TEMPERATURE_K: Final = 1000.0
MINIMUM_PRESSURE_PA: Final = 1.0
MAXIMUM_PRESSURE_PA: Final = 1.0e9

#: Binary pairs, as component indices, in the order the kij inputs use.
KIJ_PAIRS: Final = ((0, 1), (0, 2), (1, 2))
KIJ_PAIR_LABELS: Final = ("C1–C2", "C1–C3", "C2–C3")
KIJ_MINIMUM: Final = -0.10
KIJ_MAXIMUM: Final = 0.20
KIJ_STEP: Final = 0.001
ZERO_KIJ: Final = (0.0, 0.0, 0.0)
#: Session keys of the three kij inputs, in ``KIJ_PAIRS`` order.
KIJ_KEYS: Final = ("kij_c1_c2", "kij_c1_c3", "kij_c2_c3")
#: Fitted values quoted to users; tests/test_app_kij_input.py checks them
#: against docs/investigations/kij_study_fit.json.
KIJ_FITTED_C1_C2: Final = 0.0
KIJ_FITTED_C1_C3: Final = 0.0021
KIJ_HELP: Final = (
    "Optional. kij = 0 is the default and the validation reference. Fits to "
    "bubble pressures from one source, May et al. (2015), in "
    "docs/investigations/kij_study.md: C1–C2 0 (no gain over kij = 0) and "
    f"C1–C3 {KIJ_FITTED_C1_C3:+.4f}. A non-zero kij is a fitted, non-predictive "
    "choice, not part of the validated model. A pair whose component is absent "
    "from the mixture has no effect."
)


def pairs_present(fractions: Sequence[float]) -> tuple[bool, bool, bool]:
    """Whether both components of each kij pair have a positive amount."""

    return (
        fractions[0] > 0.0 and fractions[1] > 0.0,
        fractions[0] > 0.0 and fractions[2] > 0.0,
        fractions[1] > 0.0 and fractions[2] > 0.0,
    )


def effective_kij(
    fractions: Sequence[float], kij: Sequence[float]
) -> tuple[float, float, float]:
    """kij with every pair absent from the mixture set to 0."""

    present = pairs_present(fractions)
    return (
        kij[0] if present[0] else 0.0,
        kij[1] if present[1] else 0.0,
        kij[2] if present[2] else 0.0,
    )


GAS_PAIRS_ASSUMPTION: Final = "gas pairs: fitted kij, or predicted PPR78 kij(T)"


def uses_user_kij(fractions: Sequence[float], kij: Sequence[float]) -> bool:
    """Whether a user-supplied kij reaches the engine (the gas pairs' are not)."""

    return any(value != 0.0 for value in effective_kij(fractions, kij))


def binary_interaction_assumption(
    fractions: Sequence[float], kij: Sequence[float]
) -> str:
    """``kij = 0``, or the user-supplied value of every pair in the mixture."""

    used = effective_kij(fractions, kij)
    if not any(value != 0.0 for value in used):
        if len(fractions) > CARBON_DIOXIDE_INDEX:
            return f"kij = 0 for hydrocarbon pairs; {GAS_PAIRS_ASSUMPTION}"
        return "kij = 0"
    present = pairs_present(fractions)
    text = ", ".join(
        f"{label} = {value:+g}"
        for label, value, here in zip(KIJ_PAIR_LABELS, used, present, strict=True)
        if here
    )
    if any(fractions[len(COMPONENTS) : CARBON_DIOXIDE_INDEX]):
        text += ", butane pairs = 0"
    if len(fractions) > CARBON_DIOXIDE_INDEX:
        text += f"; {GAS_PAIRS_ASSUMPTION}"
    return f"user-supplied kij: {text}"


def mixture_component_indices(fractions: Sequence[float]) -> tuple[int, ...]:
    """Which of ``ALL_COMPONENTS`` the engine's mixture holds, in order.

    Without a gas: every listed component, zero amounts included, exactly as
    before the gases were added. With a gas: only components with an amount.
    An absent component changes no result, but the engine checks the kij table
    for every pair of listed components, so listing all eight made a
    CO2 + methane solve about ten times slower.
    """

    if len(fractions) <= CARBON_DIOXIDE_INDEX:
        return tuple(range(len(fractions)))
    return tuple(index for index, value in enumerate(fractions) if value > 0.0)


class InputValidationError(ValueError):
    """One or more scientific UI inputs are invalid."""


@dataclass(frozen=True, slots=True)
class ScientificInputs:
    """Validated, converted scientific input supplied to production APIs."""

    #: Methane, ethane and propane; then both butanes if a butane or a gas is
    #: present; then CO2, N2 and H2S if any gas is present.
    composition_mol_percent: tuple[float, ...]
    mole_fractions: tuple[float, ...]
    temperature_k: float
    pressure_pa: float
    #: User-supplied kij for C1–C2, C1–C3 and C2–C3; zero is the engine default.
    kij: tuple[float, float, float] = ZERO_KIJ

    @property
    def component_indices(self) -> tuple[int, ...]:
        """Positions, in the composition, of the engine mixture's components."""

        return mixture_component_indices(self.mole_fractions)

    @property
    def component_names(self) -> tuple[str, ...]:
        """Names of the engine mixture's components, in the order of results."""

        return tuple(ALL_COMPONENT_NAMES[index] for index in self.component_indices)

    @property
    def uses_butanes(self) -> bool:
        return any(self.mole_fractions[len(COMPONENTS) : CARBON_DIOXIDE_INDEX])

    @property
    def uses_gases(self) -> bool:
        return len(self.mole_fractions) > CARBON_DIOXIDE_INDEX

    @property
    def pairs_present(self) -> tuple[bool, bool, bool]:
        """Whether both components of each kij pair are in the mixture."""

        return pairs_present(self.mole_fractions)

    @property
    def effective_kij(self) -> tuple[float, float, float]:
        """The kij that reach the engine: pairs absent from the mixture are 0."""

        return effective_kij(self.mole_fractions, self.kij)

    @property
    def uses_kij(self) -> bool:
        return any(value != 0.0 for value in self.effective_kij)

    def binary_interactions(self) -> BinaryInteractionInput | None:
        """What the engine is given for kij.

        ``None`` (the engine default, kij = 0) when no kij is set and no gas is
        present; a symmetric mapping of the user's kij; or, with a gas, the
        fitted or predicted kij(T) of every gas pair plus the user's
        hydrocarbon kij.
        """

        if self.uses_gases:
            return FittedGasInteractions.for_mixture(
                self.mixture(),
                tuple(
                    (COMPONENT_NAMES[i], COMPONENT_NAMES[j], value)
                    for (i, j), value, present in zip(
                        KIJ_PAIRS, self.effective_kij, self.pairs_present, strict=True
                    )
                    if present and value != 0.0
                ),
            )
        if not self.uses_kij:
            return None
        mapping: dict[tuple[str, str], float] = {}
        for (i, j), value, present in zip(
            KIJ_PAIRS, self.effective_kij, self.pairs_present, strict=True
        ):
            if present:
                mapping[(COMPONENT_NAMES[i], COMPONENT_NAMES[j])] = value
                mapping[(COMPONENT_NAMES[j], COMPONENT_NAMES[i])] = value
        return mapping

    @property
    def minimum_model_temperature_k(self) -> float:
        """Lowest temperature the engine calculates this mixture at (0 if none)."""

        if self.uses_gases and self.mole_fractions[CARBON_DIOXIDE_INDEX] > 0.0:
            return CARBON_DIOXIDE_MINIMUM_TEMPERATURE_K
        return 0.0

    @property
    def binary_interaction_assumption(self) -> str:
        """The kij actually used, as stated in results, exports and reports."""

        return binary_interaction_assumption(self.mole_fractions, self.kij)

    @property
    def model_metadata(self) -> str:
        """Figure metadata; unchanged (``kij=0``) when no kij is set."""

        if not self.uses_kij and not self.uses_gases:
            return "Peng-Robinson EOS; kij=0"
        return f"Peng-Robinson EOS; {self.binary_interaction_assumption}"

    @property
    def pressure_mpa(self) -> float:
        """Compatibility presentation of the canonical pressure in MPa."""

        return pressure_from_pa(self.pressure_pa, PressureUnit.MPA)

    @property
    def signature(
        self,
    ) -> tuple[tuple[float, ...], float, float, tuple[float, float, float]]:
        return self.mole_fractions, self.temperature_k, self.pressure_pa, self.kij

    def mixture(self) -> FluidMixture:
        return FluidMixture(
            tuple(
                MixtureComponent(ALL_COMPONENTS[index], self.mole_fractions[index])
                for index in self.component_indices
            )
        )


def composition_total(values: Sequence[float]) -> float:
    """Return the floating-point sum displayed at the input boundary."""

    numeric = tuple(float(value) for value in values)
    try:
        return fsum(numeric)
    except (OverflowError, ValueError):
        # Display invalid extreme inputs without allowing fsum's strict overflow
        # handling to escape the ordinary validation path.
        return sum(numeric)


def _temperature_bounds(unit: TemperatureUnit | str) -> str:
    """The supported temperature range in kelvin and, if different, ``unit``."""

    kelvin = f"{MINIMUM_TEMPERATURE_K:g} K and {MAXIMUM_TEMPERATURE_K:g} K"
    try:
        selected = TemperatureUnit(unit)
    except ValueError:
        return kelvin
    if selected is TemperatureUnit.KELVIN:
        return kelvin
    low = temperature_from_k(MINIMUM_TEMPERATURE_K, selected)
    high = temperature_from_k(MAXIMUM_TEMPERATURE_K, selected)
    return f"{kelvin} ({low:g} {selected.value} to {high:g} {selected.value})"


def _pressure_bounds(unit: PressureUnit | str) -> str:
    """The supported pressure range in pascal and, if different, ``unit``."""

    pascal = f"{MINIMUM_PRESSURE_PA:g} Pa and {MAXIMUM_PRESSURE_PA:g} Pa"
    try:
        selected = PressureUnit(unit)
    except ValueError:
        return pascal
    if selected is PressureUnit.PA:
        return pascal
    low = pressure_from_pa(MINIMUM_PRESSURE_PA, selected)
    high = pressure_from_pa(MAXIMUM_PRESSURE_PA, selected)
    return f"{pascal} ({low:g} {selected.value} to {high:g} {selected.value})"


def validate_scientific_inputs(
    composition_mol_percent: Sequence[float],
    temperature: float,
    pressure: float,
    *,
    temperature_unit: TemperatureUnit | str = TemperatureUnit.KELVIN,
    pressure_unit: PressureUnit | str = PressureUnit.MPA,
    kij: Sequence[float] = ZERO_KIJ,
    supported_range: bool = False,
) -> ScientificInputs:
    """Validate and convert user-facing values to the engine's K/Pa contract.

    ``supported_range`` also enforces the application's supported input range.
    Every place a user's values enter the app (the form, sweeps and case files)
    sets it; library callers that only build a mixture need not.
    """

    if len(composition_mol_percent) not in (
        len(COMPONENTS),
        CARBON_DIOXIDE_INDEX,
        len(ALL_COMPONENTS),
    ):
        raise InputValidationError("Exactly Methane, Ethane, and Propane are required.")
    values = tuple(float(value) for value in composition_mol_percent)
    if not all(isfinite(value) for value in values):
        raise InputValidationError("Composition values must be finite.")
    if any(value < 0.0 for value in values):
        raise InputValidationError("Composition values cannot be negative.")
    if any(value > COMPOSITION_TOTAL_MOL_PERCENT for value in values):
        raise InputValidationError("Each composition value must not exceed 100 mol %.")
    total = composition_total(values)
    if total <= 0.0:
        raise InputValidationError(
            "Composition total must be greater than zero. Enter a positive mol % "
            "for at least one component."
        )
    if abs(total - COMPOSITION_TOTAL_MOL_PERCENT) > COMPOSITION_TOLERANCE_MOL_PERCENT:
        raise InputValidationError(
            "Composition must total 100 mol %. Values are not automatically normalized."
        )
    try:
        temperature_k = temperature_to_k(temperature, temperature_unit)
        pressure_pa = pressure_to_pa(pressure, pressure_unit)
    except ValueError as error:
        raise InputValidationError(str(error)) from error
    if temperature_k <= 0.0:
        raise InputValidationError("Temperature must be above absolute zero.")
    if pressure_pa <= 0.0:
        raise InputValidationError("Pressure must be positive.")
    if supported_range and not (
        MINIMUM_TEMPERATURE_K <= temperature_k <= MAXIMUM_TEMPERATURE_K
    ):
        raise InputValidationError(
            "Temperature must be between "
            f"{_temperature_bounds(temperature_unit)}, the application's "
            "supported input range."
        )
    if (
        supported_range
        and not MINIMUM_PRESSURE_PA <= pressure_pa <= MAXIMUM_PRESSURE_PA
    ):
        raise InputValidationError(
            f"Pressure must be between {_pressure_bounds(pressure_unit)}, the "
            "application's supported input range."
        )
    if len(kij) != len(KIJ_PAIRS):
        raise InputValidationError("Exactly three kij values are required.")
    interaction = tuple(float(value) for value in kij)
    for label, value in zip(KIJ_PAIR_LABELS, interaction, strict=True):
        if not isfinite(value) or not KIJ_MINIMUM <= value <= KIJ_MAXIMUM:
            raise InputValidationError(
                f"kij {label} must be between {KIJ_MINIMUM:.2f} and {KIJ_MAXIMUM:.2f}."
            )
    if not any(values[CARBON_DIOXIDE_INDEX:]):
        values = values[:CARBON_DIOXIDE_INDEX]
    if not any(values[len(COMPONENTS) :]):
        values = values[: len(COMPONENTS)]
    if (
        len(values) > CARBON_DIOXIDE_INDEX
        and values[CARBON_DIOXIDE_INDEX] > 0.0
        and temperature_k < CARBON_DIOXIDE_MINIMUM_TEMPERATURE_K
    ):
        raise InputValidationError(
            "Mixtures containing CO2 need a temperature of at least "
            f"{CARBON_DIOXIDE_MINIMUM_TEMPERATURE_K:g} K: below it solid CO2 can "
            "form, and this model has no solid phase."
        )
    fractions = tuple(value / 100.0 for value in values)
    return ScientificInputs(
        values,
        fractions,
        temperature_k,
        pressure_pa,
        (interaction[0], interaction[1], interaction[2])
        if any(interaction)
        else ZERO_KIJ,
    )


FlashCallable = Callable[..., TwoPhaseFlashResult]


def run_validated_flash(
    composition_mol_percent: Sequence[float],
    temperature: float,
    pressure: float,
    *,
    temperature_unit: TemperatureUnit | str = TemperatureUnit.KELVIN,
    pressure_unit: PressureUnit | str = PressureUnit.MPA,
    flash_api: FlashCallable = calculate_two_phase_flash,
) -> tuple[ScientificInputs, TwoPhaseFlashResult]:
    inputs = validate_scientific_inputs(
        composition_mol_percent,
        temperature,
        pressure,
        temperature_unit=temperature_unit,
        pressure_unit=pressure_unit,
    )
    interactions = inputs.binary_interactions()
    if interactions is None:
        result = flash_api(inputs.mixture(), inputs.temperature_k, inputs.pressure_pa)
    else:
        # A gas case must never be calculated silently with kij = 0.
        result = flash_api(
            inputs.mixture(),
            inputs.temperature_k,
            inputs.pressure_pa,
            binary_interactions=interactions,
        )
    return inputs, result


@dataclass(frozen=True, slots=True)
class FlashView:
    phase_state: object
    convergence_status: object
    temperature_k: float
    pressure_pa: float
    vapor_fraction: float | None
    liquid_fraction: float | None
    liquid_composition: tuple[float, ...] | None
    vapor_composition: tuple[float, ...] | None
    liquid_z: float | None
    vapor_z: float | None
    single_phase_z: float | None
    final_k_values: tuple[float, ...] | None
    equilibrium_residuals: tuple[float | None, ...]
    material_balance_residuals: tuple[float, ...]
    iteration_count: int
    failure_reason: str | None


def adapt_flash_result(result: TwoPhaseFlashResult) -> FlashView:
    """Select public result fields without reclassification or gap filling."""

    liquid = result.liquid_phase
    vapor = result.vapor_phase
    return FlashView(
        result.phase_state,
        result.convergence_status,
        result.temperature_k,
        result.pressure_pa,
        result.vapor_fraction,
        result.liquid_fraction,
        None if liquid is None else liquid.composition,
        None if vapor is None else vapor.composition,
        None if liquid is None else liquid.selected_compressibility_factor,
        None if vapor is None else vapor.selected_compressibility_factor,
        result.single_phase_root,
        result.final_k_values,
        result.equilibrium_residuals,
        result.material_balance_residuals,
        len(result.iteration_history),
        result.failure_reason,
    )


TRIVIAL_TRIALS_NOTE: Final = (
    "Stable here means no instability was found: both stability trials "
    "returned the feed itself. That is normal for a clear single phase. Near a "
    "critical point, check this state against the phase envelope."
)


def stability_verdict_note(result: TwoPhaseFlashResult) -> str | None:
    """A plain note when a stable verdict rests only on trivial trials (P12 b)."""

    codes = {item.code for item in result.phase_stability.verdict_diagnostics}
    return TRIVIAL_TRIALS_NOTE if STABILITY_TRIVIAL_TRIALS_ONLY in codes else None


def flash_presentation_kind(
    result: TwoPhaseFlashResult,
) -> Literal["success", "information", "error"]:
    """Map public result semantics to UI styling without reclassifying science."""

    view = adapt_flash_result(result)
    phase_state = getattr(view.phase_state, "value", view.phase_state)
    convergence = getattr(view.convergence_status, "value", view.convergence_status)
    stability = getattr(
        result.phase_stability.status, "value", result.phase_stability.status
    )
    if convergence == "converged":
        return "success"
    if (
        phase_state == "single_phase"
        and convergence == "not_attempted"
        and stability == "stable"
        and view.single_phase_z is not None
    ):
        return "information"
    return "error"


@dataclass(frozen=True, slots=True)
class CriticalView:
    status: CriticalPointStatus
    certified: bool
    temperature_k: float | None
    pressure_pa: float | None
    lambda_min: float | None
    cubic_coefficient: float | None
    scaled_residual_norm: float | None
    critical_direction: tuple[float, ...] | None
    iterations: int
    termination_reason: str
    jacobian_condition_history: tuple[float, ...]


def adapt_critical_result(result: MixtureCriticalPointResult) -> CriticalView:
    """Expose Tc and Pc only for an exactly converged production result."""

    certified = result.status is CriticalPointStatus.CONVERGED
    return CriticalView(
        result.status,
        certified,
        result.temperature_k if certified else None,
        result.pressure_pa if certified else None,
        result.lambda_min if certified else None,
        result.cubic_coefficient if certified else None,
        result.scaled_residual_norm if certified else None,
        result.critical_direction if certified else None,
        result.iterations,
        result.termination_reason,
        result.jacobian_condition_history,
    )


def _converged_pressures_at_temperature(
    result: PhaseEnvelopeResult, temperature_k: float
) -> tuple[float | None, float | None]:
    def interpolate(points: Sequence[PhaseEnvelopePoint]) -> float | None:
        accepted = sorted(
            (
                (float(point.temperature_k), float(point.pressure_pa))
                for point in points
                if str(point.status) == "converged"
            ),
            key=lambda pair: pair[0],
        )
        for left, right in zip(accepted, accepted[1:], strict=False):
            if left[0] <= temperature_k <= right[0] and right[0] != left[0]:
                weight = (temperature_k - left[0]) / (right[0] - left[0])
                return left[1] + weight * (right[1] - left[1])
        for point_temperature, point_pressure in accepted:
            if point_temperature == temperature_k:
                return point_pressure
        return None

    return (
        interpolate(result.bubble_branch.points),
        interpolate(result.dew_branch.points),
    )


def location_relative_to_envelope(
    result: PhaseEnvelopeResult | None, temperature_k: float, pressure_pa: float
) -> str:
    if result is None:
        return "Unavailable until a phase envelope has been calculated."
    bubble, dew = _converged_pressures_at_temperature(result, temperature_k)
    if bubble is None and dew is None:
        return (
            "No interpolated branch is available at this temperature. "
            f"Bubble branch: {result.bubble_branch.termination_message} "
            f"Dew branch: {result.dew_branch.termination_message}"
        )
    if bubble is None:
        assert dew is not None
        relationship = _relationship_to_branch(pressure_pa, dew, "dew")
        return (
            f"{relationship} Bubble branch unavailable: "
            f"{result.bubble_branch.termination_message}"
        )
    if dew is None:
        relationship = _relationship_to_branch(pressure_pa, bubble, "bubble")
        return (
            f"{relationship} Dew branch unavailable: "
            f"{result.dew_branch.termination_message}"
        )
    lower, upper = sorted((bubble, dew))
    if lower <= pressure_pa <= upper:
        return "Inside the interpolated two-phase envelope."
    if pressure_pa < lower:
        return "Below both interpolated saturation branches."
    return "Above both interpolated saturation branches."


def _relationship_to_branch(
    pressure_pa: float, branch_pressure_pa: float, branch_name: str
) -> str:
    if pressure_pa < branch_pressure_pa:
        return f"Below the interpolated {branch_name} branch."
    if pressure_pa > branch_pressure_pa:
        return f"Above the interpolated {branch_name} branch."
    return f"On the interpolated {branch_name} branch."


def validation_pressure_error_summary(
    records: Sequence[ValidationPlotRecord], direction: str
) -> tuple[int, int, float | None, float | None]:
    """Summarize only pressure-error values present in Module 17 records."""

    if direction not in {"bubble", "dew"}:
        raise ValueError("direction must be 'bubble' or 'dew'")
    values = tuple(
        abs(float(value))
        for record in records
        if (value := getattr(record, f"{direction}_pressure_relative_error"))
        is not None
    )
    if not values:
        return len(records), 0, None, None
    return len(records), len(values), median(values) * 100.0, max(values) * 100.0


def validation_error_by_system(
    records: Sequence[ValidationPlotRecord], direction: str
) -> tuple[tuple[str, int, int, float | None, float | None, float | None], ...]:
    """Per system: id, states, converged, AARD, bias and worst error in percent.

    Errors are over converged states only; a system with none has no error, not
    a zero one.
    """

    if direction not in {"bubble", "dew"}:
        raise ValueError("direction must be 'bubble' or 'dew'")
    rows: list[tuple[str, int, int, float | None, float | None, float | None]] = []
    for system in dict.fromkeys(record.system_id for record in records):
        chosen = [record for record in records if record.system_id == system]
        errors = [
            100.0 * float(value)
            for record in chosen
            if (value := getattr(record, f"{direction}_pressure_relative_error"))
            is not None
        ]
        if not errors:
            rows.append((system, len(chosen), 0, None, None, None))
            continue
        sizes = [abs(error) for error in errors]
        rows.append(
            (
                system,
                len(chosen),
                len(errors),
                sum(sizes) / len(sizes),
                sum(errors) / len(errors),
                max(sizes),
            )
        )
    return tuple(rows)


def status_text(value: object) -> str:
    raw = value.value if hasattr(value, "value") else str(value)
    return str(raw).replace("_", " ").capitalize()


def load_module17_records(repository_root: Path) -> tuple[ValidationPlotRecord, ...]:
    return load_validation_plot_records(
        repository_root / "docs" / "validation" / "module17_vle_validation.csv"
    )


def relative_pressure_error_percent(
    predicted_pa: float, experimental_pa: float
) -> float:
    predicted = float(predicted_pa)
    experimental = float(experimental_pa)
    if not all(isfinite(value) for value in (predicted, experimental)):
        raise ValueError("pressures must be finite")
    if experimental <= 0.0:
        raise ValueError("experimental pressure must be positive")
    return 100.0 * (predicted - experimental) / experimental
