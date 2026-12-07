"""Resolve active Electrolux trigger actions without applying them."""

from __future__ import annotations

import logging
from collections.abc import Iterator, Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from .trigger_conditions import evaluate_trigger_condition

_LOGGER: logging.Logger = logging.getLogger(__package__)
_NO_PROPOSED_VALUE = object()


@dataclass(frozen=True, slots=True)
class TriggerActionMatch:
    """One active action definition targeting the requested capability."""

    source_capability: str
    trigger_index: int
    action_index: int
    original_target: str
    target_capability: str
    condition: Any
    definition: dict[str, Any]


@dataclass(frozen=True, slots=True)
class TriggerDefaultAction:
    """A pure ``default`` action kept separate from constraint metadata."""

    match: TriggerActionMatch
    value: Any
    is_sentinel: bool


@dataclass(frozen=True, slots=True)
class TriggerActionFieldCandidate:
    """One active value candidate for a constraint field."""

    match: TriggerActionMatch
    field: str
    value: Any


@dataclass(frozen=True, slots=True)
class TriggerActionConflict:
    """Distinct active values for one field with no evidence-backed precedence."""

    field: str
    distinct_values: tuple[Any, ...]
    candidates: tuple[TriggerActionFieldCandidate, ...]


@dataclass(frozen=True, slots=True)
class TriggerActionResolution:
    """Read-only resolution of active actions for one target capability."""

    target_capability: str
    matches: tuple[TriggerActionMatch, ...]
    constraint_fields: dict[str, Any]
    defaults: tuple[TriggerDefaultAction, ...]
    conflicts: tuple[TriggerActionConflict, ...]

    @property
    def has_conflicts(self) -> bool:
        """Return whether one or more constraint fields have distinct values."""
        return bool(self.conflicts)


def resolve_trigger_actions(
    target_capability: str,
    *,
    capabilities: Mapping[str, Any],
    reported_state: Mapping[str, Any],
    proposed_capability: str | None = None,
    proposed_value: Any = _NO_PROPOSED_VALUE,
) -> TriggerActionResolution:
    """Return all active actions for ``target_capability``.

    ``proposed_capability`` identifies the one driver whose proposed state
    should replace its reported value during condition evaluation. Every other
    driver continues to use ``reported_state``. Pass ``None`` as
    ``proposed_value`` to represent an explicit proposed ``None``.

    The resolver does not apply a default, select a precedence rule, or mutate
    either input mapping.
    """
    has_proposed_value = proposed_value is not _NO_PROPOSED_VALUE
    if (proposed_capability is None) != (not has_proposed_value):
        raise ValueError("proposed_capability and proposed_value must be supplied together")
    if proposed_capability is not None and not proposed_capability:
        raise ValueError("proposed_capability cannot be empty")

    matches: list[TriggerActionMatch] = []
    field_candidates: dict[str, list[TriggerActionFieldCandidate]] = {}
    defaults: list[TriggerDefaultAction] = []

    for source_capability, capability in _iter_trigger_capabilities(capabilities):
        triggers = capability.get("triggers")
        if not isinstance(triggers, list):
            continue

        for trigger_index, trigger in enumerate(triggers):
            if not isinstance(trigger, Mapping):
                _LOGGER.debug(
                    "Skipping non-object trigger %s[%d]",
                    source_capability,
                    trigger_index,
                )
                continue

            if proposed_capability == source_capability:
                matches_condition = evaluate_trigger_condition(
                    trigger.get("condition", {}),
                    trigger_capability=source_capability,
                    reported_state=reported_state,
                    capabilities=capabilities,
                    value_override=proposed_value,
                )
            else:
                matches_condition = evaluate_trigger_condition(
                    trigger.get("condition", {}),
                    trigger_capability=source_capability,
                    reported_state=reported_state,
                    capabilities=capabilities,
                )
            if not matches_condition:
                continue

            actions = trigger.get("action")
            if not isinstance(actions, Mapping):
                _LOGGER.debug(
                    "Skipping non-object trigger action for %s[%d]",
                    source_capability,
                    trigger_index,
                )
                continue

            for action_index, (raw_target, raw_definition) in enumerate(actions.items()):
                if not isinstance(raw_target, str) or not raw_target:
                    _LOGGER.debug(
                        "Skipping invalid trigger target for %s[%d]",
                        source_capability,
                        trigger_index,
                    )
                    continue

                resolved_target = source_capability if raw_target == "$self" else raw_target
                if resolved_target != target_capability:
                    continue
                if not isinstance(raw_definition, Mapping):
                    _LOGGER.debug(
                        "Skipping non-object action definition for %s[%d] -> %s",
                        source_capability,
                        trigger_index,
                        resolved_target,
                    )
                    continue

                definition = deepcopy(dict(raw_definition))
                match = TriggerActionMatch(
                    source_capability=source_capability,
                    trigger_index=trigger_index,
                    action_index=action_index,
                    original_target=raw_target,
                    target_capability=resolved_target,
                    condition=deepcopy(trigger.get("condition", {})),
                    definition=definition,
                )
                matches.append(match)

                if set(definition) == {"default"}:
                    default_value = definition["default"]
                    defaults.append(
                        TriggerDefaultAction(
                            match=match,
                            value=deepcopy(default_value),
                            is_sentinel=default_value == "$default",
                        )
                    )
                    continue

                for field, value in definition.items():
                    field_candidates.setdefault(field, []).append(
                        TriggerActionFieldCandidate(
                            match=match,
                            field=field,
                            value=deepcopy(value),
                        )
                    )

    constraint_fields: dict[str, Any] = {}
    conflicts: list[TriggerActionConflict] = []
    for field, candidates in field_candidates.items():
        distinct_values: list[Any] = []
        for candidate in candidates:
            if not any(_values_identical(candidate.value, value) for value in distinct_values):
                distinct_values.append(candidate.value)

        if len(distinct_values) == 1:
            constraint_fields[field] = deepcopy(distinct_values[0])
            continue

        conflicts.append(
            TriggerActionConflict(
                field=field,
                distinct_values=tuple(deepcopy(value) for value in distinct_values),
                candidates=tuple(candidates),
            )
        )

    return TriggerActionResolution(
        target_capability=target_capability,
        matches=tuple(matches),
        constraint_fields=constraint_fields,
        defaults=tuple(defaults),
        conflicts=tuple(conflicts),
    )


def _iter_trigger_capabilities(
    capabilities: Mapping[str, Any],
    prefix: str = "",
) -> Iterator[tuple[str, Mapping[str, Any]]]:
    """Yield trigger-bearing capability definitions in stable input order."""
    for raw_key, raw_capability in capabilities.items():
        if not isinstance(raw_key, str) or not isinstance(raw_capability, Mapping):
            continue
        path = f"{prefix}/{raw_key}" if prefix else raw_key
        if "triggers" in raw_capability:
            yield path, raw_capability
            continue
        if "access" in raw_capability or "type" in raw_capability:
            continue
        yield from _iter_trigger_capabilities(raw_capability, path)


def _values_identical(left: Any, right: Any) -> bool:
    """Compare API values without allowing Python's ``1 == True`` coercion."""
    if type(left) is not type(right):
        return False
    if isinstance(left, Mapping):
        if len(left) != len(right) or left.keys() != right.keys():
            return False
        return all(_values_identical(left[key], right[key]) for key in left)
    if isinstance(left, (list, tuple)):
        return len(left) == len(right) and all(
            _values_identical(left_value, right_value) for left_value, right_value in zip(left, right, strict=True)
        )
    return bool(left == right)
