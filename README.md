# 🏠 Home Assistant Electrolux Custom Integration

<p align="center">
  <a href="https://github.com/TTLucian/ha-electrolux/releases/latest"><img src="https://img.shields.io/github/v/release/TTLucian/ha-electrolux?style=for-the-badge" /></a>
  <a href="https://raw.githubusercontent.com/TTLucian/ha-electrolux/main/LICENSE"><img src="https://img.shields.io/badge/license-MIT-green?style=for-the-badge" /></a>
  <a href="https://www.home-assistant.io/integrations/marketplace/"><img src="https://img.shields.io/badge/Home%20Assistant-Marketplace-41BDF5.svg?style=for-the-badge" alt="Home Assistant Marketplace" /></a>
  <a href="https://github.com/TTLucian/ha-electrolux/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/TTLucian/ha-electrolux/ci.yml?style=for-the-badge" /></a>
  <a href="https://github.com/TTLucian/ha-electrolux#%E2%80%8D-status-update"><img src="https://img.shields.io/badge/Development-Slowed-yellow?style=for-the-badge" /></a>
</p>

<p align="center">
  <a href="https://ko-fi.com/ttlucian"><img src="https://img.shields.io/badge/Ko--fi-Donate-ff5f5f?style=for-the-badge&logo=ko-fi&logoColor=white" alt="Ko-fi" /></a>
</p>

# 📖 Description

A comprehensive Home Assistant integration for Electrolux appliances using the official Electrolux Group Developer API. This integration provides real-time monitoring and control of Electrolux and Electrolux-owned brand appliances including AEG, Frigidaire, and +home.

**Key Features:**
- ✅ Real-time appliance status updates via Server-Sent Events (SSE)
- ✅ Command-authority and stale REST protection so successful writes are not reverted by delayed snapshots
- ✅ Immediate sibling updates for shared command/report values such as purifier fan speed
- ✅ Remote control with translated errors and evidence-backed model/capability safety guards
- ✅ Automatic model detection from Product Number Codes (PNC) plus runtime appliance discovery
- ✅ Capability-driven entity creation with rich model catalogs and report-only state companions
- ✅ Native Home Assistant entities for purifiers, dehumidifiers, hoods, ovens, climate devices and robot vacuums
- ✅ Robot room/area cleaning, including Gordias and Cybele memory-map rooms
- ✅ Capability-driven C/F routing and explicit command-to-reported path mapping
- ✅ Comprehensive sensor coverage (temperatures, states, diagnostics)
- ✅ Control entities (buttons, switches, numbers, selects)
- ✅ Multi-language support
- ✅ Robust error handling and connection management

**⚠️ Disclaimer:** This Home Assistant integration was not made by Electrolux. It is not official, not developed, and not supported by Electrolux.

## Why Electrolux Custom alongside the official integration?

Home Assistant 2026.12+ includes an official Electrolux integration. It is a good choice for Core-supported setups whose appliances fit the SDK's curated appliance classes. Electrolux Custom uses the same Electrolux Developer API and SDK, but deliberately goes further where real diagnostics, API traces, and model testing expose cases that a generic typed integration cannot safely infer.

The following comparison is based on the official Home Assistant 2026.12 integration source and Electrolux Custom v4.1.0. It is not a claim that the official integration lacks every capability below:

| Area | Official Home Assistant integration | Electrolux Custom strength |
|---|---|---|
| Entity coverage | Curated entities built around supported SDK appliance classes | Capability-driven entities across all appliance types, enriched with real diagnostic catalogs, report-only state, units, icons, names, and categories |
| State synchronization | SSE updates plus a coordinator refresh after commands | Bounded command authority, ordered SSE/REST reconciliation, stale snapshot protection, optimistic updates, and targeted sibling refresh |
| Command/report differences | Primarily follows typed SDK mappings | Explicit separation of outbound command path and canonical reported path, including model-specific aliases such as Fuji `FanSpeed` / `Fanspeed` |
| Trigger metadata | Base capability helpers drive the supported typed entities | Shared recursive trigger evaluation/action infrastructure plus targeted consumers and fail-closed model behavior; unsupported precedence remains conservative rather than guessed |
| Payload safety | Narrow SDK builders for supported operations | Preserves verified legacy/DAM payload differences, reconstructs full laundry selections where required, and blocks only exact proven-destructive requests |
| Model-specific API limitations | Relies on normal API validation | Keeps state readable while preventing exact commands known to fail or corrupt state, such as verified CA flap and Fuji humidity/firmware combinations |
| Native appliance surfaces | Fan, humidifier, light, vacuum, climate and other Core entities for supported SDK classes | Native dehumidifier, purifier, oven/cavity and hood-light behavior with diagnostic-driven controls, compatibility routing and additive entities |
| Diagnostics and recovery | Standard Core setup and coordinator behavior | Broader cloud diagnostics, SSE liveness/reconnect work, exact config-entry identity checks, security filtering, and repair-friendly failure paths |

The official integration and Electrolux Custom can coexist because they use different Home Assistant domains. They must use independently generated API access/refresh token pairs: Electrolux refresh tokens are single-use, so sharing one pair can invalidate one integration when the other refreshes it.

Use the official integration when you prefer its narrower Core-supported surface and it already covers your appliance. Use Electrolux Custom when you need broader model coverage, report-only sensors, model-specific command/state fixes, stronger stale-state handling, or faster diagnostic-driven compatibility fixes.

## 🔌 Supported Devices

**All Electrolux Group appliances connected via the official app should work with this integration.** Every connected appliance will have entities created dynamically from whatever the API reports — at minimum including connectivity state, software version, and network interface.

### How entity creation works

Electrolux appliances communicate two separate things to the cloud:

- **Capabilities** — what the appliance *can do*: the controls, modes, and settings it exposes. These are its documented features and are used to create controllable entities.
- **Reported state** — a snapshot of *everything* happening right now: sensor readings, error flags, firmware version, internal counters, signal strength, raw log values, device IDs…

The integration creates entities from capabilities automatically. Reported state, however, is a very noisy dump — most of it has no business being a Home Assistant entity (firmware strings, raw counters, internal IDs, etc.). For values that only appear in reported state and not in capabilities — like air quality sensors on some purifier models — the integration needs an explicit **catalog entry** to know what unit and device class to assign them. Without that, it can't tell whether a numeric value is a temperature in °C, a counter, or something else entirely.

The catalog is what bridges the gap: it tells the integration which reported state values are meaningful, what unit and device class they should have, and what icon and friendly name to display. This is why **diagnostics files are so valuable** — they contain both the capabilities schema and a real reported state snapshot, giving everything needed to build accurate catalog entries for a new appliance.

Full catalog support means the integration has been tested against real diagnostic data for that model — providing correct `device_class`, units, icons, and entity categories for all available entities. Without a catalog entry, entities are still created for everything the API reports as capabilities but appear as generic sensors with no device class, unit, icon, or friendly name. Sensors that only appear in reported state and are not in capabilities will be missing entirely until a catalog entry is added.

This is not just a design choice of this integration — it mirrors how the official Electrolux SDK itself works. The SDK's `is_feature_supported()` always checks against the capabilities response, never against the reported state. A value that appears only in the reported state but not in capabilities is treated as unsupported by the SDK, and therefore invisible to the integration unless an explicit catalog entry is built from real diagnostic data.

As a concrete consequence: temperature (`Temp`) and humidity (`Humidity`) sensors on air purifiers, and values like measured load weight (`measuredLoadWeight`), optisense load weight (`fcOptisenseLoadWeight`), or UI/mainboard software versions (`applianceUiSwVersion`, `applianceMainBoardSwVersion`) on washing machines and many others, all appear **only** in the reported state — none of them are listed in that appliance's capabilities. Without a real diagnostics file to prove they exist and reveal their data type, the integration cannot create those entities at all.

> 📎 **Help improve support for your appliance — but only when there's something to report.** Diagnostics are required **only if something is not working** (that is what the issue templates expect): entities missing, values wrong, or controls that do nothing. In that case, values present only in reported state stay invisible without a real diagnostics file — the SDK itself only surfaces a property if it appears in capabilities — so download your diagnostics from **Settings → Devices & Services → Electrolux Custom → three-dot menu → Download diagnostics** and [open a GitHub issue](https://github.com/TTLucian/ha-electrolux/issues) with the file attached. The one exception: appliance types listed under [Diagnostics Wanted](#-diagnostics-wanted), where a sample is wanted even if everything works. **If everything works as expected, no diagnostics are needed and there is no issue to open.**

### ✅ Fully Catalog-Supported Models (verified from diagnostic samples)

The table below lists all appliance types and the known-tested diagnostic samples that have shaped the catalog. All appliance types in the **Full** column receive entity enrichment (device class, unit, icon, entity category) and have been tested against real diagnostic data. Types marked **Catalog (unverified)** have a catalog built from the SDK's internal API mappings that has never been tested against real hardware — submit diagnostics to verify them.

| Type | Appliance | Status | Known-Tested Samples / Models |
|------|-----------|--------|-------------------------------|
| `OV` | Oven | Full | `OV-944188304`, `OV-944188772`, `OV-944066813`, `OV-940321501` |
| `SO` | Structured Oven | Full | `SO-944035035`, `SO-944005079` |
| `CR` | Combi Refrigerator | Full | `CR-925060324`, `CR-925060677`, `CR-925061028` |
| `WM` | Washing Machine | Full | `WM-914501009`, `WM-914501128`, `WM-914501308`, `WM-914505603`, `WM-914505614`, `WM-914550478`, `WM-914550687`, `WM-914550951`, `WM-914580416`, `WM-914915144`, `WM-914922134`, `WM-914922290`, `WM-914922311` |
| `WD` | Washer Dryer | Full | `WD-914611000`, `WD-914611500`, `WD-914611703` |
| `TD` | Tumble Dryer | Full | `TD-916002187`, `TD-916098401`, `TD-916098618`, `TD-916098759`, `TD-916099548`, `TD-916099949`, `TD-916099971`, `TD-916900511` |
| `AC` / `CA` / `Azul` / `Bogong` / `Panther` / `Telica` | Air Conditioner | Full (`AC`, `Bogong`, `Telica` verified) | `AC-910280820`; `Bogong` — `VM211_A_04.43.06_BOGONG` (3 units, AU) — see [Bogong device notes](docs/devices/bogong.md); `Telica` — `Telica-950011709`, `Telica-950011775` (#199) — `CA`/`Azul`/`Panther` unverified, [submit yours](https://github.com/TTLucian/ha-electrolux/issues) |
| `DAM_AC` | DAM Air Conditioner | Catalog *(unverified)* | No samples — [submit yours](https://github.com/TTLucian/ha-electrolux/issues) |
| `DW` | Dishwasher | Full | `DW-911434654`, `DW-911434834`, `DW-911438465`, `DW-911472038`, `DW-911473025` |
| `Muju` / `Verbier` / `PUREA9` / `Fuji` / `WELLA5` / `WELLA7` | Air Purifier | Full (`Muju` / `Verbier` / `PUREA9` verified; `Fuji` diagnostic/reporter verified with one exact API limitation) | `Muju-956006959323006505087076`; `Verbier-950011588246002195087076`; `PUREA9-950011384027000695087076`; `Fuji-950011653` — Fuji state/power/speed behavior is covered and its exact rejected humidity command is guarded; WELLA5/WELLA7 remain unverified, [submit yours](https://github.com/TTLucian/ha-electrolux/issues) |
| `DH` / `Husky` | Dehumidifier | Full (`DH` + `Husky` verified) | `DH-950133061` (Frigidaire FGAC5044W1, SRAC); `Husky-950011736609073751119313` (Frigidaire FHDD5034Y1, #277) |
| `PUREi9` / `Gordias` / `Cybele` / `700series` | Robot Vacuum | Full | `RVC - Pure i9`; `RVC - Purei9 2`; `Cybele-900402424543002761139298`; `Gordias`/`700series` verified from diagnostics in #149, #159, #228 |
| `HB` | Induction Hob | Full | `HB-949597943` (AEG CCS84779CB, #276) |
| `HD` | Hood / Extractor Fan | Full | `HD-942051563` (issue #211) |

> Appliance types not listed above still have all their entities created dynamically from whatever the API reports in the device capabilities — no entities are suppressed. However, without a catalog entry they appear as generic sensors and controls with no device class, unit, icon, or friendly name. The base catalog (connectivity state, software version, network interface) applies to all appliance types regardless.

### 🔬 Diagnostics Wanted

The following appliance types have catalog entries built from the Electrolux SDK's internal API mappings, but have **never been tested against real hardware**. Capability key names are correct per the SDK, but modes, value ranges, and model-specific differences need verification with real diagnostic JSON files.

> **⚠️ SDK stability note:** The integration uses `electrolux-group-developer-sdk` v0.7.0 or newer. Its API, key names, and appliance constants may change between releases without notice. If something stops working after a package update, the catalog or command logic may need adjusting to match the new SDK version.

If you own one of these appliances, please download your diagnostics from **Settings → Devices & Services → Electrolux Custom → three-dot menu → Download diagnostics** and [open a GitHub issue](https://github.com/TTLucian/ha-electrolux/issues) with the file attached. This is the **one exception** to the rule that diagnostics are required only if something is not working: for the types below, a sample is wanted even if everything works, because it is the single most impactful contribution you can make — a diagnostic file takes 30 seconds to generate and enables full verified support for your appliance type.

| Appliance | Issue title | Status |
|-----------|-------------|--------|
| ❄️ **DAM Air Conditioner** (`DAM_AC`) | `DAM_AC diagnostics — [your model]` | Catalog added in v3.5.6, unverified |
| ❄️ **AC variants** (`CA`, `Azul`, `Panther`) | `AC variant diagnostics — [your type/model]` | Registered in v3.5.6, unverified (`AC`, `Bogong`, `Telica` verified — see above) |
| 💨 **AP variants** (`WELLA5`, `WELLA7`) | `AP variant diagnostics — [your type/model]` | `Muju`, `Verbier`, `PUREA9`, and `Fuji` are verified from diagnostics/reporter evidence; `WELLA5` / `WELLA7` remain unverified |

Washing machines, tumble dryers, dishwashers, washer dryers and ovens are already covered by the current sample set, so no further `WM`, `TD`, `DW`, `WD`, `OV` samples are needed at this time. Upload them only if there are problems with their entities.

### 🔍 Finding Your Model Number

The model number (PNC — Product Number Code) is the key used to identify your appliance in the catalog. It appears in the HA device info panel as **`Model: {type}-{PNC}_{suffix}`** (e.g. ` Model: TD-916099949_00`).

**How to find it:**
1. Go to **Settings → Devices & Services → Electrolux Custom**
2. Click on your appliance device
3. The **Model** field in the device info card shows `Model: {type}-{PNC}_{suffix}` — the number before the `_` is your PNC (e.g. `916099949` from `Model: TD-916099949_00`)

Alternatively, the PNC is visible on the appliance's rating plate (usually inside the door or on the back) and in the official Electrolux app under appliance details.

If your appliance **type** is listed in the table above as **Full**, a new model number of that type already receives full entity enrichment — the catalog is selected by appliance type, not by individual PNC, so there is nothing to submit. **Diagnostics are required only if something is not working**: entities missing, values wrong, or controls that do nothing. In that case, [submit your diagnostics](https://github.com/TTLucian/ha-electrolux/issues) with the issue. If your appliance type is unverified or has no catalog, see [Diagnostics Wanted](#-diagnostics-wanted) — that is the one case where a sample helps even when everything works.

---

## 🌟 Credits

**Maintained by [TTLucian](https://github.com/TTLucian)**

| Contributors | Support Link |
|-------------|-------------|
| [TTLucian](https://github.com/TTLucian) | [<img src="https://storage.ko-fi.com/cdn/kofi5.png?v=3" height="36" alt="Ko-fi">](https://ko-fi.com/ttlucian) |


## 🤝 Contributing

- [netflash](https://github.com/netflash)

- [IvanAlekseev](https://github.com/IvanAlekseev)

- [tanarchytan](https://github.com/tanarchytan)

- [joeblack2k](https://github.com/joeblack2k)

## 📋 Prerequisites

### 🔑 API Credentials Required

This integration requires API credentials from the official Electrolux Developer Portal.

**Note:** The official Electrolux API requires developer credentials obtained through their official developer portal.

#### How to Obtain API Credentials:

1. Visit the [Electrolux Developer Portal](https://developer.electrolux.one/dashboard)
2. Create a free developer account
3. Register a new application
4. Generate your API credentials:
   - **API Key** (Client ID)
   - **Access Token**
   - **Refresh Token**

**⚠️ Important:** Keep your API credentials secure and never share them publicly.

### 📱 Device Setup

All appliances must be:
- Connected to your Electrolux account via the official mobile app
- Properly configured with aliases/names in the app
- Connected to the internet

## 💾 Installation

### 🎯 Home Assistant Marketplace (Recommended)

Starting with Home Assistant 2026.11, the **HA Marketplace** is built into Home Assistant. There is no separate integration to install. The Marketplace uses the existing catalog, so Electrolux Custom is available there without adding a custom repository. See the [Marketplace documentation](https://www.home-assistant.io/integrations/marketplace/) for details.

1. In Home Assistant, go to **Settings** → **Marketplace**
2. Search for "Electrolux Custom" and open its Marketplace page
3. Select **Install**
4. Follow the prompt to set up Electrolux Custom, or add it later under **Settings** → **Devices & services** → **Add integration**
5. Restart Home Assistant if prompted

If you installed integrations through the previous catalog before upgrading to Home Assistant 2026.11, the HA Marketplace takes over automatically and your installed integrations remain in place. Read the [Marketplace transition notes](https://hacs.xyz/docs/marketplace/) for more information.

### 🔧 Manual Installation

1. Download the `custom_components/electrolux_custom/` directory
2. Copy it to your Home Assistant `custom_components` folder
3. Restart Home Assistant

### 🔄 HA 2026.12+ setup

Home Assistant 2026.12 includes an official Electrolux integration under the `electrolux` domain. Electrolux Custom uses `electrolux_custom`, so both integrations can coexist.

Electrolux Custom v4.1.0 does not migrate legacy credentials or registry records. Both integrations use API keys and refresh-token pairs, and sharing one pair can cause one entry to invalidate the other.

1. Keep the official Electrolux entry if you want official integration entities.
2. Identify the old custom entry under **Electrolux Custom** or the former `electrolux` domain. Do not remove the official entry.
3. Remove or disable that old custom entry.
4. Generate a fresh Electrolux Developer credential set for Electrolux Custom.
5. Add **Electrolux Custom** manually and enter its API key, access token, and refresh token.
6. If you use both integrations, give the official entry and Electrolux Custom independent credential sets.
7. Reload or restart Home Assistant, then verify appliances, entities, dashboards, automations, and scenes.

A fresh setup may recreate entity IDs. Update dashboard references if IDs change. Electrolux Custom v4.1.0 can remove an entity-free duplicate `Electrolux Cloud` service device during setup, but it preserves the active device and any device that still owns entities. Do not delete appliance entities or official Electrolux entities as a workaround.

The internal domain uses an underscore because Home Assistant domains may contain lowercase letters, numbers, and underscores, but not hyphens. `electrolux-custom` is therefore presented as **Electrolux Custom**; its technical domain is `electrolux_custom`.

## ⚙️ Configuration

1. In Home Assistant, go to **Settings** → **Devices & Services**
2. Click **Add Integration**
3. Search for "Electrolux Custom"
4. Enter your API credentials:
   - API Key
   - Access Token
   - Refresh Token
5. The integration will automatically discover and add your appliances

New configuration entries are tied to the Electrolux account identified by
their validated access token. The same account cannot be added twice, and
reauth, reconfiguration, options, or repair credentials are rejected when the
available identities prove that the account changed. Existing opaque entries
keep the legacy fallback until both old and replacement tokens expose a
matching stable account identity; only then is the entry migrated.

## ⚠️ Important: Entity Management

**The integration creates ALL entities reported by the Electrolux API, even if they are not useful or not implemented in your appliance's firmware.**

### What This Means For You

After setup, you may see many entities that:
- Have no value or show "unknown" status
- Are not actually implemented in your appliance's firmware
- Are for diagnostic or maintenance purposes that you don't need

**This is intentional behavior.** The integration gives you full visibility into everything the API reports, allowing you to decide what's useful for your needs.

### 🔒 Automatic Security Protection

**The integration automatically blocks dangerous entities that could damage your appliances.**

Certain API-reported entities control low-level system functions that can permanently damage appliance functionality. These are **automatically blocked** and will never be created:

- **Network Interface Commands**: Authorization commands that can unpair your appliance from your account
- **Start Up Commands**: Commands like UNINSTALL that can factory reset the network module

**Examples of blocked entities:**
- `button.oven_network_interface_start_up_command_uninstall`
- `button.[appliance]_network_interface_command_appliance_authorize`
- `button.[appliance]_network_interface_command_user_authorize`

**You won't see these entities** - they are filtered at the code level for your protection. This prevents accidental activation through dashboards, automations, or voice assistants that could:
- Factory reset your appliance
- Break network connectivity permanently
- Unpair the appliance from your account
- Require professional service to restore functionality

The security blacklist is maintained in the codebase and updated as new dangerous entities are discovered.

### Recommended Actions for Other Entities

While dangerous entities are automatically blocked, you may still want to clean up other unnecessary entities:

1. **After initial setup**, review all entities for your appliances
2. **Disable any entities** that:
   - Show "unknown" or empty values consistently
   - Are not relevant to your daily use (diagnostic sensors you don't need)
3. **Keep only the entities you actually need** for monitoring and control

**How to disable entities:**
1. Go to **Settings** → **Devices & Services** → **Entities**
2. Search for your appliance name
3. Click on the entity you want to disable
4. Click the **Disable** button
5. Confirm the action

**Note:** Disabled entities remain in Home Assistant's database but won't be updated or visible in your dashboards. You can re-enable them later if needed.

## 🔌 Supported Appliances

This integration works with Electrolux and Electrolux-owned brands (AEG, Frigidaire, +home) across multiple regions:

- **Europe/Middle East/Africa** (EMEA): My Electrolux Care, My AEG Care, Electrolux Kitchen, AEG Kitchen
- **Asia Pacific** (APAC): Electrolux Life
- **Latin America** (LATAM): Electrolux Home+
- **North America** (NA): Electrolux Oven, Frigidaire 2.0

### 🏷️ Device Types

**🍳 Ovens**
- AEG AssistedCooking series
- Real-time temperature monitoring
- Program control and status
- Safety lock validation
- Multiple cooking programs (Bake, Broil, Convection)
- Food probe monitoring and control
- Delayed start and timers

**🍲 Structured Ovens (SO)** ✨ NEW v3.3.4
- AEG Structured Ovens
- Electrolux Structured Ovens
- **Full dedicated implementation with 40+ entities**
- All standard oven features plus steam-specific controls:
  - Water tank level monitoring
  - Descaling reminders and maintenance alerts
  - Steam programs (FULL_STEAM, STEAM_HIGH, STEAMIFY, MOIST_FAN_BAKING)
  - Water hardness configuration
  - Drip tray detection
- Enhanced UI configuration:
  - Display brightness control (5 levels)
  - Sound volume and key tone settings
  - Language selection (26 languages)
  - Clock display format
- Nested capability structure with upperOven controls
- Real-time temperature and probe monitoring
- Program-specific constraints and safety validation

**❄️ Refrigerators**
- Electrolux UltimateTaste series
- Temperature monitoring and control for fridge, freezer, and extra cavity
- Fast mode control for rapid cooling/freezing
- Appliance mode selection (Normal/Demo/Service)
- Vacation mode and child lock controls (internal/external)
- Ice maker control and monitoring with defrost temperature
- Extra cavity with temperature cloning and fan control
- Filter status monitoring and reset (water and air filters)
- Humidity sensor and reminder time settings
- Cooling valve and defrost routine monitoring
- Door status monitoring for all compartments

**🧺 Washing Machines**
- Electrolux UltimateCare and PerfectCare series
- AEG ÖKOKombi and AbsoluteCare series
- Comprehensive cycle monitoring and control
- Appliance state tracking (IDLE, RUNNING, PAUSED, END_OF_CYCLE, etc.)
- Cycle phase monitoring when reported by the appliance
- Door status and lock control
- Start time scheduling and delayed start
- Time-to-end countdown
- Auto-dosing system with tank configurations and fine-tuning
- Steam level control (OFF, MIN, MED, MAX)
- Spin speed selection (400-1600 RPM)
- Temperature settings (COLD, 20°C-90°C)
- Program selection with per-program configurations
- Extra rinse and end-of-cycle sound options
- Load weight monitoring and optisense results
- Maintenance alerts and diagnostics
- Remote control enablement
- Network interface monitoring (WiFi quality, OTA updates, software version)
- Appliance working time and cycle counters

**🧺💨 Washer Dryers**
- Electrolux UltimateCare and PerfectCare series
- AEG AbsoluteCare series
- Full integrated washing and drying control
- Dry mode toggle with dedicated drying controls
- Drying time selection (0-300 minutes)
- Dryness level selection (CUPBOARD, EXTRA, IRON)
- Wet mode control for specialized washing
- Dual load weight monitoring (washing and drying cycles)
- Integrated wash+dry program cycles
- All washing machine features plus dryer-specific controls
- Fluff drawer maintenance alerts
- Separate drying cycle counters and statistics

**❄️🌡️ Air Conditioners**
- Electrolux air conditioning units
- Full climate control integration with Home Assistant
- Temperature control (16-30°C / 60-86°F) with dual scale support
- Operating modes: AUTO, COOL, HEAT, DRY, FAN
- Fan speed control: AUTO, LOW, MEDIUM, HIGH, QUIET, TURBO
- Swing control: OFF, VERTICAL, HORIZONTAL, BOTH
- Humidity control and monitoring (30-70% range)
- Ambient temperature and humidity sensors
- Power state management with safety validation
- Start/stop/reset command support
- Real-time status monitoring and diagnostics
- Network interface monitoring and OTA updates

**💨 Dryers (Tumble Dryers)**
- Electrolux UltimateCare and PerfectCare series
- AEG AbsoluteCare series
- Comprehensive drying cycle monitoring and control
- Appliance state tracking (IDLE, RUNNING, PAUSED, END_OF_CYCLE, etc.)
- Cycle phase and sub-phase monitoring
- Door status and lock control
- Start time scheduling and delayed start
- Time-to-end countdown
- Drying time selection (0-300 minutes)
- Dryness level selection (CUPBOARD, EXTRA, IRON, AIR_DRY)
- Temperature settings (HIGH, MEDIUM, LOW, REFRESH)
- Program selection with per-program configurations (COTTON, SYNTHETICS, DELICATES, WOOL, etc.)
- Anti-crease protection
- Cycle-phase-aware command gating (Stop/Reset honoured during anti-crease on models that publish `cyclePhase` triggers)
- Load weight monitoring
- Network interface monitoring (WiFi quality, OTA updates, software version)
- Remote control enablement
- Appliance working time and cycle counters
- Fluff filter maintenance alerts and cleaning reminders
- Energy efficiency tracking and statistics

**🍽️ Dishwashers**

- Comprehensive dishwashing cycle monitoring and control
- Appliance state tracking (IDLE, RUNNING, PAUSED, END_OF_CYCLE, etc.)
- Cycle phase and sub-phase monitoring
- Door status and lock control
- Start time scheduling and delayed start
- Time-to-end countdown
- Program selection with per-program configurations (ECO, INTENSIVE, QUICK, GLASS, etc.)
- Extra options (hygiene rinse, extra dry, intensive zones)
- Rinse aid configuration and appliance-reported maintenance alerts
- Alarm conditions such as missing salt or low rinse aid, when reported by the appliance
- Remote control enablement
- Network interface monitoring (WiFi quality, OTA updates, software version)
- Appliance working time and cycle counters
- Error detection and reporting with specific dishwasher error messages

**💨🌿 Air Purifiers** (`A9`, `Muju`, `Verbier`)
- Air quality monitoring (PM1, PM2.5, PM10, TVOC, eCO2)
- Temperature and humidity sensors
- Fan speed control (1–9 levels on A9, 1–5 on Muju/Verbier)
- Work mode selection (Manual / Auto / Power Off / Quiet)
- UI light control
- Safety lock
- Ionizer control
- *Verbier only:* Humidification toggle, target humidity, louver swing, quiet fan schedule, AQI light, water tray level alert, humidification filter tracking, dual filter NFC tag sensors

**💧 Dehumidifiers** (`DH`, `Husky`)
- Native Home Assistant dehumidifier entity with power, current humidity, target humidity and operating mode control
- Humidity monitoring and target humidity control
- Running and stop time scheduling
- Clean air mode, fan speed and operating mode selection
- Water bucket level monitoring and filter state alerts
- Display light control and power on/off

**🤖 Robot Vacuums** (`PUREi9`, `Gordias`, `Cybele`, `700series`)
- Battery, charging status and robot state (cleaning, docked, error, going home…)
- Start/pause/stop and return-to-dock commands
- *PUREi9:* clean by area: the interactive map zones are offered as segments, so they can be mapped to Home Assistant areas
- Cleaning mode, vacuum mode, power/eco mode and mute
- Brush, side brush and filter usage counters
- Dustbin status and fault codes
- *Mop-capable models:* water pump rate, water station action, mop route and dirt clean mode

**🍳 Induction Hobs** (`HB`)
- Appliance mode, child lock, key sound and window notification
- Integrated hood control (fan speed, hood state, filter-cleaning indication) on models with a linked hood
- Zone position and per-coil entities created dynamically from the reported capability map

**💨 Range Hoods** (`HD`)
- Fan level control
- Native hood light with brightness and colour-temperature control
- Light intensity, colour temperature and human-centric light
- Charcoal and grease filter timers, enable flags and cleaning indications
- Auto switch-off event, sound volume and target duration

## ⚡ Features

### 📊 Sensors
- Appliance state and status
- Temperature readings (current, target, food probe, ambient)
- Program and phase information
- Connection quality and diagnostics
- Door and safety lock status
- Water levels and tank status
- Filter life and maintenance alerts
- Load weight monitoring (washing machines, washer dryers)
- Humidity sensors (refrigerators, air conditioners)
- Air quality sensors (air purifiers)
- Cycle counters and working time statistics
- Drying cycle monitoring (washer dryers)
- Dryer monitoring (tumble dryers: fluff filter status, dryness levels, load weight)
- Dishwasher monitoring (salt levels, rinse aid levels, filter status)

### 🎮 Controls
- **Manual Sync Button** (⚠️ **Use Sparingly**):
  - Forces a complete refresh of all appliance data
  - Disconnects and reconnects the real-time data stream
  - Updates all appliances simultaneously
  - **Rate limited**: 60-second cooldown between syncs
  - **⚠️ Warning**: This causes significant API load. Only use when:
    - Data appears stale or stuck
    - After appliance power cycle or network interruption
    - As a last resort troubleshooting step
  - **Normal operation**: Real-time updates via SSE work automatically - manual sync is rarely needed
  - Each appliance has its own manual sync button, but triggering any button refreshes ALL appliances
- Power on/off (with safety validation)
- Program selection
- Temperature settings
- Timer controls
- Light controls (ovens)
- Start/stop/reset commands
- Climate control (air conditioners):
  - Operating mode selection (AUTO, COOL, HEAT, DRY, FAN)
  - Fan speed control (AUTO, LOW, MEDIUM, HIGH, QUIET, TURBO)
  - Swing direction control (OFF, VERTICAL, HORIZONTAL, BOTH)
  - Target temperature and humidity settings
- Drying controls (washer dryers):
  - Dry mode toggle
  - Drying time selection
  - Dryness level selection (CUPBOARD, EXTRA, IRON)
  - Wet mode control
- Dryer controls (tumble dryers):
  - Program selection (COTTON, SYNTHETICS, DELICATES, WOOL, etc.)
  - Drying time selection (0-300 minutes)
  - Dryness level selection (CUPBOARD, EXTRA, IRON, AIR_DRY)
  - Temperature settings (HIGH, MEDIUM, LOW, REFRESH)
  - Anti-crease protection
  - Delay start scheduling
- Dishwasher controls:
  - Program selection (ECO, INTENSIVE, QUICK, GLASS, etc.)
  - Delay start scheduling when supported by the appliance
  - Extra options (hygiene rinse, extra dry, intensive zones)

### ⏯️ Execute Command Button Availability

`executeCommand` buttons — **START**, **STOPRESET**, **PAUSE**, **RESUME** — are automatically greyed out (unavailable) when the appliance is in a state where the API would reject that command. This is intentional and correct behaviour: pressing the button while the appliance isn't ready would fail with an error anyway.

**This is not a bug.** If a button appears greyed out, it means the appliance is simply not in the right state for that action yet.

Since v3.7.6, availability is evaluated against **two dimensions** whenever the appliance publishes rules for them:

- **`applianceState`** — the appliance's own state machine (derived from its triggers, with the per-type catalog table as fallback);
- **`cyclePhase`** — the current cycle phase, for models that publish command gating on it (e.g. the AEG TR969PB4C heat-pump dryer, `TD-916900511`, which allows **Stop/Reset** while `cyclePhase` is `ANTICREASE` — a value `applianceState` never reports).

A command is enabled when **any** dimension that publishes a rule for it matches. Models that publish no `cyclePhase` triggers behave exactly as before. This is also why the table below can show `ANTICREASE` for the dryer's Stop/Reset row: on some models it arrives via `applianceState`, on others via `cyclePhase` — both are honoured.

| Appliance | Button | Enabled when appliance state is… |
|-----------|--------|----------------------------------|
| Oven | START | `READY_TO_START`, `END_OF_CYCLE` |
| Oven | STOPRESET | `RUNNING`, `PAUSED`, `DELAYED_START` |
| Structured Oven | START | `OFF` |
| Structured Oven | STOPRESET | `RUNNING` |
| Washing Machine / Washer Dryer | START | `READY_TO_START` |
| Washing Machine / Washer Dryer | STOPRESET | `PAUSED`, `END_OF_CYCLE` |
| Washing Machine / Washer Dryer | PAUSE | `RUNNING`, `DELAYED_START` |
| Washing Machine / Washer Dryer | RESUME | `PAUSED` |
| Dryer | START | `READY_TO_START`, `IDLE` |
| Dryer | STOPRESET | `PAUSED`, `END_OF_CYCLE`, `ANTICREASE` |
| Dryer | PAUSE | `RUNNING`, `DELAYED_START` |
| Dryer | RESUME | `PAUSED` |
| Dishwasher | START | `READY_TO_START`, `IDLE` |
| Dishwasher | STOPRESET | `PAUSED`, `END_OF_CYCLE`, `DELAYED_START` |
| Dishwasher | PAUSE | `RUNNING` |
| Dishwasher | RESUME | `PAUSED` |

AC power and refrigerator ice maker ON/OFF buttons have no state restriction and are always available.

### 🔴🟢 Binary Sensors
- Door status
- Connection state
- Alert conditions
- Dryer alerts (fluff filter maintenance)
- Dishwasher alarm conditions (for example missing salt and low rinse aid)

### 🔍 Diagnostics
- Network interface information
- Software versions
- OTA update status
- Communication quality

### 🕒 Estimated End Time (Template Sensor)
The integration exposes the remaining time (`sensor.{name}_time_to_end`, in seconds) but not an absolute end time. If you want a timestamp for dashboards or notifications ("Washer done at 14:35"), you can derive it with a [template sensor](https://www.home-assistant.io/integrations/template/):

```yaml
template:
  - sensor:
      - name: "Washer Estimated End Time"
        device_class: timestamp
        state: >
          {% set remaining = states('sensor.washer_time_to_end') %}
          {% if remaining not in ['unknown', 'unavailable', 'none', ''] %}
            {{ (now() + timedelta(seconds=remaining | float))
              .replace(second=0, microsecond=0)
              .isoformat() }}
          {% else %}
            {{ none }}
          {% endif %}
```

Replace `sensor.washer_time_to_end` with your appliance's entity ID (the ID depends on the appliance name and your Home Assistant language). The time-to-end sensor is unknown when no cycle is running, so the template sensor is unknown too.

## 🛠️ Troubleshooting

### 🔐 Authentication Issues
- **403 Forbidden**: Check your API credentials from the developer portal - they may have expired. Regenerate your access token and refresh token from [Electrolux Developer Portal](https://developer.electrolux.one/dashboard)
- **Invalid Credentials**: Double-check your API key, access token, and refresh token from the developer portal

### 🌐 Connection Issues
- Ensure appliances are connected to your Electrolux account
- Check internet connectivity of appliances
- Verify appliances are powered on and online

### 🎛️ Control Not Working
- Check if appliance has safety locks enabled (door open, child lock, etc.)
- Integration respects all appliance safety features
- Some controls may be disabled during active cycles

### 🔐 "Remote Control Disabled" Error

If you see an error like:
```json
{"error": "COMMAND_VALIDATION_ERROR", "message": "Command validation failed", "detail": "Remote control disabled"}
```

**This is an API limitation, not an integration bug.**

The integration does **not** pre-block commands based on remote control state — it forwards all commands directly to the Electrolux cloud API, which is the sole authority on whether a command is allowed. If the API rejects the command, there is nothing the integration can do.

**Known case — Oven cavity light with `NOT_SAFETY_RELEVANT_ENABLED`:**

The oven remote control state has three values:
- `ENABLED` — all commands accepted
- `NOT_SAFETY_RELEVANT_ENABLED` — only commands the API classifies as non-safety-relevant are accepted
- `DISABLED` — all commands rejected

The cavity light (`cavityLight`) appears to be classified by the API as a safety-relevant command, so sending it while the appliance reports `NOT_SAFETY_RELEVANT_ENABLED` results in a 406 rejection. This classification is done server-side by Electrolux and cannot be changed or bypassed by this integration.

**To control the cavity light**, enable full remote control on the appliance (the exact setting name and location depends on the appliance model and firmware — check the appliance display menu or the official AEG/Electrolux app).

### ⏯️ Execute Command Button Is Greyed Out

If a **START**, **STOPRESET**, **PAUSE**, or **RESUME** button appears greyed out and unclickable, this is **intentional, not a bug**.

The integration disables each button when the appliance is in a state where the Electrolux API would reject that command. For example:
- **START** is only enabled once the appliance reports `READY_TO_START`
- **STOPRESET** is only enabled while a cycle is `RUNNING`, `PAUSED`, or `DELAYED_START`
- **PAUSE** is only enabled while `RUNNING` (or `DELAYED_START` on applicable types)
- **RESUME** is only enabled while `PAUSED`

Some models also gate commands on the **cycle phase** (`cyclePhase`) instead of the appliance state — e.g. the AEG TR969PB4C dryer allows **Stop/Reset** while the phase is `ANTICREASE`. The integration honours both dimensions; see the availability table below.

See the [Execute Command Button Availability](#️-execute-command-button-availability) table in the Controls section for the full per-appliance-type breakdown.

If you believe the button should be active but isn't, check the **Appliance State** sensor (and the **Cycle Phase** sensor, where present) for your device — they show the current values the API is reporting.

### ⏳ Stale or Stuck Data
If sensor values appear outdated or frozen:

**First, check the basics:**
- Check the documentation and the debug logs for any errors. It might help to better understand the situation.
- Verify appliance is powered on and connected to Wi-Fi
- Check if appliance shows as "connected" in the official Electrolux app
- Wait 5-10 minutes - data updates automatically via real-time SSE stream

**Missing state updates and SSE limitations:**

The integration can update a state immediately only when Electrolux sends that property through its SSE stream. Some properties, such as `doorState` on certain appliances, have been observed in full state snapshots but not in SSE updates. Electrolux appears to be gradually omitting or removing some live state updates for some models or appliance types; the scope is not known, and behavior may vary between models. A stale Home Assistant value alone does not establish an integration bug.

To reduce stale values without polling after every event, the integration schedules a one-time full state refresh about 10 seconds after certain recognized state or panel transitions. This is not a poll every 10 seconds and does not guarantee that every change omitted from SSE will be detected. If no recognized transition triggers a refresh, or a value changes and changes back before the request, that change may not appear in Home Assistant. Each refresh is an API request and returns a snapshot of the current state, not a history of changes.

Before reporting a state that does not update, verify that it changed on the appliance or in the Electrolux app, then provide debug logs covering the change and any follow-up refresh, plus the appliance diagnostics. Include the model/PNC, property or entity, what action caused the change, and approximate timestamps. Without relevant logs, it is not possible to tell whether Electrolux omitted the SSE event or the integration failed to handle it; reports based only on a stale value may not be actionable.

**If data is still stuck:**
- Use the **Manual Sync** button (available on each appliance)
- **⚠️ Important**: This button is rate-limited (60 seconds cooldown) and causes heavy API load
- **Only use when necessary** - normal operation doesn't require manual sync
- The button refreshes ALL appliances, not just the one triggered

**When Manual Sync is appropriate:**
- After appliance power cycle or firmware update
- After router reboot or network interruption
- Data hasn't updated for 30+ minutes despite appliance being online
- As a troubleshooting step before reporting an issue

**Manual Sync is NOT needed for:**
- Normal operation - real-time updates work automatically
- Immediate feedback after commands - controls state updates happen instantly and optimistically and are being validated within seconds via SSE
- Regular data refreshes - integration polls every 6 hours automatically

### 🔢 Model Shows as Numbers
- The integration displays the actual product code (e.g., "944188772") used by Electrolux internally
- This is the most specific identifier available through the API
- Marketing model names (e.g., "BSE788380M") are not exposed by the API

### 🛠️ Troubleshooting & Debugging
If you encounter issues with the Electrolux integration, providing debug logs is the fastest way to get help. Follow the steps below to capture and share the necessary information.

#### 1. Enable Debug Logging
Choose one of the two methods below:

##### Option A: The Easy Way (UI)
Best for capturing issues happening right now without a restart.

- Go to Settings > Devices & Services.
- Click the Electrolux card.
- Click the three dots (⋮) in the upper right of the page and select Enable debug logging.
- Reproduce the issue (e.g., try to trigger a device command).
- Go back to the card and click Disable debug logging.
- The log file will automatically download to your computer.

##### Option B: The Persistent Way (YAML)
Required for troubleshooting startup issues or long-term monitoring.

Add this to your configuration.yaml and restart Home Assistant:

```YAML
logger:
  default: info
  logs:
    custom_components.electrolux_custom: debug
```
#### 2. Viewing and Filtering Raw Logs
If you want to inspect the logs manually or copy specific lines:
- Navigate to Settings > System > Logs.
- Click the 3 dots in the upper right corner, click Show Raw Logs button.
- Scroll the logs upwards a few times so that more log entries get loaded
- Use the search/filter bar at the top and type electrolux.
- This will hide all unrelated system noise, leaving only the Electrolux-specific entries.
- Select, copy and paste in your issue editor the full text that is showing.

#### 3. Sharing Logs on GitHub
##### How to Download
If you used Option B, you can download the entire log file by clicking Download logs at the bottom of the Settings > System > Logs page.

##### How to Copy/Paste (Recommended for snippets)
- To keep the GitHub issue clean, please wrap your logs in a code block.
- Highlight the filtered log text in your browser and copy it.
- In your GitHub issue description, paste it like this:

````
```text
PASTE YOUR LOGS HERE
```
````

[!CAUTION]
Privacy Check: The integration automatically redacts any sensitive information like api key and tokens but, just to be safe, before posting, scan the logs for sensitive data. Delete or mask any email addresses, passwords, unique API tokens, or GPS coordinates.

### 📄 JSON Diagnostics for Device Issues

> ✅ **Diagnostics are required only if something is not working.** If everything works as expected, you do not need to attach them — and there is no issue to open. The issue templates ask for them because a missing entity, wrong value, or failed command cannot be diagnosed without your appliance's capability map and reported-state snapshot.

> ⚠️ **You only need to send the diagnostics JSON once.** It contains the same information every time you generate it.

**When diagnostics ARE required:**
- **Missing or incorrect sensors/controls** — entities that should exist but don't, or entities showing wrong values
- **Commands not working** or not responding
- **Integration setup issues**
- **Your appliance type is listed under [Diagnostics Wanted](#-diagnostics-wanted)** — the one case where a sample is wanted even though everything works

**When they are NOT needed:**
- **Everything works as expected** — no diagnostics, no issue
- **Your appliance type is already marked Full** in the table above and you have no missing entities — the catalog already covers it

**Why diagnostics matter for missing sensors:**

Electrolux appliances report two separate things to the cloud: their *capabilities* (what they can do — controls, modes, settings) and their *reported state* (current sensor readings, error flags, firmware version, internal counters…). The integration uses the capabilities to create entities automatically. But some sensors — like air quality readings on purifiers, or temperature sensors on certain models — only appear in the reported state, not in the capabilities. Without seeing a real diagnostics file the integration has no way to know those values exist, what unit they use, or what device class they should have. The diagnostics file contains both the full capabilities schema and a real reported state snapshot — everything needed to build a correct catalog entry for your appliance.

**How to get diagnostics:**
1. Go to **Settings → Devices & Services → Electrolux Custom**
2. Click on your integration entry
3. Scroll down and click **"Download diagnostics"**

**What it contains:**
- Complete device capabilities schema (what your appliance supports)
- Current appliance state data (real-time values)
- API communication details and errors
- Model and firmware information

**🔒 Privacy & Security:** All sensitive information (API keys, tokens, personal data, emails, addresses, device identifiers, and other PII) is automatically redacted from diagnostics files. They are safe to share when reporting issues but check it yourselves before sending just to be sure

Include this file when reporting an issue — it is what makes device-specific problems diagnosable.

## 🔧 Troubleshooting

### Missing Entities / "No Entities After Reinstall"

**Symptoms:**
- Appliance shows only 7 basic entities (network command buttons, connectivity sensor, manual sync button)
- Missing functional entities (applianceState, doorState, program selects, temperature controls, etc.)
- Previously working appliance suddenly has minimal entities
- Reinstalling integration doesn't help

**Root Cause:**
This occurs when the integration creates a "minimal appliance" due to API communication issues during setup:

1. **When It Happens:** During Home Assistant startup/restart, integration reload, or token refresh, if the Electrolux API times out or token refresh fails
2. **Safety Mechanism:** Instead of losing the appliance entirely, the integration creates a minimal entry with basic catalog entities
3. **The Problem:** Regular update cycles (every 6 hours) only refresh existing entity *state* - they don't check for or create missing entities
4. **Result:** The appliance stays "minimal" with only 7 entities until manual intervention

**Why Reinstalling Doesn't Help:**
Reinstalling the integration doesn't fix the issue because:
- The problem is in the integration's recovery logic (fixed in v3.3.1+), not your configuration
- If you reinstall during an API timeout or token issue, you'll get another minimal appliance
- Entity creation happens only once during setup; reinstalling under the same conditions recreates the same problem

**Solution - Upgrade to v3.3.1+ (Recommended):**

Versions 3.3.1 and later include automatic recovery for this issue:

1. **Upgrade** to the latest version via the Home Assistant Marketplace
2. **Restart Home Assistant**
3. **Press the "Manual Sync" button** on the affected appliance device
4. The integration will automatically:
   - Detect the minimal appliance condition (no capabilities data)
   - Trigger a full integration reload
   - Recreate all missing entities properly

**Manual Workaround (for v3.3.0 and earlier):**

If you cannot upgrade immediately:

1. **Wait for API Stability:** Ensure your network connection is stable and working
2. **Remove Integration:**
   - Go to Settings → Devices & Services → Electrolux Custom
   - Click the three dots → "Delete"
3. **Restart Home Assistant** (ensures clean state)
4. **Re-add Integration:**
   - Add the Electrolux integration again
   - Enter your API credentials
   - Integration will fetch full appliance data and create all entities

**Prevention:**
- Keep your integration updated to the latest version
- Ensure stable network connection during Home Assistant restarts
- The fix in v3.3.1+ includes:
  - Token refresh race condition fix (prevents entity recreation during problematic moments)
  - Automatic minimal appliance detection and recovery via Manual Sync button

**How to Verify You're Affected:**

For dishwashers, you should have 20+ entities including:
- `sensor.{name}_appliance_state` (RUNNING/IDLE/PAUSED)
- `binary_sensor.{name}_door_state` (OPEN/CLOSED)
- `sensor.{name}_cycle_phase` (MAINWASH/RINSE/DRYING)
- `sensor.{name}_time_to_end`
- `select.{name}_program` (ECO/INTENSIVE/QUICK)
- `switch.{name}_extra_power_option`
- `number.{name}_rinse_aid_level`
- And more...

If you only see network command buttons and a connectivity sensor, you have a minimal appliance.

**Still Having Issues?**

If the above solutions don't resolve your issue:
1. [Download diagnostics](#-json-diagnostics-for-device-issues) from your integration
2. Check the diagnostic JSON for `"capabilities": {}` or missing capabilities data
3. Report the issue on [GitHub Issues](https://github.com/TTLucian/ha-electrolux/issues) with your diagnostic file

## 🧪 Testing Scripts

This repository includes comprehensive testing scripts to help you verify appliance compatibility and test API functionality before installing the integration. These scripts allow direct interaction with the Electrolux API to inspect your appliances and test commands.

📖 **[Testing Scripts Documentation](scripts/TESTING_SCRIPTS_README.md)** - Complete guide for using the testing tools

## 🤝 Special **Thank You!** to all users who helped fund this project!!!

### 👨‍💻 Development Setup
1. Fork the repository
2. Clone your fork
3. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) if you don't have it already
4. Install all dependencies: `uv sync --locked`
5. Test scripts are available in the `scripts/` directory for API testing

**Optional:** Install pre-commit hooks to run the same checks as CI (ruff, ruff format, mypy, workflow lint and pytest) automatically before each commit/push:
```bash
uv run pre-commit install
```

### 🧪 Testing Your Appliances
Use the provided test scripts to verify API connectivity:
- `script_appliance_details.py` - Detailed appliance information
- `script_test_commands.py` - Send test commands to an appliance

## 📜 License

This project is licensed under the MIT License - see the LICENSE file for details.

## 💬 Support

- **Issues**: [GitHub Issues](https://github.com/TTLucian/ha-electrolux/issues)
- **Discussions**: [GitHub Discussions](https://github.com/TTLucian/ha-electrolux/discussions)
- **Documentation**: [Electrolux Developer Portal](https://developer.electrolux.one/)


# 👨‍💻 Status update:
Due to the recent GitHub Copilot usage price skyrocketing starting from 1st of July 2026, future updates and fixes for this integration will be released at a much slower pace.

In the past, I was able to fully develop major features of this integration with just a $10 Github Copilot subscription. However, at the current pricing, I rely only on donations, other developers/users code contributions and free AI agents. Maintaining the previous fast development cycle is no longer feasible.

The project remains active, but development will continue at a reduced, sustainable pace.
