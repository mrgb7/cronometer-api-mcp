import asyncio
from datetime import date

import pytest
from test_client import make_cold_client
from test_macro_targets import OK, profile, targets

from cronometer_api_mcp import server
from cronometer_api_mcp.client import CronometerError


def test_energy_target_distinguishes_effective_target_from_saved_pref(tmp_path):
    day = date(2026, 12, 13)
    client, _ = make_cold_client(
        tmp_path,
        [
            {"summary": {"macros": {"energy": 2200}}},
            profile(**{"targets.custom.energy.target": "2400.0"}),
        ],
    )

    assert client.get_energy_target(day) == {
        "date": "2026-12-13",
        "effective_target_kcal": 2200,
        "saved_custom_target_kcal": 2400,
    }


def test_get_nutrient_targets_labels_hidden_rows(tmp_path, monkeypatch):
    client, _ = make_cold_client(tmp_path, [targets(**{"307": {"vis": False}})])
    monkeypatch.setattr(
        client,
        "get_nutrient_definitions",
        lambda: {307: {"name": "Sodium", "unit": "mg"}},
    )
    monkeypatch.setattr(server, "_client", client)

    result = asyncio.run(server.get_nutrient_targets()).model_dump()

    sodium = next(row for row in result["targets"] if row["id"] == 307)
    assert sodium == {
        "id": 307,
        "name": "Sodium",
        "unit": "mg",
        "category": None,
        "default_target": None,
        "default_source": None,
        "trackable": None,
        "has_target_row": True,
        "min": 1500,
        "max": 2300,
        "visible": False,
        "vis": False,
        "custom": False,
    }


@pytest.mark.parametrize(
    ("updates", "expected"),
    [
        ({"minimum": 1800}, {"min": 1800, "vis": True, "custom": True}),
        ({"visible": False}, {"min": 1500, "vis": False, "custom": False}),
    ],
)
def test_update_nutrient_preserves_omitted_fields(tmp_path, updates, expected):
    client, state = make_cold_client(
        tmp_path, [targets(), OK, targets(**{"307": expected})]
    )

    result = client.update_nutrient_targets(307, **updates)

    assert result == {"id": 307, "max": 2300, **expected}
    written = state["payloads"][1]
    assert {key: written[key] for key in ("id", "min", "max", "vis", "cus")} == {
        "id": 307,
        "min": expected["min"],
        "max": 2300,
        "vis": expected["vis"],
        "cus": expected["custom"],
    }


@pytest.mark.parametrize(
    ("nutrient_id", "changes", "message"),
    [
        (307, {"minimum": 2500}, "must not exceed"),
        (307, {"maximum": float("inf")}, "finite"),
        (99999, {"visible": True}, "No configured"),
        (205, {"minimum": 33}, "macro or energy settings"),
        (208, {"minimum": 1000}, "macro or energy settings"),
    ],
)
def test_update_nutrient_rejects_bad_writes(tmp_path, nutrient_id, changes, message):
    client, state = make_cold_client(tmp_path, [targets()])

    with pytest.raises(CronometerError, match=message):
        client.update_nutrient_targets(nutrient_id, **changes)
    assert not any("id" in payload for payload in state["payloads"])


def test_update_nutrient_detects_unverified_write(tmp_path):
    client, _ = make_cold_client(tmp_path, [targets(), OK, targets()])

    with pytest.raises(CronometerError, match="did not read back"):
        client.update_nutrient_targets(307, maximum=2100)


def test_total_carbs_updates_both_stores_independently_of_net_carbs(tmp_path):
    new_prefs = profile(
        **{"targets.fixed.total.carbs": "42.0", "targets.fixed.total.carbs.max": "42.0"}
    )
    new_rows = targets(**{"205": {"min": 42, "max": 42, "custom": True}})
    client, state = make_cold_client(
        tmp_path,
        [profile(), targets(), OK, OK, new_prefs, OK, new_rows, new_prefs, new_rows],
    )

    result = client.set_macro_targets(total_carbs_g=42)

    assert result["total_carbs_g"] == 42
    assert result["net_carbs_g"] == 30
    assert result["rows"]["total_carbs_g"] == {"min": 42, "max": 42}
    assert [p["key"] for p in state["payloads"] if "key" in p] == [
        "targets.fixed.total.carbs",
        "targets.fixed.total.carbs.max",
    ]


def test_set_macro_mode_is_idempotent_and_verifies_write(tmp_path):
    ratios = profile(macroIndex="6")
    client, state = make_cold_client(tmp_path, [profile(), OK, ratios, ratios])

    assert client.set_macro_mode("macro_ratios") == {"macro_mode": "macro_ratios"}
    assert client.set_macro_mode("macro_ratios") == {"macro_mode": "macro_ratios"}
    assert [(p["key"], p["val"]) for p in state["payloads"] if "key" in p] == [
        ("macroIndex", "6")
    ]
