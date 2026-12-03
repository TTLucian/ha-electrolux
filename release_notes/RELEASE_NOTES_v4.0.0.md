# Release Notes v4.0.0

## 🎉 Major change: Electrolux Custom domain

Electrolux Custom now uses the Home Assistant integration domain `electrolux_custom` instead of `electrolux`.

The HA 2026.12 release ships an official Electrolux integration that uses `electrolux`, so the custom integration needed a separate valid domain to coexist with it. `electrolux-custom` is not a valid Home Assistant domain because domains cannot contain hyphens; the technical domain is `electrolux_custom`, while the user-facing name is **Electrolux Custom**.

## 🛠 Fixes

- __feat(domain): migrate the custom integration to `electrolux_custom`__ by @TTLucian The custom component, config flow, services, registry identifiers, diagnostics, logs, and Marketplace metadata now use the new domain. (#400)
- __fix(registry): preserve matching custom entity and device records__ by @TTLucian After the new entry loads, exact legacy custom registry records are reassigned to Electrolux Custom where the old entry and matching credentials are still available.
- __fix: keep the official Electrolux entry isolated__ by @TTLucian Registry migration only matches entries containing the custom integration's API key, access token, and refresh token fields. It does not re-own official Electrolux entities.
- __fix: complete missing bundled locale translations__ by @TTLucian Filled missing translation leaves in the bundled locales and preserved placeholders and existing translated values.
- __fix(test): remove local appliance-dump dependencies__ by @TTLucian Tests no longer require ignored `samples/*.json` files. The suite now uses committed synthetic and fixture-based coverage so contributors get reproducible results.
- __fix(deps): keep the pytest toolchain outside the 9.2 warning boundary__ by @TTLucian The test dependency remains compatible with the AnyIO pytest plugin while preserving the pytest 9 toolchain.

## ⚠️ HA 2026.12 credential/domain migration

This is a **breaking domain migration** for existing custom-integration installations.

HA 2026.12 may discover or configure the official Electrolux integration before you add Electrolux Custom again. Both integrations use Electrolux Developer credentials and the official entry may become the entry that owns or refreshes the shared account credential set. The official integration does not automatically preserve or migrate the custom integration's `electrolux` config entry into `electrolux_custom`.

### Migration procedure

**1. Identify all entries and preserve credentials before upgrading**

Record all three custom Electrolux Developer values before changing integrations:

- API key
- Access token
- Refresh token

If HA 2026.12 creates or updates an official Electrolux entry, do not assume its stored credential values are interchangeable with the custom entry's old values. Stop if the same refresh token may be in use by two entries, and regenerate/restore credentials before continuing.

**2. Upgrade or install v4.0.0**

Update Electrolux Custom through the HA Marketplace or replace the custom component directory. Restart Home Assistant if prompted.

**3. Keep the old custom entry temporarily**

Do not remove the old entry immediately if you want registry migration to preserve entity IDs and user customizations.

**4. Add Electrolux Custom separately**

Go to **Settings → Devices & services → Add integration** and search for **Electrolux Custom**. Enter the Electrolux Developer credentials again.

- Do not assume the official Electrolux entry automatically supplies them.
- If the official entry already has the credentials, copy them carefully or generate fresh Developer credentials before proceeding.
- Adding Electrolux Custom with the same API key lets it locate exact legacy custom registry records.

**5. Wait for setup to finish**

Wait until the Electrolux Custom entry has loaded appliances and entities successfully. The migration helper moves matching legacy custom devices and entities to the new `electrolux_custom` domain and preserves IDs where Home Assistant can match them exactly.

**6. Verify the two integrations**

Confirm that:

- the official Electrolux entry belongs to the official integration;
- Electrolux Custom is the entry using `API Key`, `Access Token`, and `Refresh Token` from the Developer Portal;
- appliances, unique entity IDs, and dashboard customizations are present under Electrolux Custom;
- both integrations are not sending commands or refreshing the same account unnecessarily.

**7. Remove only the old custom entry**

Remove the old entry that is tied to the custom integration's former `electrolux` credentials. Do not remove the official Electrolux entry unless you intentionally want to stop using it.

**8. Restart and check automations**

Restart Home Assistant once, then verify entity IDs, dashboards, automations, scripts, scenes, and repairs.

### If credential handoff already happened

If HA 2026.12 upgraded or configured the official integration before Electrolux Custom was added:

1. Stop and identify which entry owns the current access/refresh token pair.
2. Generate or restore the custom integration's Developer credentials if the official entry rotated them.
3. Add Electrolux Custom manually with the custom credential set.
4. Keep the old custom entry if it still exists and matches the API key.
5. Verify and remove only the old custom entry after Electrolux Custom is stable.

Refresh-token credentials are single-use in the Electrolux SDK. Do not leave two integrations repeatedly rotating the same refresh token pair. Complete one credential handoff, verify one integration at a time, and reauthorize the remaining entry if it reports invalid/expired tokens.

### If migration cannot match the old registry

Home Assistant cannot change an existing config entry's domain through the supported config-entry API. Registry migration succeeds only when the old custom entry still exists and exact entity unique IDs/devices can be matched.

If the old entry or credentials are already gone:

- Electrolux Custom will still set up normally with new credentials.
- Some entities may receive new IDs.
- You may need to update dashboards, automations, scripts, scenes, and device customizations.

Do not delete individual entities to try to force migration. Entity registry entries are recreated by integration setup, and deleting them does not change the config-entry migration sequence.

## ⬆️ Upgrade notes

- This release requires Home Assistant 2026.12+ for coexistence with the official Electrolux integration.
- `electrolux-group-developer-sdk>=0.7.0` is required.
- The displayed integration name is **Electrolux Custom**.
- The technical domain/config-entry namespace is `electrolux_custom`.
- Existing custom installations may need a manual re-add because Home Assistant 2026.12 owns the old `electrolux` domain.
- Official Electrolux entities and custom Electrolux Custom entities may appear separately and can coexist.

## 🧪 Testing this release

Please test and report:

- Official Electrolux and Electrolux Custom entries loading together.
- Credential handoff, reauthentication, token refresh, and SSE reconnect behavior.
- Registry migration and preservation of existing entity IDs.
- Appliance discovery and commands after the new entry is created.
- HA Marketplace update and manual installation behavior.

Include diagnostic downloads and relevant debug logs when reporting migration or credential problems.

## 🌟 Credits

BIG thank-yous to all contributors, reporters, and testers. Special thanks to everyone who investigated the Home Assistant 2026.12 domain collision and registry migration behavior.
