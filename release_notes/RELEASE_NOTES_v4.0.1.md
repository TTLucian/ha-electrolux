# Release Notes v4.0.1

## Corrective release: fresh setup for HA 2026.12+

Electrolux Custom now uses the valid HA integration domain `electrolux_custom`. This release removes registry migration from the legacy `electrolux` domain because the official Electrolux integration and Electrolux Custom use the same Developer API credential fields.

## Why migration was removed

Home Assistant cannot distinguish an official `electrolux` entry from an old custom entry reliably by API key, access token, or refresh token alone. Both integrations can store and refresh the same values. Matching credentials could therefore associate an official entry or live credentials with the wrong legacy custom registry records.

The removed migration did not change config-entry domains. It only attempted to move exact registry records after setup, but shared credentials and token rotation made that process unsafe.

## Required setup for existing HA 2026.12+ installations

1. Open **Settings → Devices & services** and identify the old Electrolux Custom entry separately from any official Electrolux entry.
2. Keep the official Electrolux entry if you use it.
3. Remove or disable only the old custom entry that used the `electrolux` domain.
4. Generate a fresh Electrolux Developer credential set for Electrolux Custom.
5. If both integrations remain installed, give the official entry and Electrolux Custom independent API credentials and refresh-token pairs.
6. Add **Electrolux Custom** manually and enter the API key, access token, and refresh token from step 4.
7. Reload or restart Home Assistant.
8. Verify appliances, entity IDs, dashboards, automations, scripts, and scenes.
9. After setup, verify that only the `Electrolux Cloud` device owning the API and Live Stream entities remains. Electrolux Custom v4.0.1 removes an entity-free duplicate automatically; it does not remove a populated or official integration device.

A fresh setup may recreate entity IDs, so update dashboards or automations that reference an old ID. This release does not transfer entity IDs or credentials and does not migrate official Electrolux records.

## Coexistence guidance

- `electrolux` is reserved for the official integration.
- `electrolux_custom` is the custom integration domain.
- Both integrations may coexist, but credential ownership must not be shared.
- A refresh token is single-use. If token refreshes overlap, reauthorize the affected entry with fresh credentials.
- The custom integration does not re-own official devices or entities.

## Validation

- Home Assistant 2026.12+.
- `electrolux-group-developer-sdk>=0.7.0`.
- Official Electrolux and Electrolux Custom entries may be enabled together only when credentials are kept independent.
- Appliance discovery and command setup should be verified after reauthorization.
