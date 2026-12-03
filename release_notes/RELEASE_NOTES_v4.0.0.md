# Release Notes v4.0.0

## Legacy migration release for Home Assistant before 2026.12

Electrolux Custom v4.0.0 uses the `electrolux_custom` integration domain and provides the legacy migration path for existing custom-integration installations.

Use this release only if you are upgrading from an older Home Assistant version before the official Electrolux integration was added under the `electrolux` domain.

## Recommended for

- Home Assistant versions before 2026.12.
- Installations where `electrolux` belongs only to the Electrolux Custom integration.
- Users who want the migration process to preserve matching entity and device registry records.

## Not recommended for

- Home Assistant 2026.12 or newer.
- Installations that already contain the official Electrolux integration.
- Installations that use the same API key, access token, and refresh token in both integrations.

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
