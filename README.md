# cronometer-api-mcp

<!-- mcp-name: io.github.rwestergren/cronometer-api-mcp -->

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://opensource.org/licenses/MIT)
[![CI](https://github.com/rwestergren/cronometer-api-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/rwestergren/cronometer-api-mcp/actions/workflows/ci.yml)
[![Build Docker image](https://github.com/rwestergren/cronometer-api-mcp/actions/workflows/docker.yml/badge.svg)](https://github.com/rwestergren/cronometer-api-mcp/actions/workflows/docker.yml)
[![PyPI](https://img.shields.io/pypi/v/cronometer-api-mcp.svg)](https://pypi.org/project/cronometer-api-mcp/)

> **Hosted version for Claude.ai, ChatGPT, and Grok coming soon.** [**Join the waitlist →**](https://tally.so/r/A7WVge?ref=cronometer-api-mcp)

An [MCP (Model Context Protocol)](https://modelcontextprotocol.io/) server for [Cronometer](https://cronometer.com/) nutrition tracking, built on the reverse-engineered mobile REST API.

Unlike [cronometer-mcp](https://github.com/cphoskins/cronometer-mcp), which takes a comprehensive GWT-RPC approach against Cronometer's web backend, this server talks to the same JSON REST API used by the Cronometer Android app -- with clean payloads and stable, versioned endpoints.

## Features

- **Food log** -- diary entries with food names, amounts, meal groups
- **Nutrition data** -- daily macro/micro totals and nutrition scores with per-nutrient confidence
- **Food search** -- search the Cronometer food database, get detailed nutrition info
- **Diary management** -- add/remove entries, copy days, mark days complete
- **Custom foods** -- create foods with custom nutrition data
- **Macro targets** -- read weekly schedule and saved templates
- **Fasting** -- view history and aggregate statistics
- **Biometrics** -- weight, body fat, heart rate, and other tracked metrics over a date range

## Quick Start

### 1. Install [uv](https://docs.astral.sh/uv/)

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### 2. Set credentials

```bash
export CRONOMETER_USERNAME="your@email.com"
export CRONOMETER_PASSWORD="your-password"
```

#### Optional: two-factor authentication

If the account has two-factor authentication enabled, `/api/v2/login`
answers `TOTP_CODE_REQUIRED` unless the request carries the current 6-digit
code. Give the server the base32 key that Cronometer showed when 2FA was set
up (the same key you scanned into your authenticator app) and it derives the
code itself at every login (RFC 6238, SHA-1, 30 s period):

```bash
export CRONOMETER_TOTP_SECRET="ABCD EFGH IJKL MNOP QRST UVWX YZ23 4567"
```

Spaces and lowercase are fine. Leave it unset for accounts without 2FA.

#### Optional: override the account timezone

Diary entries are stamped in your Cronometer account's timezone, which the
server reports at login. If that zone is wrong (for example, an older build
had reset it) you can force a specific IANA zone without changing your account
settings:

```bash
export CRONOMETER_ACCOUNT_TZ="America/Los_Angeles"
```

When set, this takes precedence over both the value reported at login and any
cached session, so it also overrides a stale cached timezone.

#### Optional: limit the exposed tools

By default every tool is registered. To expose only some of them, for example
when the server is hosted for a client that should log food but never delete
recipes or custom foods, list the allowed tool names, comma-separated:

```bash
export CRONOMETER_MCP_TOOLS="search_foods,get_food_details,add_food_entry,get_food_log"
```

All other tools are removed at startup, so they appear neither in `tools/list`
nor as callable tools. An unknown name in the list stops the server with an
error that names it. A value with commas but no tool names also stops the
server. Leave the variable unset or blank for the full tool set.

### 3. Configure your MCP client

`uvx` downloads and runs the server on demand -- no separate install step.

#### OpenCode (`opencode.json`)

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "cronometer": {
      "type": "local",
      "command": ["uvx", "cronometer-api-mcp"],
      "environment": {
        "CRONOMETER_USERNAME": "{env:CRONOMETER_USERNAME}",
        "CRONOMETER_PASSWORD": "{env:CRONOMETER_PASSWORD}",
        "CRONOMETER_TOTP_SECRET": "{env:CRONOMETER_TOTP_SECRET}",
        "CRONOMETER_ACCOUNT_TZ": "{env:CRONOMETER_ACCOUNT_TZ}"
      },
      "enabled": true
    }
  }
}
```

#### Claude Desktop (`claude_desktop_config.json`)

```json
{
  "mcpServers": {
    "cronometer": {
      "command": "uvx",
      "args": ["cronometer-api-mcp"],
      "env": {
        "CRONOMETER_USERNAME": "your@email.com",
        "CRONOMETER_PASSWORD": "your-password",
        "CRONOMETER_TOTP_SECRET": "your-base32-key",
        "CRONOMETER_ACCOUNT_TZ": "America/Los_Angeles"
      }
    }
  }
}
```

## Available Tools

### Food Log & Nutrition

| Tool | Description |
|------|-------------|
| `get_food_log` | Diary entries for a date, each enriched with food name, source, serving measure/count, that food's per-entry nutrient contribution, and the diary group (meal slot) it sits in, plus an energy_summary (target/consumed/remaining kcal) and a nutrition_summary of consumed totals for every tracked nutrient. `detail="compact"` returns a small object per entry instead of the nutrient arrays, and `food_id` narrows the entries to one food |
| `get_daily_nutrition` | Consumed macro and micronutrient totals for every nutrient tracked in Cronometer |
| `get_nutrition_scores` | Category scores (Vitamins, Minerals, etc.) with per-nutrient consumed amounts and confidence levels |

### Food Search & Details

| Tool | Description |
|------|-------------|
| `search_foods` | Search the Cronometer food database by name |
| `get_food_details` | Full nutrition profile and serving sizes for a food |
| `get_my_foods` | List your custom foods, recipes, and saved meals from My Foods |
| `get_recent_foods` | List remembered foods and their servings in the app's Most Recent order |
| `get_frequent_foods` | Rank the same foods by Cronometer's frequency counter |

### Diary Management

| Tool | Description |
|------|-------------|
| `get_diary_groups` | The account's diary groups (meal slots) and their names, for interpreting the group in each entry's `order` |
| `add_food_entry` | Log a food serving to the diary, optionally at a given time of day |
| `update_food_entry` | Change a logged entry's amount or measure, or move it to another diary group |
| `remove_food_entry` | Remove one or more diary entries: foods, exercises, notes or biometrics |
| `add_custom_food` | Create a custom food with specified nutrition and optional barcodes |
| `update_custom_food` | Edit a custom food in place: name, nutrition, serving size, or barcodes |
| `delete_custom_food` | Retire a custom food so it leaves search and the Custom Foods list (existing diary entries are kept) |
| `delete_recipe` | Delete a recipe or saved meal: retired by default (diary entries are kept), or permanently, which also removes the diary entries that logged it |
| `add_recipe` | Create a recipe from existing foods referenced by ID and gram weight |
| `update_recipe` | Edit a recipe in place: name, ingredients and amounts, serving size, or notes; nutrition is recalculated |
| `import_recipe` | Create a recipe from a free-text ingredient list; Cronometer matches each line to a database food and converts the amount to grams |
| `copy_day` | Copy all entries from the previous day |
| `mark_day_complete` | Mark a diary day as complete or incomplete |
| `add_note` | Add a note to a diary day, optionally at a given time of day |
| `update_note` | Replace the text of a diary note |

### Targets & Tracking

| Tool | Description |
|------|-------------|
| `search_activities` | Find activities to log as exercise, by name |
| `add_exercise` | Log an exercise with its duration and calories burned |
| `get_macro_targets` | Current macro mode, fixed-gram targets, weekly weight-change rate, macro split, weekly schedule and saved templates |
| `set_macro_targets` | Set protein, fat, net-carb or total-carb targets in grams, the weekly weight-change rate, or the sodium range |
| `set_macro_mode` | Switch between Fixed Targets and Macro Ratios or select total/net carbs without changing saved grams or ratios |
| `set_macro_split` | Set the protein / carbs / fat split in percent of energy |
| `get_nutrient_targets` | Read the entire nutrient catalog and overlay configured bounds, visibility and customization |
| `set_nutrient_targets` | Update one or more existing nutrient targets by name or ID |
| `update_nutrient_targets` | Compatibility tool: update one target by ID |
| `get_energy_target` | Read today's effective diary calorie target and the separately saved custom calorie setting |
| `get_energy_settings` | Read saved energy preferences and today's calculated energy breakdown |
| `set_energy_settings` | Update verified energy preferences without changing unrelated settings |
| `get_weight_goal` | Read the dated weight, target, weekly rate and an estimated energy adjustment |
| `set_weight_goal` | Update target weight and/or weekly rate, verifying both native weight mirrors |
| `update_weight_goal` | Compatibility tool: set the native weekly rate in lb/week |
| `get_fasting_history` | Fasting history within a date range |
| `get_fasting_stats` | Aggregate fasting statistics |
| `list_biometrics` | List trackable biometric metrics and their units |
| `get_biometrics` | Biometric time series (e.g. weight, body fat) within a date range |
| `add_biometric` | Record a biometric reading such as a weight or body fat |

All date parameters use `YYYY-MM-DD` format and default to today when omitted.

### Nutrition targets and energy settings

Read the current values, show the proposed changes, then obtain explicit
user approval before passing `confirmed: true`. This applies to the existing
`set_macro_targets`, `set_macro_split`, `update_nutrient_targets`, and
`update_weight_goal` tools as well. Their existing argument names and text
response fields remain available. The new tools return MCP structured output
with a JSON text copy for older clients.

| Tool | Input |
| --- | --- |
| `get_nutrient_targets` | `{}`. Includes catalog-only and hidden nutrients. Each entry has `id`, `name`, `category`, `unit`, `min`, `max`, `default_target`, `default_source`, `custom`, `visible`, `trackable`, and `has_target_row`. |
| `set_nutrient_targets` | `targets` (1–50 entries) and `confirmed`. Each entry accepts exactly one of `nutrient` (name, alias, or integer ID) and `nutrient_id` (integer), plus optional `min`, `max`, `unit`, `visible`, or `reset`. `reset: true` cannot be combined with edits. |
| `get_energy_settings` | `{}`. Returns `configured` profile values and a separate `calculated` diary section. |
| `set_energy_settings` | Optional `include_exercise_energy`, `baseline_activity_level`, `weekly_weight_change_native`, and `confirmed`. Accepted but currently unsupported: `energy_target_kcal`, `fixed_energy_target_enabled`, `custom_bmr_kcal`, `include_tracker_activity`. |
| `set_macro_mode` | Optional `mode` (`fixed_targets`, `macro_ratios`, `keto_calculator`) and/or `carb_tracking` (`total_carbs`, `net_carbs`), plus `confirmed`. `keto_calculator` returns `unsupported`. |
| `get_weight_goal` | `{}`. Returns dated recorded weight, absolute goal, weekly rate and the diary's reported surplus alongside an estimated adjustment. |
| `set_weight_goal` | Optional `target_body_weight`, `target_weight_unit` (`kg` or `lb`, default: account display unit), `weekly_weight_change_native` (lb/week), `weekly_weight_change_kg` (kg/week), `mode` (`maintain`, `gain`, `lose`), and `confirmed`. Pass at most one weekly-rate field. |

Example request to `set_nutrient_targets`:

```json
{
  "targets": [
    {"nutrient": "fiber", "min": 38, "unit": "g"},
    {"nutrient": "saturated_fat", "max": 10, "unit": "g"},
    {"nutrient": "vitamin_c", "min": 200, "unit": "mg"}
  ],
  "confirmed": true
}
```

An example success response for a single fiber update:

```json
{
  "status": "success",
  "requested": {"targets": [{"nutrient": "fiber", "min": 38, "unit": "g"}]},
  "previous": {"nutrient:291": {"min": 25, "max": null, "visible": true, "custom": false}},
  "persisted": {"nutrient:291": {"min": 38, "max": null, "visible": true, "custom": true}},
  "verification": "verified",
  "warnings": [],
  "unsupported_fields": {},
  "partial_failures": []
}
```

- Names are resolved against Cronometer's catalog; use the ID where names are
  ambiguous. Use the catalog unit or a compatible mass unit (`kg`, `g`, `mg`,
  `µg`, `ug`, or `mcg`). IU is not converted into mass. Bounds must be finite,
  nonnegative, and an updated lower bound cannot exceed the upper bound.
  Omitted or null bounds and visibility stay unchanged. `default_target` is
  the catalog reference intake (`catalog_rdi`) when available, not an
  account-specific default. Reset on a non-custom row is a no-op; resetting a
  customized row or creating a missing row is unsupported.
- Fixed protein, fat, total-carb and net-carb bounds require Fixed Targets.
  Both the target row and the corresponding profile bounds are verified.
  Switching to Fixed Targets requires compatible saved grams and matching
  target rows. Switching to Macro Ratios requires valid saved ratios.
  Global macro and energy changes are blocked if an active override schedule
  or selected template could make those changes misleading. Schedules and
  templates can still be read with `get_macro_targets`.
- Baseline presets are `no_activity`, `sedentary`, `lightly_active`,
  `moderately_active`, and `very_active` (multipliers 0, 0.2, 0.375, 0.5,
  and 0.9). Changing a custom/unrecognized baseline is unavailable.
  `{"baseline_activity_level":"sedentary","include_exercise_energy":false,"confirmed":true}`
  updates both preferences and returns a fresh diary calculation when
  available. A stored custom calorie target does not establish that it is
  active. To set a fixed target, use
  [Custom Energy Target](https://support.cronometer.com/hc/en-us/articles/360060064432-Weight-Goal-or-Custom-Energy-Target)
  in Cronometer. The MCP does not approximate a fixed target by changing the
  weekly goal. The Garmin import flag and tracker calories are reported
  separately from the unverified generic tracker-inclusion setting.
- `{"target_body_weight":73,"target_weight_unit":"kg","confirmed":true}`
  updates `wgkg` in kilograms and `wg` in the account's display unit without
  changing the weekly rate. Cronometer stores `weightGoal` in **lb/week**,
  independent of display units; the supported range is ±2 lb/week. It uses
  1 lb = 0.45359237 kg for conversion. `maintain` sets the rate to zero;
  `gain` or `lose` needs a compatible signed rate, using the existing rate
  if none is supplied. The energy estimate uses about 500 kcal/day per
  lb/week; it is not the diary's actual surplus and may not apply in fixed
  energy mode.

The mobile API writes individual rows and preferences, not atomic batches.
The MCP validates the request against the current account state before
writing. `unsupported` and `invalid` mean no writes were attempted. On an
ambiguous write it reads back the state before deciding whether to stop or
restore. `restored` means the previous snapshot was verified; `mismatch`
means at least one value differs, and `unknown` means readback failed.
Restoration only touches values still matching a value the MCP tried to write.
On explicit session rejection the MCP can reauthenticate; it does not replay
ambiguous writes. The HTTP client bounds individual requests, and cancellation
stops additional writes at the next checkpoint. An in-flight request may
complete, so reconciliation and safe restoration can continue after cancellation.

### Diary groups

`add_food_entry`, `add_note`, and `add_exercise` accept `diary_group="auto"`
or an enabled group name from `get_diary_groups`. Names match ignoring case
and whitespace, in any language. Group 0 and Uncategorized are writable;
duplicate enabled names must be made distinct in Cronometer.

`"auto"` requires unique enabled groups named Breakfast, Lunch, Dinner, and
Snacks, in any positions. It picks by the entry's time in the account timezone
(`time=` for food and notes, or now). If any of those names is missing,
disabled, or ambiguous, choose an explicit group name. Missing profile prefs
use compatibility defaults; explicit names and visibility flags take precedence.

Python client callers: omit `diary_group` or pass `None` for automatic selection.
An integer, including `0`, always selects that actual group number.

### Relative dates and recent days

`get_food_log`, `get_daily_nutrition`, and `get_nutrition_scores` also accept
`"today"`, `"yesterday"`, and `"N days ago"` as their `date`. These are resolved
at call time using your Cronometer account timezone, so Claude can pass relative
inputs without relying on dates from earlier in a long conversation.

`get_food_log` and `get_daily_nutrition` accept `days` (1–31, default 1), counting
back from the inclusive end `date`:

```python
get_food_log(date="yesterday")
get_nutrition_scores(date="3 days ago")
get_daily_nutrition(days=3)  # Last 3 days, including today
get_daily_nutrition(date="yesterday", days=3)  # Previous 3 complete calendar days
get_food_log(days=7)  # Recent meals, including today
```

For “my calories the last few days,” use `get_daily_nutrition(days=3)`.
Single-day responses retain their existing shape. Multi-day responses contain
`start_date`, `end_date`, and a `days` list of daily results, oldest first.
Returned dates are always concrete `YYYY-MM-DD` values.

## Transport

stdio only. For remote/hosted use, the stdio server is wrapped by
[supergateway](https://github.com/supercorp-ai/supergateway) (see `Dockerfile`),
which owns the HTTP listener and exposes MCP streamable-HTTP at `/mcp`. The
server has **no built-in authentication** — any remote deployment must sit
behind an authenticating gateway or reverse proxy.

## Development

For local development, copy `.env.example` to `.env` and fill in your credentials:

```bash
cp .env.example .env
# edit .env
uv run cronometer-api-mcp
```

The CLI auto-loads `.env` on startup (dev convenience only). Real environment variables always win over `.env`, so production deployments and MCP client `env` blocks are unaffected.

### Releases

Open **Actions → Release → Run workflow**, select **main**, and choose **patch**
(default), **minor**, or **major**. CI must have passed for the selected commit;
if it is still running, wait for it to finish before starting the release.

The workflow increments the highest stable `vX.Y.Z` tag, tags the selected commit,
and creates a GitHub Release with generated notes. Prerelease tags are ignored.
For example, `v0.2.7` becomes `v0.2.8` for a patch or `v0.3.0` for a minor release.
Release runs are serialized, and an already-released commit cannot be released again.

The release workflow then dispatches **Publish to PyPI** (including the MCP Registry)
and **Build Docker image** at the new tag. Check their separate runs for publishing
completion; a successful Release run only confirms they were dispatched. Version
fields in `pyproject.toml` and `server.json` are set from the tag during publishing.

This uses the built-in `GITHUB_TOKEN` and existing OIDC publishing configuration;
no PAT or GitHub App is needed. Explicit dispatch is necessary because releases
created with `GITHUB_TOKEN` do not trigger `release: published` workflows.

If dispatch or publishing fails, rerun the failed jobs in that workflow run rather
than starting a new release. Existing PyPI uploads are skipped on retry so an MCP
Registry failure can be retried. Manually published GitHub Releases also continue
to trigger publishing.

## How It Works

This server communicates with `mobile.cronometer.com` -- the same REST API used by the Cronometer Android/Flutter app. The API was reverse-engineered through:

1. Static analysis of `libapp.so` (Dart AOT snapshot) from the APK to discover endpoint names
2. Traffic interception via Frida + mitmproxy to capture exact request/response formats
3. Trial-and-error against the live API to confirm payload shapes

The API uses two protocols:

- **v2 (`POST /api/v2/*`)** -- JSON-body auth, used for most operations (food search, diary read/write, nutrition, fasting, macros, biometrics)
- **v3 (`DELETE /api/v3/user/{id}/*`)** -- Header-based auth (`x-crono-session`), used for diary entry deletion

Recipe import is the one asynchronous operation: `import_recipe` returns a job id, and `poll_async_result` is polled until the server reports 100% progress and attaches the parsed ingredients.

## Python API

You can use the client directly:

```python
from cronometer_api_mcp.client import CronometerClient
from datetime import date

client = CronometerClient()

# Search for foods
results = client.search_food("chicken breast")

# Get food details
food = client.get_food(results[0]["id"])

# Log a serving
client.add_serving(
    food_id=food["id"],
    measure_id=food["defaultMeasureId"],
    grams=200,
)

# Get today's diary
diary = client.get_diary()

# Import a recipe from a free-text ingredient list
recipe = client.import_recipe("one hot dog\nketchup\nbun")
print(recipe["food_id"], recipe["ingredients"])

# Parse without saving, to review the matches first
preview = client.import_recipe("2 tbsp olive oil\n200g chicken", save=False)

# Get nutrition scores
scores = client.get_nutrition_scores()
```

## License

MIT

## Nutrition settings capability matrix

| Operation | Status | Coverage |
| --- | --- | --- |
| Nutrient catalog and saved targets | Fully implemented | All entries returned by Cronometer, joined with their saved rows; missing values are `null`. |
| Single and batch nutrient edits | Fully implemented for existing rows | Bounds, visibility, unit conversion, readback, and best-effort restoration. |
| Reset or create a nutrient target | Partial | An existing non-custom row is already reset. Personalized default restoration and creation of a missing row are unavailable. |
| Energy configuration | Partial | Reads saved inputs, effective target, calculated BMR and expenditure components. Writes exercise inclusion, preset baseline activity, and an explicitly requested weekly rate. |
| Fixed calorie target, fixed/dynamic switch, custom BMR, generic tracker inclusion | Unavailable for writes | Use Cronometer. The MCP reports known saved inputs or separate diary components without inferring activation or BMR method. |
| Fixed Targets, Macro Ratios, total/net carbs | Fully implemented for supported account configurations | Validates saved values and blocks writes when a schedule or active template can override them. |
| Keto Calculator | Unavailable for switching | The MCP does not guess the native mode and supporting settings. |
| Weight goal | Fully implemented for existing native preferences | Dated recorded weight, absolute goal, signed weekly rate, gain/lose/maintain, unit conversion, and estimated energy adjustment. |
| Macro schedules and templates | Partial | Read via `get_macro_targets`; write in Cronometer. |
