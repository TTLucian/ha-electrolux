"""Evaluate Electrolux capability trigger conditions without mutating state."""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

_LOGGER: logging.Logger = logging.getLogger(__package__)

_VALUE_UNSET: Final = object()
_SUPPORTED_OPERATORS = frozenset({"eq", "ne", "and", "or", "lt", "le", "gt", "ge"})
_NUMERIC_VALUE_PATTERN = re.compile(r"^(?P<number>[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)(?:_(?P<suffix>.+))?$")


class _TriggerConditionError(ValueError):
    """A condition cannot be evaluated safely."""


@dataclass(frozen=True, slots=True)
class _ResolvedOperand:
    """One resolved value and its capability-defined ordering, when known."""

    value: Any
    order: tuple[str, ...] | None = None


def evaluate_trigger_condition(
    condition: Any,
    *,
    trigger_capability: str,
    reported_state: Mapping[str, Any],
    capabilities: Mapping[str, Any] | None = None,
    value_override: Any = _VALUE_UNSET,
) -> bool:
    """Return whether one trigger condition matches the supplied state.

    The ``value`` operand refers to ``trigger_capability``. It reads
    ``value_override`` when one was explicitly supplied, including ``None``;
    otherwise it reads the capability from ``reported_state``.

    This function deliberately performs no appliance-state mutation and does
    not resolve or merge trigger actions.
    """
    try:
        return _evaluate_condition(
            condition,
            trigger_capability=trigger_capability,
            reported_state=reported_state,
            capabilities=capabilities or {},
            value_override=value_override,
            depth=0,
        )
    except _TriggerConditionError as error:
        _LOGGER.debug(
            "Cannot evaluate trigger condition for %s: %s",
            trigger_capability,
            error,
        )
        return False


def _evaluate_condition(
    condition: Any,
    *,
    trigger_capability: str,
    reported_state: Mapping[str, Any],
    capabilities: Mapping[str, Any],
    value_override: Any,
    depth: int,
) -> bool:
    if depth > 64:
        raise _TriggerConditionError("nested conditions exceed the safe depth")
    if not isinstance(condition, Mapping):
        raise _TriggerConditionError("condition is not an object")
    if not condition:
        return True
    if "operand_1" not in condition or "operand_2" not in condition:
        raise _TriggerConditionError("condition is missing one or both operands")

    raw_operator = condition.get("operator", "eq")
    if not isinstance(raw_operator, str):
        raise _TriggerConditionError("operator is not a string")
    operator = raw_operator.casefold()
    if operator not in _SUPPORTED_OPERATORS:
        raise _TriggerConditionError(f"unsupported operator {raw_operator!r}")

    left = _resolve_operand(
        condition["operand_1"],
        trigger_capability=trigger_capability,
        reported_state=reported_state,
        capabilities=capabilities,
        value_override=value_override,
        depth=depth + 1,
    )
    right = _resolve_operand(
        condition["operand_2"],
        trigger_capability=trigger_capability,
        reported_state=reported_state,
        capabilities=capabilities,
        value_override=value_override,
        depth=depth + 1,
    )

    if operator in {"eq", "ne"}:
        equal = _values_equal(left.value, right.value)
        return equal if operator == "eq" else not equal

    if operator in {"and", "or"}:
        if not isinstance(left.value, bool) or not isinstance(right.value, bool):
            raise _TriggerConditionError(f"{operator} operands must both be booleans")
        return left.value and right.value if operator == "and" else left.value or right.value

    return _compare_ordered(left, right, operator)


def _resolve_operand(
    operand: Any,
    *,
    trigger_capability: str,
    reported_state: Mapping[str, Any],
    capabilities: Mapping[str, Any],
    value_override: Any,
    depth: int,
) -> _ResolvedOperand:
    if isinstance(operand, Mapping):
        if "operator" in operand or "operand_2" in operand:
            return _ResolvedOperand(
                _evaluate_condition(
                    operand,
                    trigger_capability=trigger_capability,
                    reported_state=reported_state,
                    capabilities=capabilities,
                    value_override=value_override,
                    depth=depth,
                )
            )

        if set(operand) == {"operand_1"}:
            reference = operand["operand_1"]
            if not isinstance(reference, str):
                raise _TriggerConditionError("capability reference is not a string")
            return _resolve_capability_value(
                reference,
                trigger_capability=trigger_capability,
                reported_state=reported_state,
                capabilities=capabilities,
                value_override=value_override,
            )

        if set(operand) == {"value"}:
            return _ResolvedOperand(_validate_scalar(operand["value"]))

        raise _TriggerConditionError("operand object has an unsupported shape")

    if isinstance(operand, str) and operand == "value":
        return _resolve_capability_value(
            "value",
            trigger_capability=trigger_capability,
            reported_state=reported_state,
            capabilities=capabilities,
            value_override=value_override,
        )

    return _ResolvedOperand(_validate_scalar(operand))


def _resolve_capability_value(
    reference: str,
    *,
    trigger_capability: str,
    reported_state: Mapping[str, Any],
    capabilities: Mapping[str, Any],
    value_override: Any,
) -> _ResolvedOperand:
    capability = trigger_capability if reference == "value" else reference
    if reference == "value" and value_override is not _VALUE_UNSET:
        value = value_override
    else:
        found, value = _path_value(reported_state, capability)
        if not found:
            raise _TriggerConditionError(f"capability {capability!r} is missing from reported state")

    return _ResolvedOperand(
        _validate_scalar(value),
        _capability_value_order(capabilities, capability),
    )


def _validate_scalar(value: Any) -> Any:
    if isinstance(value, Mapping) or isinstance(value, (list, tuple, set, frozenset)):
        raise _TriggerConditionError("operand resolved to a container value")
    return value


def _path_value(mapping: Mapping[str, Any], path: str) -> tuple[bool, Any]:
    if path in mapping:
        return True, mapping[path]

    current: Any = mapping
    for part in path.split("/"):
        if not isinstance(current, Mapping) or part not in current:
            return False, None
        current = current[part]
    return True, current


def _capability_value_order(capabilities: Mapping[str, Any], path: str) -> tuple[str, ...] | None:
    found, capability = _path_value(capabilities, path)
    if not found or not isinstance(capability, Mapping):
        return None
    values = capability.get("values")
    if not isinstance(values, Mapping):
        return None
    return tuple(str(value) for value in values)


def _values_equal(left: Any, right: Any) -> bool:
    if isinstance(left, str) and isinstance(right, str):
        return left.casefold() == right.casefold()
    return left == right


def _compare_ordered(left: _ResolvedOperand, right: _ResolvedOperand, operator: str) -> bool:
    ordered_results: list[int] = []
    for order in _unique_orders(left.order, right.order):
        left_index = _order_index(order, left.value)
        right_index = _order_index(order, right.value)
        if left_index is not None and right_index is not None:
            comparison = (left_index > right_index) - (left_index < right_index)
            if comparison not in ordered_results:
                ordered_results.append(comparison)

    if len(ordered_results) > 1:
        raise _TriggerConditionError("capability orderings disagree")
    if ordered_results:
        return _compare_sign(ordered_results[0], operator)

    left_number, left_suffix = _numeric_value(left.value)
    right_number, right_suffix = _numeric_value(right.value)
    if left_suffix != right_suffix:
        raise _TriggerConditionError("ordered operands use different units")
    comparison = (left_number > right_number) - (left_number < right_number)
    return _compare_sign(comparison, operator)


def _unique_orders(*orders: tuple[str, ...] | None) -> tuple[tuple[str, ...], ...]:
    unique: list[tuple[str, ...]] = []
    for order in orders:
        if order is not None and order not in unique:
            unique.append(order)
    return tuple(unique)


def _order_index(order: tuple[str, ...], value: Any) -> int | None:
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return None
    normalized = str(value).casefold()
    for index, candidate in enumerate(order):
        if candidate.casefold() == normalized:
            return index
    return None


def _numeric_value(value: Any) -> tuple[float, str]:
    if isinstance(value, bool):
        raise _TriggerConditionError("boolean is not an ordered numeric value")
    if isinstance(value, (int, float)):
        number = float(value)
        if not math.isfinite(number):
            raise _TriggerConditionError("numeric operand is not finite")
        return number, ""
    if not isinstance(value, str):
        raise _TriggerConditionError(f"operand {value!r} has no safe numeric or enum ordering")
    match = _NUMERIC_VALUE_PATTERN.fullmatch(value.strip())
    if match is None:
        raise _TriggerConditionError(f"operand {value!r} has no safe numeric or enum ordering")
    number = float(match.group("number"))
    if not math.isfinite(number):
        raise _TriggerConditionError("numeric operand is not finite")
    return number, (match.group("suffix") or "").casefold()


def _compare_sign(comparison: int, operator: str) -> bool:
    if operator == "lt":
        return comparison < 0
    if operator == "le":
        return comparison <= 0
    if operator == "gt":
        return comparison > 0
    if operator == "ge":
        return comparison >= 0
    raise AssertionError(f"unexpected comparison operator {operator}")
