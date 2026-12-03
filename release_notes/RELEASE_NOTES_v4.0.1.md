# Release Notes v4.0.1

## Corrective release: fresh setup for HA 2026.12+

Electrolux Custom now uses the valid HA integration domain `electrolux_custom`. This release removes registry migration from the legacy `electrolux` domain because the official Electrolux integration and Electrolux Custom use the same Developer API credential fields.

## Why migration was removed

Home Assistant cannot distinguish an official `electrolux` entry from an old custom entry reliably by API key, access token, or refresh token alone. Both integrations can store and refresh the same values. Matching credentials could therefore associate an official entry or live credentials with the wrong legacy custom registry records.

The removed migration did not change config-entry domains. It only attempted to move exact registry records after setup, but shared credentials and token rotation made that process unsafe.

## Required setup for existing installations

Perform a fresh Electrolux Custom setup:

1. Remove or disable the old custom entry that used the `electrolux` domain.
2. Remove or replace stale duplicate cloud service devices after reloading.
3. Generate fresh Electrolux Developer credentials for Electrolux Custom, unless your existing credentials are already under your control.
4. Add **Electrolux Custom** manually and enter the API key, access token, and refresh token.
5. If you also use the official Electrolux integration, authorize it independently with its own credential set. Do not leave both integrations rotating the same refresh-token pair.
6. Reload or restart Home Assistant.
7. Verify appliances, entity IDs, dashboards, automations, scripts, and scenes.

A fresh setup may create new entity IDs. Update dashboards or automations if Home Assistant creates replacement entities. Do not delete entities individually as a migration workaround.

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
