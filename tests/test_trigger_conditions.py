"""Tests for pure Electrolux trigger-condition evaluation."""

import logging
from typing import Any

import pytest

from custom_components.electrolux_custom.trigger_conditions import evaluate_trigger_condition


def _evaluate(
    condition: Any,
    reported: dict[str, Any] | None = None,
    *,
    trigger_capability: str = "mode",
    capabilities: dict[str, Any] | None = None,
    **kwargs: Any,
) -> bool:
    return evaluate_trigger_condition(
        condition,
        trigger_capability=trigger_capability,
        reported_state=reported or {},
        capabilities=capabilities,
        **kwargs,
    )


def test_empty_condition_matches() -> None:
    assert _evaluate({}) is True


def test_case_insensitive_enum_equality_and_inequality() -> None:
    assert _evaluate(
        {"operator": "eq", "operand_1": "value", "operand_2": "manual"},
        {"mode": "Manual"},
    )
    assert _evaluate(
        {"operator": "ne", "operand_1": "value", "operand_2": "AUTO"},
        {"mode": "Manual"},
    )


def test_named_capability_reference_resolves_nested_reported_state() -> None:
    condition = {
        "operator": "eq",
        "operand_1": {"operand_1": "userSelections/analogSpinSpeed"},
        "operand_2": "1000_RPM",
    }

    assert _evaluate(
        condition,
        {"userSelections": {"analogSpinSpeed": "1000_RPM"}},
    )
    assert _evaluate(
        condition,
        {"userSelections/analogSpinSpeed": "1000_RPM"},
    )


def test_literal_wrapper_is_not_treated_as_capability_reference() -> None:
    assert _evaluate(
        {
            "operator": "eq",
            "operand_1": {"value": "mode"},
            "operand_2": "mode",
        },
        {"mode": "AUTO"},
    )


def test_explicit_value_override_wins_over_reported_state() -> None:
    condition = {
        "operator": "eq",
        "operand_1": "value",
        "operand_2": "Manual",
    }

    assert not _evaluate(condition, {"mode": "Auto"})
    assert _evaluate(condition, {"mode": "Auto"}, value_override="Manual")


def test_explicit_none_override_is_distinct_from_missing_override() -> None:
    condition = {
        "operator": "eq",
        "operand_1": "value",
        "operand_2": {"value": None},
    }

    assert not _evaluate(condition, {"mode": "Auto"})
    assert _evaluate(condition, {"mode": "Auto"}, value_override=None)


def test_missing_trigger_value_fails_safely(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG, logger="custom_components.electrolux_custom"):
        assert not _evaluate({"operator": "eq", "operand_1": "value", "operand_2": "Auto"})

    assert "is missing from reported state" in caplog.text


def test_nested_and_or_conditions_use_boolean_results() -> None:
    condition = {
        "operator": "and",
        "operand_1": {
            "operator": "eq",
            "operand_1": "value",
            "operand_2": "AUTO",
        },
        "operand_2": {
            "operator": "or",
            "operand_1": {
                "operator": "eq",
                "operand_1": {"operand_1": "fanSpeedSetting"},
                "operand_2": "LOW",
            },
            "operand_2": {
                "operator": "eq",
                "operand_1": {"operand_1": "fanSpeedSetting"},
                "operand_2": "AUTO",
            },
        },
    }

    assert _evaluate(
        condition,
        {"mode": "Auto", "fanSpeedSetting": "Low"},
    )


@pytest.mark.parametrize(
    ("operator", "left", "right", "expected"),
    [
        ("lt", 2, 3, True),
        ("le", 3, 3, True),
        ("gt", 4, 3, True),
        ("ge", 3, 3, True),
        ("lt", "30_CELSIUS", "40_CELSIUS", True),
        ("ge", "1000_RPM", "1000_RPM", True),
    ],
)
def test_numeric_ordering(
    operator: str,
    left: int | str,
    right: int | str,
    expected: bool,
) -> None:
    assert (
        _evaluate(
            {
                "operator": operator,
                "operand_1": {"value": left},
                "operand_2": {"value": right},
            }
        )
        is expected
    )


def test_numeric_ordering_rejects_different_units() -> None:
    assert not _evaluate(
        {
            "operator": "lt",
            "operand_1": {"value": "30_CELSIUS"},
            "operand_2": {"value": "40_FAHRENHEIT"},
        }
    )


@pytest.mark.parametrize(
    ("value", "operator", "expected"),
    [
        ("BREEZE", "ge", True),
        ("STEP_2", "lt", True),
        ("STEP_3", "le", True),
        ("STEP_4", "gt", True),
    ],
)
def test_capability_value_order_supports_non_numeric_enums(
    value: str,
    operator: str,
    expected: bool,
) -> None:
    capabilities: dict[str, Any] = {
        "hoodFanLevel": {
            "values": {
                "BREEZE": {},
                "STEP_1": {},
                "STEP_2": {},
                "STEP_3": {},
                "STEP_4": {},
            }
        }
    }
    boundary = "BREEZE" if value == "BREEZE" else "STEP_3"

    assert (
        _evaluate(
            {
                "operator": operator,
                "operand_1": "value",
                "operand_2": boundary,
            },
            {"hoodFanLevel": value},
            trigger_capability="hoodFanLevel",
            capabilities=capabilities,
        )
        is expected
    )


def test_nested_capability_reference_uses_nested_capability_value_order() -> None:
    capabilities: dict[str, Any] = {
        "userSelections": {
            "analogSpinSpeed": {
                "values": {
                    "800_RPM": {},
                    "1000_RPM": {},
                    "1200_RPM": {},
                }
            }
        }
    }

    assert _evaluate(
        {
            "operator": "gt",
            "operand_1": {"operand_1": "userSelections/analogSpinSpeed"},
            "operand_2": "1000_RPM",
        },
        {"userSelections": {"analogSpinSpeed": "1200_RPM"}},
        capabilities=capabilities,
    )


@pytest.mark.parametrize(
    "condition",
    [
        None,
        [],
        {"operator": "eq", "operand_1": "value"},
        {"operator": "eq", "operand_1": [], "operand_2": "AUTO"},
        {"operator": "and", "operand_1": "not-a-bool", "operand_2": True},
        {"operator": "xor", "operand_1": True, "operand_2": False},
        {"operand_1": "value", "operand_2": "AUTO", "operator": 1},
    ],
)
def test_malformed_conditions_fail_safely(condition: Any) -> None:
    assert not _evaluate(condition, {"mode": "AUTO"})


def test_container_literal_is_not_interpreted_as_truthy() -> None:
    assert not _evaluate(
        {
            "operator": "or",
            "operand_1": {"value": ["not-empty"]},
            "operand_2": False,
        }
    )
