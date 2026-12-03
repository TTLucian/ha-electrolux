# Release Notes v4.0.0

## Legacy migration release for Home Assistant before 2026.12

Electrolux Custom v4.0.0 uses the `electrolux_custom` domain and provides the legacy migration path for existing Electrolux Custom installations.

Use v4.0.0 only when upgrading a Home Assistant installation older than 2026.12 in which the `electrolux` domain belongs exclusively to Electrolux Custom.

## When v4.0.0 is valid

- Home Assistant is older than 2026.12.
- The existing `electrolux` config entry belongs to Electrolux Custom.
- The official Electrolux integration is not yet installed under `electrolux`.
- The migration process can match exact custom entity unique IDs and device identifiers.

## When v4.0.0 is not valid

- Home Assistant is 2026.12 or newer.
- The official Electrolux integration is already present.
- Both integrations share one API key or refresh-token pair.
- The old custom entry or its exact registry records no longer exist.

For HA 2026.12+, use v4.0.1 and perform a fresh Electrolux Custom setup. The official integration and Electrolux Custom share authentication fields, so credential-based migration cannot reliably distinguish legacy custom records from official integration records.

## Upgrade procedure for pre-2026.12 HA

1. Install v4.0.0 through HACS or manually.
2. Restart Home Assistant if prompted.
3. Keep the existing custom `electrolux` entry until Electrolux Custom loads successfully.
4. Add **Electrolux Custom** and enter the existing Electrolux Developer credentials.
5. Wait for appliances and entities to load.
6. Verify dashboards, automations, scripts, scenes, and entity IDs.
7. Remove the old custom entry only after the new entry is working.

Home Assistant cannot change an existing config entry's domain directly. Registry migration is an exact, best-effort preservation step and is not a supported config-entry rename.

If matching records cannot be found, Electrolux Custom will still set up normally, but some entities may receive new entity IDs.

## HA 2026.12+ warning

Do not rely on v4.0.0 migration on HA 2026.12 or newer. The official Electrolux integration uses the `electrolux` domain and the same Developer credential fields. Upgrade to v4.0.1 and re-add Electrolux Custom with credentials owned independently from the official integration.
