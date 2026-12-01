# Release Notes v3.9.0

## 🛠 Fixes

- __fix(wm/td): handle reported sentinel values correctly__ by @wit3 Washer and dryer `stopTime` now shows as unknown when the appliance reports `-1` for no delayed finish. Washer `autoLocalTimeOffset` hides the int32-minimum sentinel instead of displaying it as a real offset. (#359, #364)

- __fix(translations): name washer controls and sensors__ by @wit3 Added missing translation keys for washer selects and sensors, including Italian translations. (#360)

- __fix(fan): require the advertised fan-speed capability__ by @TTLucian Fuji-specific `FanSpeed` is only used when advertised, preventing PUREA9 and Muju appliances that report `Fanspeed` from receiving an unsupported command. (#366)

- __fix(rvc): correct PUREi9 state, battery, maintenance, and zone handling__ by @drgreenbaum PUREi9 battery steps are scaled to percentages, integer robot status values resolve to their labels, and return-to-dock / docked statuses map to the correct vacuum activity. Maintenance counters now read the appliance's snake-case properties and expose remaining-life sensors. Zone cleaning recognizes the flattened `CustomPlay` capability returned by the API. (#367, #368, #369, #371, #374)

- __fix(button): preserve translated button names__ by @wit3 Catalog button names now use their translations rather than being replaced with generated text. (#385)

- updated some translations but got rate-limited by the service; will update all in next version.

## ✨ Features

- __feat(rvc): clean PUREi9 areas using interactive maps__ by @drgreenbaum PUREi9 map zones are available as Home Assistant vacuum areas, including multiple maps, and can be cleaned through the standard clean-area controls. (#370)

- __feat(rvc): add PUREi9 map image and last-run sensors__ by @drgreenbaum Added a map image rendered from interactive-map zones, plus sensors for the last cleaning run's start, end, duration, area, and recharge count. The run sensors restore their values after Home Assistant restarts. (#377, #378)

- __feat(rvc): add translated PUREi9 status and mode controls__ by @drgreenbaum Robot and dustbin states now have English and Swedish translations. Added a Mode select using the Electrolux app's options (Quiet/Smart/Power on PUREi9.2; Eco/Power on the original PUREi9). (#375, #376)

## 📚 Documentation

- __docs: explain missing SSE state updates__ by @TTLucian Documented that some appliance states may not arrive through SSE, the limits of the integration's refresh workaround, and the logs and diagnostics needed when reporting stale state. (#357)
- __docs: add an estimated end-time example__ by @wit3 Added a README template sensor example for an estimated cycle end time. (#386)
- Updated installation instructions for Home Assistant 2026.11+, where the built-in Marketplace replaces the separate HACS integration.

## 🔧 Internal / dependency updates

- Updated the Home Assistant test framework, SDK, Python tooling, and GitHub Actions dependencies. The Electrolux SDK lock was updated to 0.7.1. (#355, #372, #373, #379, #380, #381, #382)
- Updated vulnerable transitive dependencies, including Soup Sieve and filelock, and their required tooling dependencies. (#389)
- Added and adjusted regression tests for fan capability selection, PUREi9 map and cleaning behavior, sensor values, and map rendering. (#354, #384, #388)

## ⬆️ Upgrade notes

- This version requires Home Assistant 2026.11+.
- `electrolux-group-developer-sdk>=0.7.0` is required; Home Assistant installs it automatically from the integration manifest on update.
- The PUREi9 `powerMode` number entity is replaced by a Mode select. Automations that call `number.set_value` for that entity need to be updated to use `select.select_option`.
- PUREi9 Robot Status and Dustbin Status now expose translatable state keys (for example, `sleeping` and `connected`) rather than English display text. Automations that match their previous state strings may need updating.

## ⚠️ Special note

Many features and appliance types supported by this integration have __not been tested__ on physical appliances in the wild. Since I do not own most of the supported appliance types and models, development and testing often rely on diagnostic data, API capabilities, and reported appliance behaviour rather than direct testing on physical appliances.

I'm therefore __counting on the community__ to help validate these features. If you encounter anything unexpected, incorrect, missing, or broken, please report it with __as much detail as possible__, ideally including __diagnostics__ and relevant __debug logs__.

Even seemingly small issues or unusual appliance behaviour can be valuable, as they help improve compatibility and prevent incorrect assumptions and guesswork from becoming permanent parts of the integration.

If you own an appliance type that hasn't been tested, your feedback is especially valuable. See [README.md](https://github.com/TTLucian/ha-electrolux/blob/main/README.md) for more information.

## 🌟 Credits

BIG thank-yous to all contributors and to all supporters!

Special thanks to @drgreenbaum for the PUREi9 features, fixes, tests, and hardware testing and to @wit3 for washer/dryer and button fixes, translations, and the README documentation update. Thanks also to everyone who reported issues, tested changes, contributed fixes, and helped maintain the project.