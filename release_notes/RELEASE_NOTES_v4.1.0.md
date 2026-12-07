# Release Notes v4.1.0

## Highlights

Electrolux Custom v4.1.0 is a major synchronization, compatibility, and native-entity release built on the `electrolux_custom` domain introduced in v4.0. This release adds first-class Home Assistant surfaces for more appliance features while hardening command/state behavior against real API, firmware, and cloud-timing edge cases.

The strongest improvements are:

- native dehumidifier and dimmable hood-light entities;
- robot-vacuum memory-map room cleaning;
- runtime discovery of appliances added after setup;
- capability-driven oven C/F routing;
- explicit command-to-reported state mapping and stale REST protection for purifiers;
- safer Electrolux credential/account identity handling;
- model-specific guards for commands proven to fail or corrupt appliance state;
- a shared, pure trigger evaluation/action foundation;
- a Home Assistant-compliant read-only companion for AC mode visibility.

## New native Home Assistant features

### Native dehumidifier entity

Verified DH and Husky appliances now receive an additive Home Assistant `humidifier` entity with:

- power control;
- current humidity;
- target humidity;
- operating mode;
- `drying` / `idle` action reporting;
- live min/max/step limits from appliance capabilities;
- mode-triggered target-humidity lockout;
- optimistic state updates and sibling compatibility with existing entities.

All existing switches, numbers, selects, and sensors remain available.

### Native dimmable hood light

Verified hoods with writable `lightIntensity` now receive a native Home Assistant light:

- brightness support;
- color-temperature support when `lightColorTemperature` is advertised;
- brightness-only support for hoods without a color-temperature capability;
- live limits and steps;
- immediate sibling refresh;
- no speculative light creation for ovens or structured ovens.

OV/SO cavity lighting intentionally remains on the switch domain so Home Assistant area-wide light commands cannot activate oven cavities by accident.

### Robot vacuum room cleaning

Gordias and Cybele memory maps now expose rooms as Home Assistant clean-area segments:

- current-map room discovery;
- model-specific `selectRoomsClean` command construction;
- known-room validation;
- preservation of existing PUREi9 `CustomPlay` behavior;
- no room-cleaning feature for incomplete, read-only, or disabled command capabilities;
- no Gordias water command unless the diagnostic confirms that a mop is installed.

### Runtime appliance discovery

Electrolux Custom now detects appliances added to the Electrolux account after the config entry loaded:

- checks on SSE connect and reconnect;
- keeps discovery active during a zero-to-one appliance transition;
- serializes reconnect/discovery races;
- creates the appliance through the existing full/minimal setup paths;
- fans new entities into every loaded Home Assistant platform;
- registers SSE listeners without restarting the stream;
- deduplicates repeated notifications and cleans up removed appliances.

## State synchronization and command authority

### Purifier fan-speed synchronization

Successful purifier fan-speed writes now update the read-only `FanspeedState` sibling immediately.

The release covers:

- rejected commands not publishing optimistic state;
- successful writes publishing once without waiting for SSE;
- duplicate matching SSE confirmation not publishing twice;
- later conflicting SSE values still updating the sensor;
- stale REST protection for recent successful commands.

### Fuji command/report alias correction

Fuji advertises `FanSpeed` as a command capability but reports canonical state as `Fanspeed`.

Electrolux Custom now:

- keeps the current outbound Fuji payload: `{"FanSpeed": value}`;
- records optimistic state under `Fanspeed`;
- records command authority under `Fanspeed`;
- reconciles REST and SSE using `Fanspeed`;
- refreshes `FanspeedState` immediately;
- never writes a phantom `FanSpeed` reported key;
- preserves existing `Fanspeed`-only PUREA9/Muju behavior.

The alternative outbound spelling is not retried automatically. A failed command is not assumed to be side-effect-free.

### Fuji power-state authority

Fuji `executeCommand=on/off` now maps to semantic reported `applianceState=running/off`:

- authority is recorded under `applianceState`;
- fan and power-switch siblings update together;
- stale REST, matching SSE, conflicting SSE, and REST confirmation are covered;
- existing `Workmode`/`PowerOff` purifier routing is unchanged.

### Oven and structured-oven temperature units

Oven target temperature now follows the unit that the appliance actually advertises as writable.

The fix:

- routes C-only appliances through Celsius even when a Fahrenheit mirror is reported;
- converts companion values, min/max limits, defaults, and steps;
- preserves both companion entity identities where supported;
- preserves nested structured-oven command payloads;
- keeps the historical air-conditioner C/F compatibility route separate.

## Command payload and API compatibility fixes

### DAM command envelope

DAM requests now build only the inner command in entity/platform code. The pinned Electrolux SDK owns the final `{"commands": [...]}` envelope.

Request-boundary tests prove:

- DAM requests contain exactly one `commands` envelope;
- legacy requests are not wrapped;
- nested compartment and `userSelections` payloads retain their shape;
- pre-wrapped DAM commands are rejected before transport.

### Laundry `userSelections`

`userSelections` construction is centralized across number, select, switch, text, button, and fan consumers while preserving the existing behavior that matters:

- number/select/text payloads retain their established minimal forms;
- switch writes retain full-selection behavior where required;
- DAM-specific branches remain distinct until real equivalence is proved;
- full-selection authority metadata remains intact;
- missing required `programUID` behavior remains explicit;
- SDK-owned DAM wrapping is unchanged.

The refactor does not collapse all appliances onto one hypothetical payload shape.

### Exact unsafe-request guards

The integration now blocks only specific combinations with direct evidence:

- dishwasher PNC `911434933_00` + `userSelections/autoDoorOpener`: both tested payload forms were destructive or ineffective, so the exact boolean/readwrite request is rejected before transport;
- CA flap PNCs `910280692` and `910280694`: reported values remain readable, but writes are blocked because the Developer API consistently returned HTTP 500;
- Fuji PNC `950011653`, NIU firmware `VM235_A_05.11.00_FUJI`, `HumidityTarget` range `40..60`, step `10`: writes are blocked because the server returned HTTP 406 `Capability not found`; the reported value remains visible.

These are compatibility guards, not model-wide bans. New firmware, PNCs, or capability shapes keep the previous command behavior until evidence proves otherwise.

## AC and Select behavior

### CA flap-position value mapping

CA `flapPosition` state is numeric (`0`–`6`) even though capability values are named `POSITION_0`–`POSITION_6`.

Electrolux Custom now:

- maps option labels to the numeric API/reported values;
- avoids a stray `0` Select option;
- cleans stale numeric discoveries;
- keeps the existing Select identity stable.

### Disabled AC mode visibility

Static capability-disabled values are not valid writable Select options. For AC `mode`:

- `modeState` / `Current mode` mirrors the reported `mode`;
- the sensor remains visible for a real current value such as `autoClean`;
- the writable `mode` Select excludes a disabled current option;
- direct writes of that option are rejected;
- Select identity and platform do not change;
- appliances without a matching read-only companion retain the compatibility fallback.

Existing Home Assistant registry entries are not automatically re-enabled. If `modeState` / `Current mode` was previously disabled by the registry, enable it manually to see the new read-only mode surface.

## Authentication and configuration

### Stable account identity

New and updated config entries are identified by the validated access-token JWT `sub`, not by the developer application API key alone.

This:

- prevents duplicate custom entries for the same Electrolux account;
- avoids treating API-key reuse as proof of the same account;
- protects reauth, reconfigure, options, and repair flows from switching accounts;
- rejects known duplicate or mismatched credentials before a single-use refresh token is rotated;
- verifies identity again after token rotation;
- migrates legacy entries only when old and replacement identities match;
- stores account identity only as the config-entry unique ID;
- keeps identity out of logs and diagnostics.

Opaque legacy tokens retain the previous safe API-key fallback.

### Official integration coexistence

Electrolux Custom continues to use the `electrolux_custom` domain, independent of Home Assistant's official `electrolux` integration.

The integrations may run together, but each entry must use an independently generated API access/refresh token pair. Electrolux refresh tokens are single-use; one token pair must not be shared across both integrations.

Authentication callbacks are now isolated to the SDK client that emitted them, and Home Assistant 2026.12 reauth flow context is handled correctly.

## Trigger infrastructure

This release adds a pure, shared trigger-condition evaluator and an action resolver:

- recursive `eq`, `ne`, `and`, `or`, `lt`, `le`, `gt`, and `ge`;
- literal versus capability-reference operands;
- nested capability paths and `$self`;
- explicit proposed-value overrides, including `None`;
- enum-order and same-unit numeric comparisons;
- stable match traces;
- explicit same-field conflict reporting;
- separation of forced `default` actions from constraint metadata.

The native dehumidifier now uses the shared condition evaluator while preserving its previous trigger-action order.

This infrastructure intentionally does not guess a global precedence rule for conflicting `access`, `disabled`, `values`, or numeric actions. Generic consumer migration remains conservative until API or hardware evidence establishes the merge policy.

## Reliability and developer-tooling improvements

- Added repository drift guards for the Electrolux SDK minimum version against `uv.lock` and Home Assistant's exact runtime pin.
- Added the integration User-Agent to identify SDK requests.
- Added workflow/action input validation and CI dependency guard updates.
- Updated setup-uv and pytest tooling.
- Expanded full request-boundary, SSE, REST, model, command, translation, and guard regressions.

## Why Electrolux Custom is stronger for diagnostic-driven edge cases

Compared with the official Home Assistant 2026.12 integration, Electrolux Custom adds:

- broader capability- and catalog-driven entity coverage;
- report-only state companions from real diagnostics;
- explicit outbound command versus canonical reported paths;
- bounded command authority and stale REST/SSE ordering;
- immediate sibling updates for shared values;
- verified full-selection and legacy/DAM command-shape preservation;
- exact PNC/firmware/capability guards instead of speculative global model rules;
- additional security filtering and diagnostic-first compatibility work.

The official integration is still the right choice when its curated Core-supported surface covers the appliance without custom fixes. Electrolux Custom is designed for missing entities, model-specific command/report mismatches, stale synchronization, and compatibility edge cases proven by diagnostics or hardware reports.

## Upgrade notes

- No config-entry domain migration is added in v4.1.0. Continue using `electrolux_custom`.
- Official `electrolux` and custom `electrolux_custom` may coexist only with separate credential/token pairs.
- A `Current mode` AC sensor may be new on fresh setups. Existing disabled registry entries are not automatically re-enabled.
- Native dehumidifier and hood-light entities are additive; existing entities remain.
- Exact Fuji, CA, and dishwasher guards keep state/entities visible but reject only the verified unsupported command combinations.
- The `HumidityTarget` guard does not claim that Fuji humidity writes now work; it prevents a command already proven to return HTTP 406.
- Dynamic Select trigger migration is not complete; this release intentionally does not invent precedence for conflicting trigger actions.
- PR #408 addresses the remaining `FanspeedState` immediate-update path reported in #391, but reporter hardware confirmation remains requested.

## Validation

Final validation for this release line:

- `uv run --frozen ruff check .`
- `uv run --frozen ruff format --check .`
- CI-equivalent mypy across `custom_components`, `tests`, `scripts`, and `.github/scripts`
- `uv run --frozen pytest -q`
- 2,602 tests passed at the v4.1.0 release boundary
- VS Code Problems clean for changed files
- DAM and legacy final-request payload tests
- real-sample regressions across oven, air purifier, air conditioner, laundry, dehumidifier, hood, refrigerator, and robot-vacuum families

## Issues and compatibility evidence

- #228: Gordias/Cybele room-cleaning support added; broader reporter follow-up remains separate.
- #277: native DH/Husky dehumidifier behavior implemented.
- #311: Fuji fan speed/power and known humidity-write behavior addressed; closed after the exact humidity guard.
- #363: trigger groundwork advanced, but API-enforced write restrictions and global precedence remain evidence-blocked.
- #391: sibling refresh and stale-state regressions remain covered; physical confirmation of the final intermittent `FanspeedState` case is still requested.
- #410: CA numeric flap reporting fixed; unsupported exact PNC writes are guarded.
- #58: static-disabled AC mode visibility now uses a read-only companion without changing Select identity.

## Complete merged change list since v4.0.1

### Features and native entities

- #418 Add Gordias and Cybele room cleaning
- #419 Discover appliances added at runtime
- #420 Add native dehumidifier entities
- #421 Add native dimmable hood light entity
- #422 Add stable config entry account identity

### Synchronization and compatibility fixes

- #408 Refresh purifier speed sensor after number writes
- #409 Isolate token errors and reauth flow
- #411 Send numeric CA flap positions
- #412 Guard unsupported CA flap position writes
- #413 Fix DAM command double wrapping
- #423 Fix oven temperature C/F routing
- #426 Fix Fuji fan speed reported-state path
- #427 Fix Fuji power command authority
- #428 Centralize `userSelections` command construction
- #429 Reuse the shared trigger evaluator for the humidifier
- #430 Guard unsupported Fuji humidity commands
- #431 Fix AC disabled-mode Select visibility

### Trigger foundation, runtime contract, and tooling

- #407 Restore deleted dishwasher test fixtures
- #414 Pin the Electrolux SDK runtime contract
- #415 Update astral-sh/setup-uv
- #416 Update pytest in the tooling dependency group
- #424 Add the pure trigger-condition evaluator
- #425 Add the pure trigger-action resolver

## Credits

Thank you to everyone who supplied diagnostics, logs, hardware traces, and retests. Special thanks to:

- @ryssel for the PUREA9 reproduction and detailed synchronization scenarios in #391;
- @z-oo-m for Fuji diagnostic and runtime evidence in #311;
- @wit3 for washer/dryer runtime-lock observations in #363;
- the reporters and testers who verified CA, dishwasher, oven, dehumidifier, hood, and vacuum behavior.

Maintained by @TTLucian.
