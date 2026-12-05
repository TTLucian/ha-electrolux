# Agent Instructions

## Repository

- Upstream: ``TTLucian/ha-electrolux``
- Component path: ``custom_components/electrolux_custom/`` (underscore, not the dashed form)

## Branching

- Never commit directly to `main`
- Branch prefixes: `fix/` bugfixes, `feat/` features, `analysis/` research,
  `chore/` tooling and CI, `release/` version prep
- Confirm the branch before editing - `git rev-parse --abbrev-ref HEAD`. A
  `git checkout <branch> -- <paths>` in a compound command can leave you
  somewhere you did not intend.

### Always fetch first, and branch from `origin/main`

An earlier version of this file pointed at the `upstream/main` remote-tracking
ref as the thing to rebase onto. Follow that literally and it breaks the work
silently. This repository has two remotes, `origin` and `upstream`, pointing at
the **same URL**, and their remote-tracking refs drift apart - `upstream/main` sat
eight commits behind `origin/main` while looking perfectly valid. Branching from
it checked out a tree that predated #273/#274/#275, which meant git **deleted
the tracked `.vscode/` directory from the working tree**, taking `settings.json`
with it.

That file is what pins `python.defaultInterpreterPath` to the project venv, so
losing it made Pylance report `reportMissingImports` for `pytest` and
`electrolux_group_developer_sdk` across the entire tree. The venv was fine, the
code was fine, and the full test suite passed - the editor was simply pointed at
an interpreter with no project dependencies, and the errors had nothing to do
with the code under review.

The same stale base also produced two false findings during triage: `ruff check .`
appeared to fail on `scripts/`, and CI appeared to scope ruff to one directory
against the drift guard. Both were already correct on real `main`; the stale tree
simply predated the commits that fixed them. Fixing "drift" that was an artefact
of a stale checkout is worse than not fixing it.

```bash
git fetch origin
git checkout -b fix/short-description origin/main   # verify, do not assume
```

**Verify the base is current before committing anything to it:**

```bash
git fetch origin
git rev-parse --short HEAD origin/main     # the commit you branched from
git log --oneline origin/main..HEAD        # must list only YOUR commits
```

That second command is the check that matters. If it lists commits you did not
write, you are on a stale base - stop, rebase onto `origin/main`, and re-verify
before pushing.

## Pull Requests

- Always create PRs as **drafts** first
- One concern per PR - keep scope tight
- Draft -> ready fires `ready_for_review`; CI is configured to run on it

## Toolchain - uv, and the lockfile is the contract

`uv.lock` is the single source of truth. `--locked` matches CI: the committed
lockfile is exactly what gets tested.

```bash
uv sync --locked          # install
uv run ruff check .       # whole repository, not just the component
uv run ruff format --check .
uv run mypy --namespace-packages --explicit-package-bases \
  $(for d in custom_components tests scripts .github/scripts; do [ -d "$d" ] && printf '%s ' "$d"; done)
uv run pytest
```

- `mypy` reads `pyproject.toml`. There is no `mypy.ini`; the two used to coexist
  and `mypy.ini` silently won, leaving the `pyproject.toml` settings dead.
- Never pass `--follow-imports=skip` to mypy. It reports false
  `untyped-decorator` errors on `@pytest.mark.asyncio` because it cannot see
  pytest's own types. The flags above are the ones that work.
- Do not use **black**. `ruff format` is the configured formatter, and one
  formatter is easier to keep consistent than two.
  - An earlier version of this file claimed black "corrupts
    `except (A, B):` into `except A, B:`, which is a `SyntaxError`". That is
    **wrong**. `except A, B:` is PEP 758, valid on Python 3.14, and parses as a
    tuple with an AST identical to `except (A, B):`. This repository uses it
    deliberately.

## Testing

- There **is** a coverage floor: `fail_under` in `pyproject.toml` under `[tool.coverage.report]`, currently 90, with actual coverage around 96%. It is the one repository in this family where a gate holds, because the suite is large enough to support it.

- Fix test failures before pushing - no PRs with known failing tests
- CI runs `pytest -q --junitxml=junit.xml` and uploads the report as an artifact
- Do not add `--cov-fail-under` on the command line. The floor lives in
  `pyproject.toml` under `[tool.coverage.report]` so that CI, the pre-commit
  hook and a bare local run all enforce the same number. Spelling it out in
  several places is how they ended up disagreeing.

## Drift guards - run these, do not work around them

`tests/test_repo_consistency.py` fails when configuration that must agree stops
agreeing. It is the reason this repository is not quietly drifting:

- pre-commit hook revisions must equal the versions `uv.lock` resolves.
  **Dependabot does not edit `.pre-commit-config.yaml`**, so re-check the revs
  after merging any of its "uv" pull requests.
- the pre-commit mypy scope must cover every directory CI type-checks.
- CI must run ruff over the whole repository.
- the locked Home Assistant must not be a pre-release.
- the manifest SDK minimum must match the version in `uv.lock` and Home
  Assistant's exact SDK pin. `manifest.json` uses `>=`; the lockfile uses `==`
  so CI is reproducible without conflicting with Core requirements.

If one of these fires, fix the configuration it is pointing at. Do not delete
the test.

## Workflows

Two guards exist because a bad workflow reference fails *silently*:

- `.github/scripts/validate_workflow_actions.py` - fetches each SHA-pinned
  action's `action.yml` and fails on an unresolvable reference or a `with:` key
  the action does not declare. GitHub **ignores unknown `with:` keys**, so a
  typo there looks like a passing job.
- `.github/workflows/actionlint.yml` - syntax and expression checking, including
  shellcheck rules, via `run_actionlint.py`. No Docker: both tools are
  pinned ordinary dependencies so the check is available to everyone.

They are not redundant: one checks that the workflow parses, the other checks
that what it references exists.

When adding a workflow step, check the action's real input names - do not copy
them from `actions/setup-python` onto a different action.

## Pre-commit (optional)

`.pre-commit-config.yaml` mirrors CI: ruff, ruff-format, mypy and workflow lint on
commit, `uv lock --check` when the lockfile or `pyproject.toml` changes, and
pytest on pre-push. Its `files:` scope is expressed as directories rather than
by the integration name, so this file is byte-identical across repositories.

The workflow-lint hook runs `.github/scripts/run_actionlint.py`, the same script
CI runs, so a local run and a CI run check identically. Both tools are pinned:
shellcheck ships inside the venv via `shellcheck-py`, and the script fetches
actionlint at a fixed version.

**Do not run a bare `actionlint`.** Without shellcheck on PATH it does not warn
and does not fail - it checks less and exits 0. That silent degradation is how
an SC2086 (an unquoted variable in the mypy step) reached all three repositories
at once, because a local run looked clean while the rule that would have caught
it never executed. Use the script, which fails loudly when either tool is
missing.

```bash
uv sync --locked && uv run pre-commit install
```

## Line endings - everything is LF

Every tracked file uses LF, enforced by `.gitattributes`:

```
* text=auto eol=lf
```

`text=auto` lets git detect binaries, so images and archives are left alone.
**Do not add exceptions.** A single CRLF file makes line endings depend on the
machine doing the checkout, and flipping one turns a one-line change into a
whole-file diff.

If you inherit a file with CRLF, `git add --renormalize .` fixes it. That is
the correct use of the command - it is only wrong when applied to files that are
already correct. Never override `core.autocrlf` for a single `git add` to force
the opposite.

## Editor type checking

The mypy editor extension re-checks when a document is opened and when one of
its tracked settings changes. It has **no file watcher for Python sources**, so
a file edited from outside the editor - a formatter, `sed`, or an agent tool -
leaves stale diagnostics in the Problems panel. A green panel can then be
certifying code that no longer exists.

Escape hatch, shared by every repository that uses this tooling:

- **Close the file and open it again.** This is not a workaround, it is the
  mechanism. The extension re-checks on `textDocument/didOpen`, visible
  throughout its own `Mypy.log`. That is why stale diagnostics persist after a
  file is edited from outside the editor: nothing ever sends a fresh `didOpen`.

- **`uv run python .github/scripts/refresh_editor_types.py`** (also the
  "refresh editor types" task) nudges `mypy-type-checker.showNotifications`
  and restores it, which prompts the same re-check. It leaves the file
  byte-identical, so git stays clean, and it fails loudly rather than doing
  nothing if the setting is missing. The `uv run` is required: there is no
  bare `python` on PATH, so a bare `python .github/scripts/...` fails with
  *command not found*.

There is deliberately **no keybinding**. `.vscode/keybindings.json` used to
bind `Mypy: Restart Server` to Ctrl+Shift+Alt+M. That chord was "fixed" twice
and never worked, for two separate reasons:

1. It shipped gated on `"when": "editorTextFocus || terminalFocus"`, which is
   false whenever you are reading the **Problems panel** - the one place you
   are when stale diagnostics are what you need to clear. A false `when`
   clause disables a key silently: no error, and no conflict in `Ctrl+K
   Ctrl+S`.
2. With no `when` clause it became a valid unconditional binding and *still*
   did nothing. The extension activates only on `onLanguage:python`, and its
   restart path returns early when it holds no live server session
   (`if (S = [], y) return;`). It returns silently - no error, no notification.

Do not re-add it. Closing the file is both simpler and the thing that actually
works.

The extension's `package.json` has no setting for this, so there is no
configuration that makes it watch `.py` files. Do not rely on the Problems
panel as evidence that code is clean: run `mypy` (or the "typecheck" task).

## Entity names - always add a translation key

**Any entity discovered in a diagnostic sample gets a `translation_key` entry in
`strings.json` and `translations/en.json` in the same change that introduces the
entity.** This is a standing rule, not a follow-up.

The mechanism, because it is easy to work around by accident:

- The **display name** resolves from `translation_key` → `strings.json`. A catalog
  `friendly_name` does *not* set it: `catalog_entry` is read only for
  `entity_icon`. Setting `friendly_name` and expecting a rename does nothing.
- `translation_key` is the *leaf* attribute, lowercased and sanitised -
  `hobZone1/hobCoil` → `hobcoil` - so one entry covers every zone or repeated
  sub-key. Take it from the reporter's `device_info.entities[].translation_key`
  rather than deriving it; that is the value HA actually looks up.
- It is the **only** way to rename an entity that already exists in someone's
  registry. The name is stored at registration and is not refreshed, so a new key
  fixes existing installs and new ones alike.
- A working entity **cannot be deleted** from Home Assistant. The registry entry
  is recreated by the integration on every reload, and the only way to remove one
  is to remove the whole integration. So there is nothing to suggest a user can
  do about it, and nothing for us to tell them to do.

  **Never suggest deleting an entity** - not as a fix, not as a workaround, not
  as a troubleshooting step, and not in an issue reply. If an entity is wrong,
  the fix is ours: correct the code or the translation key so the name is right
  from the start.

Do not reach for the shared splitter in `api.get_sensor_name` to fix one mangled
name. Measured against every capability in every collected sample, a "fix" for the
leading-acronym case changed **4,649 of 8,219 names**, mostly for the worse
(`idaccess` → `i daccess`). Add a translation key instead.

A diagnostic is where a mangled name first becomes visible. When a new sample
arrives, diff its `translation_key` list against `strings.json` and fill the gaps
while you are already looking at the file.

## Entity changes - narrow the change, never hide what works

- Do not set `entity_registry_enabled_default=False` to quiet an entity. Nothing
  in this integration mutates the entity registry, so an already-registered
  entity keeps its current state; the flag only affects *fresh* installs, which is
  the opposite of what a fix for an existing user needs. **Rename instead.**
- Changing an entity's platform (`switch` → `binary_sensor`) does change its
  `entity_id`, and the old one goes unavailable. Sometimes unavoidable for a
  control that silently does nothing - see #232 and #276 - but it is a deliberate
  trade, not something to do quietly.

## JSON files - edit, never re-serialize

Do not read a repo JSON file with `json.load` and write it back with `json.dump`.
`manifest.json`, `strings.json` and `translations/en.json` use hand-set 2-space
indentation; a serializer round-trip rewrites every line, producing an enormous
diff for a one-key change.

Edit the specific line with the editor tool or a targeted `sed`. If a bulk edit
is genuinely needed, verify with `git diff --stat` that the change is
proportional - check the stat *before* committing, not after.

## Command payload construction - the SDK owns the DAM envelope

Keep the inner command and the final HTTP body as separate concepts.

- Entity/platform code builds the inner command only.
- `ElectroluxApiClient.execute_appliance_command()` passes that inner command
  to the pinned Electrolux SDK.
- The SDK adds the outer `{"commands": [...]}` envelope when the appliance ID
  starts with `1:`.
- Entity/platform code must never add `commands` before calling
  `execute_appliance_command()`. `api_client.py` rejects pre-wrapped DAM bodies
  to prevent a nested `{"commands": [{"commands": [...]}]}` request.

For example, a DAM climate platform passes:

```json
{ "airConditioner": { "targetTemperatureC": 24 } }
```

The final HTTP request made by the SDK is:

```json
{
  "commands": [
    { "airConditioner": { "targetTemperatureC": 24 } }
  ]
}
```

Legacy appliance IDs do not receive this envelope. Their inner command is also
their final HTTP body.

Preserve the existing command-shape rules:

- program-level `userSelections` writes include the current `programUID`;
- explicitly classified appliance-level `userSelections` writes remain bare;
- compartment properties stay nested under `fridge`, `freezer`, `airConditioner`,
  `hobHood`, and similar sub-objects;
- legacy and DAM paths must be tested separately.

When a future operation requires an ordered list of DAM command objects, put
that support in the API-client boundary. Do not reintroduce platform-level
wrapping or bypass the SDK without a final-request-body test.

For command-logic PRs, verify:

1. the entity/platform sends the correct inner command;
2. a request-boundary test captures the SDK final body;
3. DAM contains exactly one `commands` array;
4. legacy contains no `commands` wrapper;
5. `programUID` and compartment nesting are unchanged.

## Home Assistant version pinning

`uv.lock` pins Home Assistant to a **stable** release, which is what most users
run. Pre-releases are never pinned deliberately here.

You do not choose the Home Assistant version directly. In repositories that use
`pytest-homeassistant-custom-component`, that harness pins Home Assistant with
`==`, one harness release per Home Assistant release, so upgrading the harness
is an upgrade of Home Assistant in disguise - and the newest harness often pins a
*pre-release*. That is the trap that
`.github/scripts/check_dependency_freshness.py` exists to make visible.

`requires-python` must stay aligned with what the pinned Home Assistant
requires. A looser bound makes uv keep a second, much older homeassistant entry
in the lockfile for unsupported interpreter markers, which silently pins CI to a
version nobody runs.

CI derives the Python version from the locked Home Assistant rather than a
hard-coded number, so it follows Dependabot automatically. `.python-version`
covers local development; the two agree because both track the lock.

``.github/dependabot.yml` opens a weekly pull request for the `uv` ecosystem, so a newer stable release arrives as a reviewable diff rather than going stale unnoticed. Updates are split into `framework` and `tooling`: Home Assistant, Pydantic and other framework libraries move together, while development tools stay isolated. Packages exact-pinned by Home Assistant, currently `aiohttp`, `pyjwt`, and the Electrolux SDK, are ignored as standalone Dependabot updates. Their locked versions follow Home Assistant; when a Home Assistant update changes one of them, update any direct exact constraints and the custom manifest minimum in the same PR. Repository drift guards enforce the match. A 7-day cooldown is set because Home Assistant and its test harness pin each other exactly, so a build created the moment something publishes routinely resolves to a pair that will not install together.

The weekly `Dependency freshness` job (`.github/scripts/check_dependency_freshness.py`) is the backstop for when such a PR is never opened or never merged. It runs on schedule and manual dispatch only, not on every push.`

## Files to never commit


- `*.log`
- `*.txt` used as script output
- `junit.xml` (CI artifact)
- `__pycache__/`, `.ruff_cache/`, `.mypy_cache/`, `.pytest_cache/`, `.coverage`
- `pyrightconfig.local.json` - but `pyrightconfig.json` **is** tracked, because
  without an explicit `pythonVersion` Pylance falls back to an older
  interpreter and reports errors that do not exist
- `.vscode/` is **tracked** on purpose - see `.gitignore`. Only
  `.vscode/*.local.json` stays local.
