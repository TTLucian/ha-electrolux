# Release Notes v3.9.1

## 🛠 Fixes

- __fix(ap): refresh purifier controls after Workmode changes__ by @TTLucian Changes to `Workmode` now refresh sibling entities immediately, including `Fanspeed` controls whose availability and limits are defined by capability triggers. The control updates without requiring a Manual Sync or another unrelated appliance update. (#391, #396)

- __fix: protect successful commands from stale REST state__ by @TTLucian Recent top-level command values, including `Workmode` and `Fanspeed`, are retained when a delayed REST snapshot tries to restore an older value during SSE reconnect or refresh. Ordered-property matching is now case-insensitive, and a missing SSE confirmation no longer leaves a command unprotected. (#391, #397)

- __test: preserve merged purifier regression coverage__ by @TTLucian Corrected the conflict-resolved fan tests so they verify both sibling refresh and command-authority behavior. (#398)

## ✨ Features

- __feat(ap): add read-only fan speed state__ by @TTLucian Added a dedicated Fan Speed State sensor for air purifiers. It reads the appliance's reported `Fanspeed` and remains visible in Auto, Quiet, and PowerOff while the writable fan-speed control follows the appliance's mode restrictions. (#391, #395)

## 🔧 Internal

- Added focused regressions for constraint-only capability triggers, optimistic Workmode/Fanspeed writes, duplicate or missing SSE confirmation, case-insensitive property matching, and stale REST snapshots.

## ⬆️ Upgrade notes

- No breaking configuration or automation changes are expected in this hotfix.
- The writable fan-speed control still follows appliance mode restrictions. Use the new read-only Fan Speed State sensor to observe the speed currently reported while the appliance is in an automatic or off mode.
- This version supports Home Assistant 2026.11.x only. HA Marketplace enforces the 2026.11 minimum, and the project dependency/CI range is capped before 2026.12.
- Home Assistant 2026.12 and newer are not supported by this release. They include an official Electrolux integration using the same `electrolux` domain, which prevents this custom integration from loading.
- `electrolux-group-developer-sdk>=0.7.0` remains required.

## ⚠️ Special note

Many features and appliance types are validated from diagnostics, API capabilities, and reported behavior rather than physical testing. PUREA9 owners are especially encouraged to verify Workmode transitions, Fan Speed State, and reconnect behavior and to report any unexpected result with diagnostics and debug logs.

## 🌟 Credits

BIG thank-yous to all contributors, reporters, and testers. Special thanks to @ryssel for the detailed PUREA9 reproduction, investigation, and proposed test scenarios in #391.
