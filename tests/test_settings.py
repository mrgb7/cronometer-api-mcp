import asyncio
import copy
import json

import httpx
import pytest
from pydantic import ValidationError
from test_client import FakeResp, make_cold_client

from cronometer_api_mcp import server
from cronometer_api_mcp.settings import (
    EnergyChange,
    NutrientChange,
    TargetSettings,
    WeightChange,
)

CATALOG = [
    {"id": 203, "name": "Protein", "unit": "g", "category": "Protein"},
    {"id": 204, "name": "Fat", "unit": "g", "category": "Lipids"},
    {"id": 205, "name": "Carbs", "unit": "g", "category": "Carbohydrates"},
    {"id": -1205, "name": "Net Carbs", "unit": "g", "category": "Carbohydrates"},
    {
        "id": 291,
        "name": "Fiber",
        "unit": "g",
        "category": "Carbohydrates",
        "track": True,
    },
    {"id": 401, "name": "Vitamin C", "unit": "mg", "category": "Vitamins", "rdi": 90},
    {"id": 606, "name": "Saturated", "unit": "g", "category": "Lipids"},
    {"id": 507, "name": "Cystine", "unit": "g", "category": "Amino Acids"},
    {"id": 208, "name": "Energy", "unit": "kcal", "category": "General"},
]


@pytest.fixture
def api(tmp_path):
    client, auth = make_cold_client(tmp_path, [])
    state = {
        "prefs": {
            "weightUnit": "Pounds",
            "weightInKG": "75",
            "weightGoal": "-0.5",
            "wg": "154.3235835",
            "wgkg": "70",
            "targets.custom.energy.target": "2400",
            "targets.include.exercises": "true",
            "garmin.in.activity": "false",
            "calories.activity": "0.375",
            "macroIndex": "0",
            "targets.macros.netcarbs": "false",
            "enable.macro.scheduler": "false",
            "targets.fixed.total.carbs": "150",
            "targets.fixed.total.carbs.max": "170",
            "targets.fixed.net.carbs": "30",
            "targets.fixed.net.carbs.max": "30",
            "targets.fixed.fats": "60",
            "targets.fixed.fats.max": "60",
            "targets.fixed.protein": "100",
            "targets.fixed.protein.max": "100",
            "macroProtein": "3",
            "macroCarbs": "4",
            "macroLipids": "3",
            "other.preference": "keep",
        },
        "rows": {
            203: {"min": 100, "max": 100, "vis": True, "custom": True},
            204: {"min": 60, "max": 60, "vis": True, "custom": True},
            205: {"min": 150, "max": 170, "vis": True, "custom": True},
            -1205: {"min": 30, "max": 30, "vis": True, "custom": True},
            291: {"min": 25, "max": None, "vis": True, "custom": False},
            401: {"min": 90, "max": 500, "vis": False, "custom": False},
            606: {"min": None, "max": 20, "vis": True, "custom": True},
        },
        "catalog": CATALOG,
        "diary": {
            "info": {"day": "2026-12-13"},
            "summary": {
                "macros": {"energy": 2100},
                "burned": {
                    "bmr_kcal": 1550,
                    "exercise_kcal": 300,
                    "surplus_kcal": -200,
                },
            },
            "template": {"id": 0, "macroChoice": 0},
        },
        "schedules": [],
        "calls": [],
        "writes": [],
        "failures": {},
    }

    def fake_post(endpoint, json):
        state["calls"].append(endpoint)
        if endpoint.endswith("/get_targets"):
            return FakeResp(
                {"targets": [{"id": key, **row} for key, row in state["rows"].items()]}
            )
        if endpoint.endswith("/get_nutrients"):
            return FakeResp({"nutrients": state["catalog"]})
        if endpoint.endswith("/get_profile"):
            return FakeResp(
                {
                    "weightDate": "2026-12-12",
                    "prefs": [{key: value} for key, value in state["prefs"].items()],
                }
            )
        if endpoint.endswith("/get_diary"):
            return FakeResp(copy.deepcopy(state["diary"]))
        if endpoint.endswith("/get_macro_schedules"):
            return FakeResp({"schedules": state["schedules"]})
        assert endpoint.endswith(("/edit_target", "/set_pref")), endpoint
        state["writes"].append(copy.deepcopy(json))
        write_number = len(state["writes"])
        outcome = state["failures"].get(write_number)
        if outcome == "expired":
            return FakeResp({"result": "FAIL", "error": "Token Authorization failed"})
        if outcome == "rejected":
            return FakeResp({"result": "FAIL", "error": "Rejected"})
        if outcome == "ignored":
            return FakeResp({"result": "SUCCESS"})
        if endpoint.endswith("/set_pref"):
            state["prefs"][json["key"]] = json["val"]
        else:
            row = {key: json[key] for key in ("min", "max", "vis")}
            row["custom"] = json["cus"]
            state["rows"][json["id"]] = row
        if outcome == "timeout":
            raise httpx.ReadTimeout("mock timeout after commit")
        return FakeResp({"result": "SUCCESS"})

    client._http.post = fake_post
    return client, state, auth


def test_read_includes_catalog_only_rows_and_nullable_fields(api):
    client, _, _ = api
    rows = {row.id: row for row in TargetSettings(client).nutrient_targets().targets}
    assert set(rows) >= {203, -1205, 205, 291, 401, 507, 606, 208}
    assert rows[401].default_target == 90
    assert rows[401].default_source == "catalog_rdi"
    assert rows[401].visible is False
    assert rows[291].trackable is True
    assert rows[291].max is None
    assert rows[507].category == "Amino Acids"
    assert not rows[507].has_target_row
    assert rows[507].min is rows[507].visible is rows[507].custom is None


def test_single_target_by_id_preserves_unrelated_values(api):
    client, state, _ = api
    snapshot = copy.deepcopy(state["rows"])
    result = TargetSettings(client).set_nutrients(
        [NutrientChange(nutrient_id=401, min=200, unit="mg")], True
    )
    assert result.status == "success" and result.verification == "verified"
    assert result.previous["nutrient:401"]["min"] == 90
    assert result.persisted["nutrient:401"]["max"] == 500
    assert state["rows"][401] == {"min": 200, "max": 500, "vis": False, "custom": True}
    assert {key: row for key, row in state["rows"].items() if key != 401} == {
        key: row for key, row in snapshot.items() if key != 401
    }
    assert state["prefs"]["other.preference"] == "keep"


def test_batch_resolves_names_and_converts_native_units(api):
    client, state, _ = api
    result = TargetSettings(client).set_nutrients(
        [
            NutrientChange(nutrient="dietary_fiber", min=38_000, unit="mg"),
            NutrientChange(nutrient="saturated_fat", max=10, unit="g"),
            NutrientChange(nutrient="vitamin_c", min=200_000, unit="µg"),
        ],
        True,
    )
    assert result.status == "success"
    assert [(row["id"], row["min"], row["max"]) for row in state["writes"]] == [
        (291, 38, None),
        (606, None, 10),
        (401, 200, 500),
    ]


@pytest.mark.parametrize(
    ("changes", "status"),
    [
        ([NutrientChange(nutrient="fiber", min=10, unit="IU")], "invalid"),
        ([NutrientChange(nutrient="vitamin_c", min=600)], "invalid"),
        ([NutrientChange(nutrient_id=401, min=80, max=50)], "invalid"),
        ([NutrientChange(nutrient="cystine", min=0.5)], "unsupported"),
        ([NutrientChange(nutrient_id=606, reset=True)], "unsupported"),
        ([NutrientChange(nutrient_id=401, reset=True)], "success"),
        (
            [
                NutrientChange(nutrient_id=401, min=100),
                NutrientChange(nutrient="vitamin_c", max=400),
            ],
            "invalid",
        ),
    ],
)
def test_validation_and_reset_never_leave_unverified_mutations(api, changes, status):
    client, state, _ = api
    result = TargetSettings(client).set_nutrients(changes, True)
    assert result.status == status
    assert state["writes"] == []


@pytest.mark.parametrize("value", [-1, float("nan"), float("inf"), True])
def test_input_schema_rejects_bad_bounds(value):
    with pytest.raises(ValidationError):
        NutrientChange(nutrient="fiber", min=value)


def test_macro_batch_synchronizes_row_and_profile(api):
    client, state, _ = api
    result = TargetSettings(client).set_nutrients(
        [NutrientChange(nutrient="total_carbohydrates", min=155, unit="g")], True
    )
    assert result.verification == "verified"
    assert state["prefs"]["targets.fixed.total.carbs"] == "155"
    assert state["prefs"]["targets.fixed.total.carbs.max"] == "170"
    assert state["rows"][205]["min"] == 155
    assert state["rows"][-1205]["min"] == 30


def test_partial_write_failure_restores_earlier_change(api):
    client, state, auth = api
    state["failures"][2] = "rejected"
    result = TargetSettings(client).set_nutrients(
        [
            NutrientChange(nutrient="fiber", min=38),
            NutrientChange(nutrient="vitamin_c", min=200),
        ],
        True,
    )
    assert result.status == "error" and result.verification == "restored"
    assert result.persisted == result.previous
    assert result.partial_failures
    assert [(row["id"], row["min"]) for row in state["writes"]] == [
        (291, 38),
        (401, 200),
        (291, 25),
    ]
    assert auth["login"] == 1


def test_readback_detects_unpersisted_pref_and_restores_macro_row(api):
    client, state, _ = api
    state["failures"][2] = "ignored"
    result = TargetSettings(client).set_nutrients(
        [NutrientChange(nutrient="total_carbs", min=155)], True
    )
    assert result.verification == "restored"
    assert state["prefs"]["targets.fixed.total.carbs"] == "150"
    assert state["rows"][205]["min"] == 150


def test_timeout_after_commit_is_verified_without_replay(api):
    client, state, _ = api
    state["failures"][1] = "timeout"
    result = TargetSettings(client).set_nutrients(
        [NutrientChange(nutrient="fiber", min=38)], True
    )
    assert result.status == "success" and result.verification == "verified"
    assert len(state["writes"]) == 1
    assert result.warnings and result.partial_failures


def test_restore_failure_reports_remaining_persisted_state(api):
    client, state, _ = api
    state["failures"] = {2: "rejected", 3: "rejected"}
    result = TargetSettings(client).set_nutrients(
        [
            NutrientChange(nutrient="fiber", min=38),
            NutrientChange(nutrient="vitamin_c", min=200),
        ],
        True,
    )
    assert result.status == "partial_failure" and result.verification == "mismatch"
    assert result.persisted["nutrient:291"]["min"] == 38
    assert any("Restoration" in failure.message for failure in result.partial_failures)


def test_explicit_session_rejection_can_refresh_without_ambiguous_retry(api):
    client, state, auth = api
    state["failures"][1] = "expired"
    result = TargetSettings(client).set_nutrients(
        [NutrientChange(nutrient="fiber", min=38)], True
    )
    assert result.verification == "verified"
    assert auth["login"] == 2
    assert [row["auth"]["token"] for row in state["writes"]] == [
        "FRESH_TOKEN_1",
        "FRESH_TOKEN_2",
    ]


def test_cancellation_between_writes_restores_changed_values(api):
    client, state, _ = api

    def checkpoint():
        if state["writes"]:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        TargetSettings(client, checkpoint).set_nutrients(
            [
                NutrientChange(nutrient="fiber", min=38),
                NutrientChange(nutrient="vitamin_c", min=200),
            ],
            True,
        )
    assert state["rows"][291]["min"] == 25
    assert [write["id"] for write in state["writes"]] == [291, 291]


def test_energy_read_separates_effective_and_saved_and_does_not_infer_fixed_mode(api):
    client, _, _ = api
    result = TargetSettings(client).energy()
    assert result.configured["custom_energy_target_kcal"] == 2400
    assert result.configured["fixed_energy_target_enabled"] is None
    assert result.configured["baseline_activity_multiplier"] == 0.375
    assert result.calculated["effective_target_kcal"] == 2100
    assert result.calculated["bmr_kcal"] == 1550
    assert result.calculated["breakdown_kcal"]["tracker_activity_kcal"] is None


def test_fixed_energy_write_rejected_without_adjusting_other_fields(api):
    client, state, _ = api
    result = TargetSettings(client).set_energy(
        EnergyChange(energy_target_kcal=1700, include_exercise_energy=False), True
    )
    assert result.status == "unsupported"
    assert "energy_target_kcal" in result.unsupported_fields
    assert state["prefs"]["weightGoal"] == "-0.5"
    assert not state["writes"]


def test_energy_writes_verify_native_pref_and_report_diary(api):
    client, state, _ = api
    result = TargetSettings(client).set_energy(
        EnergyChange(include_exercise_energy=False), True
    )
    assert result.verification == "verified"
    assert result.previous["pref:targets.include.exercises"] is True
    assert result.persisted["pref:targets.include.exercises"] is False
    assert result.calculated["effective_target_kcal"] == 2100
    assert state["prefs"]["weightGoal"] == "-0.5"


def test_baseline_activity_presets_verify_multiplier_without_changing_other_prefs(api):
    client, state, _ = api
    settings = TargetSettings(client)
    result = settings.set_energy(
        EnergyChange(baseline_activity_level="sedentary"), True
    )
    assert result.verification == "verified"
    assert result.previous["pref:calories.activity"] == 0.375
    assert result.persisted["pref:calories.activity"] == 0.2
    assert settings.energy().configured["baseline_activity_level"] == "sedentary"
    assert state["prefs"]["targets.include.exercises"] == "true"


def test_legacy_macro_tool_retains_response_and_rolls_back_after_row_failure(
    api, monkeypatch
):
    client, state, _ = api
    monkeypatch.setattr(server, "_client", client)
    result = json.loads(
        asyncio.run(server.set_macro_targets(protein_g=105, confirmed=True))
    )
    assert result["status"] == "success"
    assert result["fixed_targets"]["protein_g"] == 105
    state["failures"][len(state["writes"]) + 2] = "rejected"

    failed = json.loads(
        asyncio.run(server.set_macro_targets(protein_g=110, confirmed=True))
    )
    assert failed["status"] == "error"
    assert failed["verification"] == "restored"
    assert state["rows"][203]["min"] == 105


def test_macro_mode_switch_preserves_target_values_and_supports_carb_tracking(api):
    client, state, _ = api
    rows_before = copy.deepcopy(state["rows"])
    result = TargetSettings(client).set_macro("macro_ratios", "net_carbs", True)
    assert result.status == "success"
    assert state["prefs"]["macroIndex"] == "6"
    assert state["prefs"]["targets.macros.netcarbs"] == "true"
    assert state["prefs"]["macroProtein"] == "3"
    assert state["rows"] == rows_before


@pytest.mark.parametrize("mode", ["fixed_targets", "macro_ratios", "keto_calculator"])
def test_invalid_or_unverified_macro_modes_do_not_write(api, mode):
    client, state, _ = api
    state["prefs"]["macroProtein"] = "0"
    state["prefs"]["macroCarbs"] = "0"
    state["prefs"]["macroLipids"] = "0"
    state["rows"][-1205]["min"] = 20  # Conflicts with the fixed net-carb preference.
    result = TargetSettings(client).set_macro(mode, "net_carbs", True)
    assert result.status in ("invalid", "unsupported")
    assert state["writes"] == []


@pytest.mark.parametrize("override", ["schedule", "template"])
def test_macro_edits_respect_effective_template_overrides(api, override):
    client, state, _ = api
    if override == "schedule":
        state["prefs"]["enable.macro.scheduler"] = "true"
        state["schedules"] = [{"day": 1}]
    else:
        state["diary"]["template"]["id"] = 42
    result = TargetSettings(client).set_macro("macro_ratios", None, True)
    assert result.status == "unsupported"
    assert state["writes"] == []


def test_weight_read_converts_recorded_and_goal_weights(api):
    client, _, _ = api
    result = TargetSettings(client).weight()
    assert result.calculated["current_recorded_weight_kg"] == 75
    assert result.calculated["current_recorded_weight_display"] == pytest.approx(
        165.3467
    )
    assert result.calculated["measurement_date"] == "2026-12-12"
    assert result.configured["weekly_weight_change_native"] == -0.5
    assert result.configured["weekly_weight_change_native_unit"] == "lb/week"
    assert result.configured["weekly_weight_change_kg"] == pytest.approx(-0.226796)
    assert result.configured["target_body_weight_kg"] == 70
    assert result.configured["target_body_weight_unit"] == "lb"
    assert result.calculated["estimated_daily_goal_adjustment_kcal"] == -250
    assert result.calculated["reported_daily_surplus_kcal"] == -200


def test_weight_mode_and_target_can_be_set_independently(api):
    client, state, _ = api
    settings = TargetSettings(client)
    assert settings.set_weight(WeightChange(mode="gain"), True).status == "invalid"
    weight = settings.set_weight(
        WeightChange(target_body_weight=73, target_weight_unit="kg"), True
    )
    assert weight.verification == "verified"
    assert state["prefs"]["wgkg"] == "73"
    assert float(state["prefs"]["wg"]) == pytest.approx(160.937451)
    assert state["prefs"]["weightGoal"] == "-0.5"
    assert (
        settings.set_weight(WeightChange(mode="maintain"), True).verification
        == "verified"
    )
    assert state["prefs"]["weightGoal"] == "0"
    assert state["prefs"]["weightInKG"] == "75"


def test_weight_rate_is_converted_to_native_pounds_not_display_unit(api):
    client, state, _ = api
    state["prefs"]["weightUnit"] = "Kilograms"
    result = TargetSettings(client).set_weight(
        WeightChange(weekly_weight_change_kg=-0.45359237, mode="lose"), True
    )
    assert result.verification == "verified"
    assert state["prefs"]["weightGoal"] == "-1"
    assert state["prefs"]["wgkg"] == "70"


def test_weight_mirror_failure_restores_old_goal_and_rate(api):
    client, state, _ = api
    old_prefs = state["prefs"].copy()
    state["failures"][2] = "rejected"
    result = TargetSettings(client).set_weight(
        WeightChange(target_body_weight=73, target_weight_unit="kg"), True
    )
    assert result.verification == "restored"
    assert state["prefs"] == old_prefs


def test_confirmation_required_before_any_account_access(api, monkeypatch):
    client, state, _ = api
    monkeypatch.setattr(server, "_client", client)
    verdict = asyncio.run(server.set_energy_settings(include_exercise_energy=False))
    assert verdict.status == "confirmation_required"
    assert "confirmation_required" in asyncio.run(
        server.set_macro_targets(protein_g=100)
    )
    assert "confirmation_required" in asyncio.run(server.set_macro_split(30, 40, 30))
    assert not state["calls"]


def test_mcp_settings_output_includes_native_structure_and_text(api, monkeypatch):
    client, state, _ = api
    monkeypatch.setattr(server, "_client", client)
    result = asyncio.run(
        server.mcp.call_tool(
            "set_energy_settings",
            {
                "energy_target_kcal": 1700,
                "include_exercise_energy": False,
                "confirmed": True,
            },
        )
    )
    assert result.structured_content["status"] == "unsupported"
    assert json.loads(result.content[0].text) == result.structured_content
    tools = {tool.name: tool for tool in asyncio.run(server.mcp.list_tools())}
    assert tools["get_weight_goal"].output_schema is not None
    assert tools["get_energy_settings"].output_schema is not None
    assert not state["calls"]
