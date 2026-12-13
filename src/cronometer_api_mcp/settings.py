"""Verified account settings exposed by Cronometer's mobile API."""

import logging
import math
import re
import unicodedata
from collections.abc import Callable
from datetime import date
from typing import Annotated, Any, Literal, TypedDict

import httpx
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from .client import (
    FIXED_TARGET_PREFS,
    MACRO_MODES,
    NUTRIENT_IDS,
    SODIUM_ID,
    TARGET_ROW_IDS,
    CronometerClient,
    CronometerError,
)
from .macro import MACRO_SPLIT_PREFS, validate_macro_split

logger = logging.getLogger(__name__)

Nonnegative = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]
NativeRate = Annotated[float, Field(strict=True, ge=-2, le=2, allow_inf_nan=False)]
CarbMode = Literal["total_carbs", "net_carbs"]
MacroMode = Literal["fixed_targets", "macro_ratios", "keto_calculator"]
WeightMode = Literal["maintain", "gain", "lose"]
BaselineActivity = Literal[
    "no_activity", "sedentary", "lightly_active", "moderately_active", "very_active"
]
ACTIVITY_MULTIPLIERS = {
    "no_activity": 0.0,
    "sedentary": 0.2,
    "lightly_active": 0.375,
    "moderately_active": 0.5,
    "very_active": 0.9,
}


class SettingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NutrientChange(SettingsInput):
    nutrient: str | StrictInt | None = None
    nutrient_id: StrictInt | None = None
    min: Nonnegative | None = None
    max: Nonnegative | None = None
    unit: str | None = None
    visible: StrictBool | None = None
    reset: StrictBool = False


class EnergyChange(SettingsInput):
    energy_target_kcal: Nonnegative | None = None
    custom_bmr_kcal: Nonnegative | None = None
    baseline_activity_level: BaselineActivity | None = None
    weekly_weight_change_native: NativeRate | None = None
    include_exercise_energy: StrictBool | None = None
    include_tracker_activity: StrictBool | None = None
    fixed_energy_target_enabled: StrictBool | None = None


class WeightChange(SettingsInput):
    target_body_weight: Nonnegative | None = None
    target_weight_unit: Literal["kg", "lb"] | None = None
    weekly_weight_change_native: NativeRate | None = None
    weekly_weight_change_kg: (
        Annotated[float, Field(strict=True, allow_inf_nan=False)] | None
    ) = None
    mode: WeightMode | None = None


class NutrientTarget(BaseModel):
    id: int
    name: str | None
    category: str | None
    unit: str | None
    min: float | None
    max: float | None
    default_target: float | None
    default_source: Literal["catalog_rdi"] | None
    custom: bool | None
    visible: bool | None
    vis: bool | None  # Retain the field used by the original target reader.
    trackable: bool | None
    has_target_row: bool


class NutrientTargets(BaseModel):
    status: Literal["success", "error"] = "success"
    targets: list[NutrientTarget] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class EnergyConfiguration(TypedDict):
    custom_energy_target_kcal: float | None
    custom_energy_target_max_kcal: float | None
    bmr_method: str | None
    custom_bmr_kcal: float | None
    baseline_activity_multiplier: float | None
    baseline_activity_level: BaselineActivity | None
    target_body_weight: float | None
    target_body_weight_unit: str | None
    target_body_weight_kg: float | None
    weekly_weight_change_native: float | None
    weekly_weight_change_native_unit: Literal["lb/week"]
    weight_goal_mode_from_rate: WeightMode | None
    include_exercise_energy: bool | None
    include_tracker_activity: bool | None
    garmin_activity_import_enabled: bool | None
    include_baseline_activity_burn: bool | None
    fixed_energy_target_enabled: bool | None
    macro_mode: MacroMode | None
    macro_mode_native: str | int | None
    carb_tracking: CarbMode | None
    macro_scheduler_enabled: bool | None


class EnergyCalculation(TypedDict):
    date: str | None
    effective_target_kcal: float | None
    bmr_kcal: float | None
    active_template_id: str | int | None
    active_macro_mode_native: str | int | None
    breakdown_kcal: dict[str, float | None]


class WeightConfiguration(TypedDict):
    display_weight_unit: str | None
    target_body_weight: float | None
    target_body_weight_unit: str | None
    target_body_weight_kg: float | None
    weekly_weight_change_native: float | None
    weekly_weight_change_native_unit: Literal["lb/week"]
    weekly_weight_change_kg: float | None
    weight_goal_mode_from_rate: WeightMode | None


class WeightCalculation(TypedDict):
    current_recorded_weight_native: float | None
    current_recorded_weight_native_unit: str | None
    current_recorded_weight_kg: float | None
    current_recorded_weight_display: float | None
    current_recorded_weight_display_unit: str | None
    measurement_date: str | None
    reported_daily_surplus_kcal: float | None
    estimated_daily_goal_adjustment_kcal: float | None


class Failure(BaseModel):
    field: str
    message: str


class SettingsResult(BaseModel):
    status: Literal[
        "success",
        "confirmation_required",
        "invalid",
        "unsupported",
        "error",
        "partial_failure",
    ]
    previous: dict[str, Any] | None = None
    requested: dict[str, Any]
    persisted: dict[str, Any] | None = None
    verification: Literal[
        "not_attempted", "verified", "restored", "mismatch", "unknown"
    ] = "not_attempted"
    warnings: list[str] = Field(default_factory=list)
    unsupported_fields: dict[str, str] = Field(default_factory=dict)
    partial_failures: list[Failure] = Field(default_factory=list)
    calculated: EnergyCalculation | None = None
    macro_mode: str | None = None


class SettingsRead[Configuration, Calculation](BaseModel):
    status: Literal["success", "error"] = "success"
    configured: Configuration | None = None
    calculated: Calculation | None = None
    unsupported_fields: dict[str, str] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


EnergySettings = SettingsRead[EnergyConfiguration, EnergyCalculation]
WeightSettings = SettingsRead[WeightConfiguration, WeightCalculation]


class InvalidSettings(ValueError):
    pass


class UnsupportedSettings(ValueError):
    def __init__(self, fields: dict[str, str]):
        self.fields = fields


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except TypeError, ValueError, OverflowError:
        return None
    return result if math.isfinite(result) else None


def _flag(value: Any) -> bool | None:
    return {"true": True, "false": False}.get(str(value).lower())


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", unicodedata.normalize("NFKC", value).casefold())


ALIASES = {
    "totalcarb": "carbs",
    "totalcarbs": "carbs",
    "totalcarbohydrates": "carbs",
    "netcarbohydrates": "netcarbs",
    "dietaryfiber": "fiber",
    "saturatedfat": "saturated",
    "monounsaturatedfat": "monounsaturated",
    "polyunsaturatedfat": "polyunsaturated",
    "transfat": "transfats",
    "sugar": "sugars",
}
MASS_IN_GRAMS = {"kg": 1000, "g": 1, "mg": 0.001, "ug": 0.000001}
UNIT_ALIASES = {"mcg": "ug", "μg": "ug", "i.u.": "iu"}
KG_PER_POUND = 0.45359237
WEIGHT_UNIT_KG = {"kg": 1.0, "lb": KG_PER_POUND, "st": 14 * KG_PER_POUND}
DISPLAY_WEIGHT_UNITS = {
    "kilograms": "kg",
    "pounds": "lb",
    "stone": "st",
    "stones": "st",
}
# Verified units for the Weight metric (metricId=1), not for other metrics.
WEIGHT_HISTORY_UNITS = {1: "kg", 2: "lb"}


def _convert_bound(
    value: float | None, source: str | None, target: str
) -> float | None:
    if source is None:
        return value
    source, target = (
        UNIT_ALIASES.get(unit, unit)
        for unit in (
            unicodedata.normalize("NFKC", u).strip().lower() for u in (source, target)
        )
    )
    if source == target:
        return value
    if source not in MASS_IN_GRAMS or target not in MASS_IN_GRAMS:
        raise InvalidSettings(
            "The supplied unit does not match the nutrient's Cronometer unit."
        )
    if value is None:
        return None
    converted = value * MASS_IN_GRAMS[source] / MASS_IN_GRAMS[target]
    if not math.isfinite(converted):
        raise InvalidSettings("Converted nutrient bound is out of range.")
    # Remove floating point noise from decimal unit factors before readback.
    return float(f"{converted:.15g}")


def _target_state(row: dict) -> dict:
    return {
        "min": _number(row.get("min")),
        "max": _number(row.get("max")),
        "visible": _flag(row.get("vis")),
        "custom": _flag(row.get("custom")),
    }


def _pref_value(value: Any) -> Any:
    """Canonical representation for comparing readback across JSON encodings."""
    flag = _flag(value)
    if flag is not None:
        return flag
    numeric = _number(value)
    return numeric if numeric is not None else value


def _weight_mode(rate: float | None) -> WeightMode | None:
    if rate is None:
        return None
    if rate == 0:
        return "maintain"
    return "gain" if rate > 0 else "lose"


def _weight_goal_preferences(prefs: dict) -> dict:
    unit = DISPLAY_WEIGHT_UNITS.get(str(prefs.get("weightUnit")).lower())
    target_native = _number(prefs.get("wg"))
    target_kg = _number(prefs.get("wgkg"))
    rate = _number(prefs.get("weightGoal"))
    return {
        "target_body_weight": target_native
        if target_native and target_native > 0
        else None,
        "target_body_weight_unit": unit,
        "target_body_weight_kg": target_kg if target_kg and target_kg > 0 else None,
        "weekly_weight_change_native": rate,
        "weekly_weight_change_native_unit": "lb/week",
        "weight_goal_mode_from_rate": _weight_mode(rate),
    }


def _measurement_date(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def _recorded_weight(
    profile: dict, prefs: dict
) -> tuple[float | None, str | None, str | None]:
    measured_on = _measurement_date(profile.get("weightDate"))
    profile_kg = _number(prefs.get("weightInKG", profile.get("weightInKG")))
    history = profile.get("weightHistory") or {}
    unit = (
        WEIGHT_HISTORY_UNITS.get(history.get("unitId"))
        if history.get("metricId") == 1
        else None
    )
    if unit is not None:
        dated = []
        for record in history.get("data") or []:
            day = _measurement_date(record.get("day"))
            value = _number(record.get("value"))
            if day is not None and value is not None and value > 0:
                dated.append((day, value))
        if dated:
            day, value = max(dated, key=lambda item: item[0])
            if profile_kg is None or measured_on is None or day > measured_on:
                return value, unit, day
    if measured_on is not None and profile_kg is not None and profile_kg > 0:
        return profile_kg, "kg", measured_on
    return None, None, None


ENERGY_UNSUPPORTED = {
    "energy_target_kcal": (
        "Cronometer supports Custom Energy Target in its app. The mobile API write and "
        "activation semantics have not been verified. This tool will not change your "
        "weekly weight goal to approximate a fixed calorie target."
    ),
    "fixed_energy_target_enabled": "The fixed/dynamic mode preference has not been verified.",
    "custom_bmr_kcal": "No verified mobile API preference for custom BMR.",
    "include_tracker_activity": "The Garmin import preference is not a general tracker-energy inclusion switch.",
}
# Confirmed by the mobile profile implementation: wg mirrors the selected
# display unit, wgkg is canonical kilograms, and weightGoal stores lb/week.
NATIVE_RATE_NOTE = (
    "Cronometer stores the weekly rate in lb/week regardless of display units."
)


class TargetSettings:
    def __init__(
        self, client: CronometerClient, checkpoint: Callable[[], None] | None = None
    ):
        self.client = client
        self.checkpoint = checkpoint or (lambda: None)

    def nutrient_targets(self) -> NutrientTargets:
        rows = self.client.get_target_rows()
        self.checkpoint()
        definitions = self.client.get_nutrient_definitions()
        targets = []
        for nutrient_id in dict.fromkeys([*definitions, *rows]):
            definition = definitions.get(nutrient_id, {})
            row = _target_state(rows.get(nutrient_id, {}))
            default = _number(definition.get("rdi"))
            targets.append(
                NutrientTarget(
                    id=nutrient_id,
                    name=definition.get("name"),
                    category=definition.get("category"),
                    unit=definition.get("unit"),
                    **row,
                    default_target=default,
                    default_source="catalog_rdi" if default is not None else None,
                    vis=row["visible"],
                    trackable=_flag(definition.get("track")),
                    has_target_row=nutrient_id in rows,
                )
            )
        return NutrientTargets(targets=targets)

    def _nutrient_id(
        self, change: NutrientChange, definitions: dict, rows: dict
    ) -> int:
        if (change.nutrient is None) == (change.nutrient_id is None):
            raise InvalidSettings(
                "Supply exactly one nutrient name or nutrient ID per item."
            )
        name = change.nutrient if change.nutrient is not None else change.nutrient_id
        if isinstance(name, int):
            if name in definitions or name in rows:
                return name
            raise InvalidSettings(f"Unknown Cronometer nutrient ID {name}.")
        key = _slug(name)
        candidates = [
            nutrient_id
            for nutrient_id, definition in definitions.items()
            if definition.get("name")
            and _slug(definition["name"]) in {key, ALIASES.get(key)}
        ]
        if len(candidates) != 1:
            raise InvalidSettings(
                "Nutrient name is unknown or ambiguous; use an ID from get_nutrient_targets."
            )
        return candidates[0]

    def _check_template(self, prefs: dict) -> None:
        """Do not edit global macro settings behind a scheduled or active template."""
        self.checkpoint()
        if _flag(prefs.get("enable.macro.scheduler")) is not False:
            schedules = self.client.get_macro_schedules().get("schedules")
            if not isinstance(schedules, list) or schedules:
                raise UnsupportedSettings(
                    {
                        "macro_schedule": "An active or unreadable schedule can override global targets."
                    }
                )
        self.checkpoint()
        template = self.client.get_diary().get("template")
        if not isinstance(template, dict) or template.get("id") not in (0, "0"):
            raise UnsupportedSettings(
                {
                    "macro_template": "Today's template is not the default. Change it in Cronometer."
                }
            )

    def _nutrient_plan(self, changes: list[NutrientChange]) -> tuple[dict, dict]:
        definitions = self.client.get_nutrient_definitions()
        self.checkpoint()
        rows = self.client.get_target_rows()
        previous, desired = {}, {}
        prefs = None
        macro_fields = {
            nutrient_id: name for name, nutrient_id in TARGET_ROW_IDS.items()
        }
        for change in changes:
            nutrient_id = self._nutrient_id(change, definitions, rows)
            field = f"nutrient:{nutrient_id}"
            if field in previous:
                raise InvalidSettings(f"Duplicate nutrient ID {nutrient_id}.")
            if nutrient_id == NUTRIENT_IDS["energy"]:
                raise UnsupportedSettings(
                    {field: ENERGY_UNSUPPORTED["energy_target_kcal"]}
                )
            if nutrient_id not in rows:
                raise UnsupportedSettings(
                    {
                        field: "Cronometer has no existing target row; creation and restoration are unverified."
                    }
                )
            current = _target_state(rows[nutrient_id])
            previous[field] = current
            if change.reset:
                if any(
                    value is not None
                    for value in (change.min, change.max, change.visible, change.unit)
                ):
                    raise InvalidSettings(
                        "A reset cannot be combined with target edits."
                    )
                if current["custom"] is not False:
                    raise UnsupportedSettings(
                        {
                            field: "The catalog RDI does not establish this account's default bounds."
                        }
                    )
                desired[field] = current
                continue
            if change.min is None and change.max is None and change.visible is None:
                raise InvalidSettings(
                    "Supply a bound, visibility, or reset for each target."
                )
            if current["visible"] is None or current["custom"] is None:
                raise UnsupportedSettings(
                    {field: "The current row cannot be safely restored."}
                )
            unit = definitions.get(nutrient_id, {}).get("unit")
            if (
                change.min is not None
                or change.max is not None
                or change.unit is not None
            ) and not unit:
                raise UnsupportedSettings(
                    {field: "Cronometer did not report this target's native unit."}
                )
            minimum = _convert_bound(change.min, change.unit, unit)
            maximum = _convert_bound(change.max, change.unit, unit)
            updated = current.copy()
            if minimum is not None:
                updated.update(min=minimum, custom=True)
            if maximum is not None:
                updated.update(max=maximum, custom=True)
            if change.visible is not None:
                updated["visible"] = change.visible
            if (
                updated["min"] is not None
                and updated["max"] is not None
                and updated["min"] > updated["max"]
            ):
                raise InvalidSettings(
                    f"Nutrient {nutrient_id}: minimum cannot exceed maximum."
                )
            desired[field] = updated
            if nutrient_id not in macro_fields or (minimum is None and maximum is None):
                continue
            if prefs is None:
                self.checkpoint()
                prefs = self.client._get_profile_prefs()
                if str(prefs.get("macroIndex")) != MACRO_MODES["fixed_targets"]:
                    raise InvalidSettings(
                        "Protein, fat and carbohydrate bounds require Fixed Targets mode."
                    )
                self._check_template(prefs)
            pref = FIXED_TARGET_PREFS[macro_fields[nutrient_id]]
            for key, bound, old_bound in (
                (pref, minimum, current["min"]),
                (f"{pref}.max", maximum, current["max"]),
            ):
                native = _number(prefs.get(key))
                if native is None or (bound is None and native != old_bound):
                    raise UnsupportedSettings(
                        {
                            field: "The profile and row cannot be safely synchronized without changing omitted values."
                        }
                    )
                if bound is not None and bound > 1000:
                    raise InvalidSettings(
                        "Fixed macro bounds must be between 0 and 1000 g."
                    )
                previous[f"pref:{key}"] = native
                desired[f"pref:{key}"] = native if bound is None else bound
        return previous, desired

    def set_nutrients(
        self, changes: list[NutrientChange], confirmed: bool
    ) -> SettingsResult:
        if not changes:
            return SettingsResult(
                status="invalid",
                requested={"targets": []},
                warnings=["Supply at least one target."],
            )
        requested = {
            "targets": [
                change.model_dump(exclude_none=True, exclude_defaults=True)
                for change in changes
            ]
        }
        return self._operation(
            requested, confirmed, lambda: self._nutrient_plan(changes)
        )

    def legacy_macros(
        self, requested: dict, confirmed: bool
    ) -> tuple[SettingsResult, dict | None]:
        """Run the original argument schema through the verified settings writer."""
        requested = {
            key: value for key, value in requested.items() if value is not None
        }

        def plan():
            changes = [
                NutrientChange(nutrient_id=TARGET_ROW_IDS[key], min=value, max=value)
                for key, value in requested.items()
                if key in TARGET_ROW_IDS
            ]
            minimum = requested.get("sodium_mg_min")
            maximum = requested.get("sodium_mg_max")
            if minimum is not None or maximum is not None:
                if any(
                    value is not None and not 0 <= value <= 20000
                    for value in (minimum, maximum)
                ):
                    raise InvalidSettings(
                        "Sodium bounds must be between 0 and 20000 mg."
                    )
                changes.append(
                    NutrientChange(nutrient_id=SODIUM_ID, min=minimum, max=maximum)
                )
            previous, desired = self._nutrient_plan(changes) if changes else ({}, {})
            if "weight_goal_per_week" in requested:
                rate = requested["weight_goal_per_week"]
                if not -2 <= rate <= 2:
                    raise InvalidSettings(
                        "The weekly native weight-change rate must be between -2 and 2."
                    )
                self.checkpoint()
                old_rate, new_rate = self._pref_plan(
                    self.client._get_profile_prefs(), {"weightGoal": float(rate)}
                )
                previous.update(old_rate)
                desired.update(new_rate)
            return previous, desired

        result = self._operation(requested, confirmed, plan)
        if result.status == "success":
            try:
                self.checkpoint()
                return result, self.client.get_fixed_macro_targets()
            except CronometerError, httpx.HTTPError, ValueError:
                result.warnings.append(
                    "The edited values were verified; the full macro snapshot could not be refreshed."
                )
        return result, None

    def legacy_split(self, split: dict[str, float], confirmed: bool) -> SettingsResult:
        def plan():
            try:
                validate_macro_split(split)
            except ValueError as exc:
                raise InvalidSettings(str(exc)) from exc
            prefs = self.client._get_profile_prefs()
            if str(prefs.get("macroIndex")) != MACRO_MODES["macro_ratios"]:
                raise InvalidSettings("Macro split requires Macro Ratios mode.")
            self._check_template(prefs)
            return self._pref_plan(
                prefs,
                {key: float(split[name]) for name, key in MACRO_SPLIT_PREFS.items()},
            )

        return self._operation(split, confirmed, plan)

    def energy(self) -> EnergySettings:
        prefs = self.client._get_profile_prefs()
        self.checkpoint()
        diary = self.client.get_diary()
        summary = diary.get("summary") or {}
        burned = summary.get("burned") or {}
        net = _flag(prefs.get("targets.macros.netcarbs"))
        mode = prefs.get("macroIndex")
        template = diary.get("template") or {}
        activity = _number(prefs.get("calories.activity"))
        return EnergySettings(
            configured={
                "custom_energy_target_kcal": _number(
                    prefs.get("targets.custom.energy.target")
                ),
                "custom_energy_target_max_kcal": _number(
                    prefs.get("targets.custom.energy.target.max")
                ),
                "bmr_method": None,
                "custom_bmr_kcal": None,
                "baseline_activity_multiplier": activity,
                "baseline_activity_level": next(
                    (
                        name
                        for name, value in ACTIVITY_MULTIPLIERS.items()
                        if value == activity
                    ),
                    None,
                ),
                **_weight_goal_preferences(prefs),
                "include_exercise_energy": _flag(
                    prefs.get("targets.include.exercises")
                ),
                "include_tracker_activity": None,
                "garmin_activity_import_enabled": _flag(
                    prefs.get("garmin.in.activity")
                ),
                "include_baseline_activity_burn": _flag(prefs.get("calories.goal")),
                "fixed_energy_target_enabled": None,
                "macro_mode": next(
                    (key for key, value in MACRO_MODES.items() if value == str(mode)),
                    None,
                ),
                "macro_mode_native": mode,
                "carb_tracking": None
                if net is None
                else "net_carbs"
                if net
                else "total_carbs",
                "macro_scheduler_enabled": _flag(prefs.get("enable.macro.scheduler")),
            },
            calculated={
                "date": (diary.get("info") or {}).get("day"),
                "effective_target_kcal": _number(
                    (summary.get("macros") or {}).get("energy")
                ),
                "bmr_kcal": _number(burned.get("bmr_kcal")),
                "active_template_id": template.get("id"),
                "active_macro_mode_native": template.get("macroChoice"),
                "breakdown_kcal": {
                    key: _number(burned.get(key))
                    for key in (
                        "bmr_kcal",
                        "activity_kcal",
                        "activity_adjusted_kcal",
                        "tracker_activity_kcal",
                        "exercise_kcal",
                        "tef_kcal",
                        "surplus_kcal",
                        "total",
                    )
                },
            },
            unsupported_fields={
                **ENERGY_UNSUPPORTED,
                "bmr_method": "The profile does not expose a verified BMR method flag.",
            },
            warnings=[
                NATIVE_RATE_NOTE,
                "A saved custom calorie target is not evidence that fixed mode is active.",
            ],
        )

    def _energy_plan(self, requested: dict) -> tuple[dict, dict]:
        unsupported = {
            key: ENERGY_UNSUPPORTED[key]
            for key in requested
            if key in ENERGY_UNSUPPORTED
        }
        if unsupported:
            raise UnsupportedSettings(unsupported)
        prefs = self.client._get_profile_prefs()
        desired = {}
        if "include_exercise_energy" in requested:
            desired["targets.include.exercises"] = requested["include_exercise_energy"]
        if "weekly_weight_change_native" in requested:
            desired["weightGoal"] = requested["weekly_weight_change_native"]
        if "baseline_activity_level" in requested:
            if (
                _number(prefs.get("calories.activity"))
                not in ACTIVITY_MULTIPLIERS.values()
            ):
                raise UnsupportedSettings(
                    {
                        "baseline_activity_level": "Switching from a custom or unrecognized activity setting is unverified.",
                    }
                )
            desired["calories.activity"] = ACTIVITY_MULTIPLIERS[
                requested["baseline_activity_level"]
            ]
        self._check_template(prefs)
        return self._pref_plan(prefs, desired)

    def set_energy(self, change: EnergyChange, confirmed: bool) -> SettingsResult:
        requested = change.model_dump(exclude_none=True)
        result = self._operation(
            requested, confirmed, lambda: self._energy_plan(requested)
        )
        if result.verification in ("verified", "restored", "mismatch", "unknown"):
            try:
                self.checkpoint()
                result.calculated = self.energy().calculated
            except CronometerError, httpx.HTTPError, ValueError:
                result.warnings.append(
                    "The settings result could not be compared with the current diary."
                )
        return result

    def weight(self) -> WeightSettings:
        profile = self.client._get_profile()
        prefs = self.client._profile_preferences(profile)
        self.checkpoint()
        diary = self.client.get_diary()
        rate = _number(prefs.get("weightGoal"))
        native_weight, native_unit, measured_on = _recorded_weight(profile, prefs)
        recorded_kg = (
            native_weight * WEIGHT_UNIT_KG[native_unit]
            if native_weight is not None
            else None
        )
        display = prefs.get("weightUnit")
        display_unit = DISPLAY_WEIGHT_UNITS.get(str(display).lower())
        display_factor = WEIGHT_UNIT_KG.get(display_unit)
        return WeightSettings(
            configured={
                "display_weight_unit": display,
                **_weight_goal_preferences(prefs),
                "weekly_weight_change_kg": round(rate * KG_PER_POUND, 6)
                if rate is not None
                else None,
            },
            calculated={
                "current_recorded_weight_native": native_weight,
                "current_recorded_weight_native_unit": native_unit,
                "current_recorded_weight_kg": recorded_kg,
                "current_recorded_weight_display": (
                    round(recorded_kg / display_factor, 4)
                    if recorded_kg is not None and display_factor
                    else None
                ),
                "current_recorded_weight_display_unit": display_unit,
                "measurement_date": measured_on,
                "reported_daily_surplus_kcal": _number(
                    ((diary.get("summary") or {}).get("burned") or {}).get(
                        "surplus_kcal"
                    )
                ),
                "estimated_daily_goal_adjustment_kcal": round(rate * 500, 2)
                if rate is not None
                else None,
            },
            warnings=[
                NATIVE_RATE_NOTE,
                "Estimated adjustment uses about 500 kcal/day per lb/week. It is not the diary's reported surplus and may not apply in fixed energy mode.",
            ],
        )

    def _weight_plan(self, requested: dict) -> tuple[dict, dict]:
        if "target_weight_unit" in requested and "target_body_weight" not in requested:
            raise InvalidSettings(
                "Supply target_body_weight when specifying a target unit."
            )
        if (
            "weekly_weight_change_native" in requested
            and "weekly_weight_change_kg" in requested
        ):
            raise InvalidSettings("Choose one unit for the weekly weight-change rate.")
        prefs = self.client._get_profile_prefs()
        previous_rate = _number(prefs.get("weightGoal"))
        rate = requested.get("weekly_weight_change_native")
        if "weekly_weight_change_kg" in requested:
            rate = round(requested["weekly_weight_change_kg"] / KG_PER_POUND, 6)
            if not -2 <= rate <= 2:
                raise InvalidSettings(
                    "The rate must be within ±2 lb/week (about ±0.907185 kg/week)."
                )
        mode = requested.get("mode")
        if rate is None:
            rate = 0.0 if mode == "maintain" else previous_rate
        if mode is not None and mode != _weight_mode(rate):
            raise InvalidSettings(
                "Gain or loss requires a corresponding signed weekly rate; maintain requires zero."
            )
        desired = {}
        if rate is not None:
            desired["weightGoal"] = rate
        if "target_body_weight" in requested:
            display_unit = DISPLAY_WEIGHT_UNITS.get(
                str(prefs.get("weightUnit")).lower()
            )
            if display_unit is None:
                raise UnsupportedSettings(
                    {
                        "target_body_weight": "The account's native target display unit is unrecognized."
                    }
                )
            input_unit = requested.get("target_weight_unit", display_unit)
            kg = round(requested["target_body_weight"] * WEIGHT_UNIT_KG[input_unit], 6)
            if not math.isfinite(kg) or kg <= 0:
                raise InvalidSettings(
                    "Target body weight must be finite and greater than zero."
                )
            if rate is not None and previous_rate is None:
                raise UnsupportedSettings(
                    {
                        "weekly_weight_change_native": "The previous weekly goal cannot be restored."
                    }
                )
            desired.update(wg=round(kg / WEIGHT_UNIT_KG[display_unit], 6), wgkg=kg)
        previous, updated = self._pref_plan(prefs, desired)
        if "target_body_weight" in requested and previous_rate is None:
            previous["pref:weightGoal"] = updated["pref:weightGoal"] = None
        return previous, updated

    def set_weight(self, change: WeightChange, confirmed: bool) -> SettingsResult:
        requested = change.model_dump(exclude_none=True)
        result = self._operation(
            requested, confirmed, lambda: self._weight_plan(requested)
        )
        result.warnings.append(NATIVE_RATE_NOTE)
        return result

    def _macro_plan(self, requested: dict) -> tuple[dict, dict]:
        mode = requested.get("mode")
        if mode == "keto_calculator":
            raise UnsupportedSettings(
                {
                    "mode": "The native Keto Calculator mode and required parameter writes are unverified. Switch in Cronometer."
                }
            )
        prefs = self.client._get_profile_prefs()
        native_mode = MACRO_MODES.get(mode, str(prefs.get("macroIndex")))
        if native_mode not in MACRO_MODES.values():
            raise UnsupportedSettings(
                {
                    "mode": "Carbohydrate changes in the current mode have not been verified."
                }
            )
        self._check_template(prefs)
        carb_tracking = requested.get("carb_tracking")
        if native_mode == MACRO_MODES["fixed_targets"]:
            net = (
                _flag(prefs.get("targets.macros.netcarbs"))
                if carb_tracking is None
                else carb_tracking == "net_carbs"
            )
            if net is None:
                raise InvalidSettings(
                    "Select total or net carbohydrates before enabling Fixed Targets."
                )
            carb_key = "net_carbs_g" if net else "total_carbs_g"
            amounts = [
                _number(prefs.get(FIXED_TARGET_PREFS[key]))
                for key in ("protein_g", "fat_g", carb_key)
            ]
            if any(
                amount is None or not 0 <= amount <= 1000 for amount in amounts
            ) or not any(amounts):
                raise InvalidSettings(
                    "Configure valid fixed protein, fat and carbohydrate amounts before switching."
                )
            self.checkpoint()
            rows = self.client.get_target_rows()
            for key in ("protein_g", "fat_g", carb_key):
                pref = FIXED_TARGET_PREFS[key]
                row = _target_state(rows.get(TARGET_ROW_IDS[key], {}))
                if (
                    row["min"] != _number(prefs.get(pref))
                    or row["max"] is None
                    or row["max"] != _number(prefs.get(f"{pref}.max"))
                    or row["min"] > row["max"]
                ):
                    raise InvalidSettings(
                        "Fixed macro target rows and profile preferences disagree. Reconcile them in Cronometer before switching."
                    )
        else:
            ratios = [_number(prefs.get(key)) for key in MACRO_SPLIT_PREFS.values()]
            if any(ratio is None or ratio < 0 for ratio in ratios) or not any(ratios):
                raise InvalidSettings(
                    "Configure valid saved macro ratios before switching."
                )
        desired = {}
        if mode is not None:
            desired["macroIndex"] = float(native_mode)
        if carb_tracking is not None:
            desired["targets.macros.netcarbs"] = carb_tracking == "net_carbs"
        previous, updated = self._pref_plan(prefs, desired)
        for key in (*FIXED_TARGET_PREFS.values(), *MACRO_SPLIT_PREFS.values()):
            for pref_key in (
                (key, f"{key}.max") if key in FIXED_TARGET_PREFS.values() else (key,)
            ):
                if pref_key in prefs:
                    value = _pref_value(prefs[pref_key])
                    previous[f"pref:{pref_key}"] = updated[f"pref:{pref_key}"] = value
        if native_mode == MACRO_MODES["fixed_targets"]:
            for name in ("protein_g", "fat_g", carb_key):
                nutrient_id = TARGET_ROW_IDS[name]
                previous[f"nutrient:{nutrient_id}"] = updated[
                    f"nutrient:{nutrient_id}"
                ] = _target_state(rows[nutrient_id])
        return previous, updated

    def set_macro(
        self, mode: MacroMode | None, carb_tracking: CarbMode | None, confirmed: bool
    ) -> SettingsResult:
        requested = {
            key: value
            for key, value in {"mode": mode, "carb_tracking": carb_tracking}.items()
            if value is not None
        }
        result = self._operation(
            requested, confirmed, lambda: self._macro_plan(requested)
        )
        if result.status == "success":
            result.macro_mode = mode
        return result

    def _pref_plan(self, prefs: dict, desired: dict) -> tuple[dict, dict]:
        previous = {}
        updated = {}
        for key, value in desired.items():
            old = _pref_value(prefs.get(key))
            if type(old) is not type(value):
                raise UnsupportedSettings(
                    {
                        key: "No compatible saved preference to restore if the write fails."
                    }
                )
            previous[f"pref:{key}"] = old
            updated[f"pref:{key}"] = value
        return previous, updated

    def _read_settings(self, fields: dict) -> dict:
        prefs = (
            self.client._get_profile_prefs()
            if any(key.startswith("pref:") for key in fields)
            else {}
        )
        rows = (
            self.client.get_target_rows()
            if any(key.startswith("nutrient:") for key in fields)
            else {}
        )
        persisted = {}
        for field in fields:
            kind, key = field.split(":", 1)
            if kind == "pref":
                persisted[field] = _pref_value(prefs.get(key))
            else:
                row = rows.get(int(key))
                persisted[field] = _target_state(row) if row is not None else None
        return persisted

    def _write_setting(self, field: str, value: Any) -> None:
        kind, key = field.split(":", 1)
        if kind == "pref":
            native = (
                str(value).lower() if isinstance(value, bool) else format(value, ".15g")
            )
            self.client._set_macro_pref(key, native)
        else:
            self.client._edit_target_row(
                {},
                int(key),
                min=value["min"],
                max=value["max"],
                vis=value["visible"],
                cus=value["custom"],
            )

    def _operation(
        self, requested: dict, confirmed: bool, plan: Callable[[], tuple[dict, dict]]
    ) -> SettingsResult:
        if not requested:
            return SettingsResult(
                status="invalid",
                requested=requested,
                warnings=["Supply at least one setting."],
            )
        if confirmed is not True:
            return SettingsResult(
                status="confirmation_required",
                requested=requested,
                warnings=[
                    "Read back the current settings and obtain explicit user approval before setting confirmed=true."
                ],
            )
        self.checkpoint()
        with self.client._macro_targets_lock, self.client._macro_split_lock:
            try:
                previous, desired = plan()
            except UnsupportedSettings as exc:
                return SettingsResult(
                    status="unsupported",
                    requested=requested,
                    unsupported_fields=exc.fields,
                )
            except InvalidSettings as exc:
                return SettingsResult(
                    status="invalid", requested=requested, warnings=[str(exc)]
                )
            except CronometerError, httpx.HTTPError, ValueError:
                logger.warning("Cronometer settings preflight failed")
                return SettingsResult(
                    status="error",
                    requested=requested,
                    warnings=[
                        "Could not read the current settings. No writes attempted."
                    ],
                )
            return self._apply(requested, previous, desired)

    def _apply(self, requested: dict, previous: dict, desired: dict) -> SettingsResult:
        result = SettingsResult(
            status="success", requested=requested, previous=previous
        )
        changes = [field for field in desired if previous[field] != desired[field]]
        if not changes:
            result.persisted, result.verification = previous, "verified"
            return result
        attempted = []
        cancelled = None
        for field in changes:
            try:
                self.checkpoint()
            # AnyIO's cancellation class depends on the active async backend.
            except BaseException as exc:  # noqa: BLE001
                cancelled = exc
                break
            attempted.append(field)
            try:
                self._write_setting(field, desired[field])
            except CronometerError, httpx.HTTPError, ValueError:
                result.partial_failures.append(
                    Failure(
                        field=field,
                        message="Write failed or was not acknowledged; readback required.",
                    )
                )
                break
        if cancelled is None:
            try:
                self.checkpoint()
            except BaseException as exc:  # noqa: BLE001 - reconcile before propagating cancellation.
                cancelled = exc

        try:
            self._verify_or_restore(
                result, previous, desired, attempted, cancelled is not None
            )
        finally:
            if cancelled is not None:
                raise cancelled
        return result

    def _verify_or_restore(
        self,
        result: SettingsResult,
        previous: dict,
        desired: dict,
        attempted: list[str],
        cancelled: bool,
    ) -> None:
        try:
            persisted = self._read_settings(previous)
        except CronometerError, httpx.HTTPError, ValueError:
            result.status, result.verification = "partial_failure", "unknown"
            result.warnings.append(
                "Readback failed. No speculative retry or restoration was attempted; re-read before making further changes."
            )
            return
        result.persisted = persisted
        if persisted == desired and not cancelled:
            result.verification = "verified"
            if result.partial_failures:
                result.warnings.append(
                    "A write acknowledgement failed, but the requested state was verified."
                )
            return

        result.partial_failures.extend(
            Failure(field=field, message="The requested state was not verified.")
            for field in desired
            if persisted[field] != desired[field]
        )
        for field in reversed(attempted):
            if persisted[field] == previous[field]:
                continue
            if persisted[field] != desired[field]:
                result.partial_failures.append(
                    Failure(
                        field=field,
                        message="Unrecognized persisted value; restoration skipped so it is not overwritten.",
                    )
                )
                continue
            # Compare again before restoring so a subsequent edit is not knowingly overwritten.
            try:
                if (
                    self._read_settings({field: previous[field]}).get(field)
                    != desired[field]
                ):
                    result.partial_failures.append(
                        Failure(
                            field=field,
                            message="Value changed before restoration; skipped.",
                        )
                    )
                    continue
                self._write_setting(field, previous[field])
            except CronometerError, httpx.HTTPError, ValueError:
                result.partial_failures.append(
                    Failure(field=field, message="Restoration was not acknowledged.")
                )
        try:
            result.persisted = self._read_settings(previous)
        except CronometerError, httpx.HTTPError, ValueError:
            result.persisted = None
            result.status, result.verification = "partial_failure", "unknown"
            return
        if result.persisted == previous:
            result.status, result.verification = "error", "restored"
        else:
            result.status, result.verification = "partial_failure", "mismatch"
