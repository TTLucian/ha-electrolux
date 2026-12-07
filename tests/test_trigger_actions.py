"""Tests for pure Electrolux trigger-action resolution."""

from copy import deepcopy
from typing import Any

import pytest

from custom_components.electrolux_custom.trigger_actions import resolve_trigger_actions


def _condition(expected: Any, *, capability: str = "mode") -> dict[str, Any]:
    return {
        "operator": "eq",
        "operand_1": "value" if capability == "mode" else {"operand_1": capability},
        "operand_2": expected,
    }


def test_resolves_only_active_actions_for_target() -> None:
    capabilities = {
        "mode": {
            "triggers": [
                {
                    "condition": _condition("MANUAL"),
                    "action": {"fanSpeedSetting": {"access": "readwrite"}},
                },
                {
                    "condition": _condition("AUTO"),
                    "action": {"fanSpeedSetting": {"access": "read"}},
                },
            ]
        }
    }

    result = resolve_trigger_actions(
        "fanSpeedSetting",
        capabilities=capabilities,
        reported_state={"mode": "MANUAL"},
    )

    assert result.constraint_fields == {"access": "readwrite"}
    assert len(result.matches) == 1
    assert result.matches[0].source_capability == "mode"
    assert result.matches[0].trigger_index == 0


def test_proposed_value_applies_only_to_changed_driver() -> None:
    capabilities = {
        "mode": {
            "triggers": [
                {
                    "condition": _condition("AUTO"),
                    "action": {"fanSpeedSetting": {"disabled": True}},
                }
            ]
        },
        "remoteControl": {
            "triggers": [
                {
                    "condition": _condition("LOCKED", capability="remoteControl"),
                    "action": {"fanSpeedSetting": {"access": "read"}},
                }
            ]
        },
    }

    result = resolve_trigger_actions(
        "fanSpeedSetting",
        capabilities=capabilities,
        reported_state={"mode": "MANUAL", "remoteControl": "ENABLED"},
        proposed_capability="mode",
        proposed_value="AUTO",
    )

    assert result.constraint_fields == {"disabled": True}
    assert [match.source_capability for match in result.matches] == ["mode"]


def test_proposed_mode_reproduces_real_ac_access_conflict() -> None:
    capabilities = {
        "mode": {
            "triggers": [
                {
                    "condition": _condition("DRY"),
                    "action": {
                        "fanSpeedSetting": {
                            "access": "readwrite",
                            "values": {
                                "AUTO": {},
                                "HIGH": {},
                                "LOW": {},
                                "MIDDLE": {},
                            },
                        }
                    },
                },
                {
                    "condition": _condition("DRY"),
                    "action": {
                        "fanSpeedSetting": {
                            "access": "read",
                        }
                    },
                },
                {
                    "condition": _condition("MANUAL"),
                    "action": {
                        "fanSpeedSetting": {
                            "disabled": True,
                        }
                    },
                },
            ]
        }
    }

    result = resolve_trigger_actions(
        "fanSpeedSetting",
        capabilities=capabilities,
        reported_state={"mode": "MANUAL"},
        proposed_capability="mode",
        proposed_value="DRY",
    )

    assert result.constraint_fields == {
        "values": {
            "AUTO": {},
            "HIGH": {},
            "LOW": {},
            "MIDDLE": {},
        }
    }
    assert len(result.matches) == 2
    assert len(result.conflicts) == 1
    assert result.conflicts[0].field == "access"
    assert result.conflicts[0].distinct_values == ("readwrite", "read")


def test_explicit_none_proposed_value_is_evaluated() -> None:
    capabilities = {
        "mode": {
            "triggers": [
                {
                    "condition": {
                        "operator": "eq",
                        "operand_1": "value",
                        "operand_2": {"value": None},
                    },
                    "action": {"fanSpeedSetting": {"disabled": True}},
                }
            ]
        }
    }

    result = resolve_trigger_actions(
        "fanSpeedSetting",
        capabilities=capabilities,
        reported_state={"mode": "AUTO"},
        proposed_capability="mode",
        proposed_value=None,
    )

    assert result.constraint_fields == {"disabled": True}


def test_proposed_pair_must_be_supplied_together() -> None:
    with pytest.raises(ValueError):
        resolve_trigger_actions(
            "target",
            capabilities={},
            reported_state={},
            proposed_capability="mode",
        )
    with pytest.raises(ValueError):
        resolve_trigger_actions(
            "target",
            capabilities={},
            reported_state={},
            proposed_value="AUTO",
        )


def test_resolves_self_target_to_nested_source_capability() -> None:
    capabilities = {
        "hobZone1": {
            "targetDuration": {
                "triggers": [
                    {
                        "condition": _condition("RUNNING"),
                        "action": {"$self": {"access": "readwrite"}},
                    }
                ]
            }
        }
    }

    result = resolve_trigger_actions(
        "hobZone1/targetDuration",
        capabilities=capabilities,
        reported_state={"hobZone1": {"targetDuration": "RUNNING"}},
    )

    assert result.constraint_fields == {"access": "readwrite"}
    assert result.matches[0].source_capability == "hobZone1/targetDuration"
    assert result.matches[0].original_target == "$self"
    assert result.matches[0].target_capability == "hobZone1/targetDuration"


def test_flat_slash_capability_and_nested_path_are_both_supported() -> None:
    flat_result = resolve_trigger_actions(
        "targetDuration",
        capabilities={
            "hobZone1/targetDuration": {
                "triggers": [
                    {
                        "condition": _condition("RUNNING"),
                        "action": {"targetDuration": {"access": "read"}},
                    }
                ]
            }
        },
        reported_state={"hobZone1/targetDuration": "RUNNING"},
    )

    nested_result = resolve_trigger_actions(
        "targetDuration",
        capabilities={
            "hobZone1": {
                "targetDuration": {
                    "triggers": [
                        {
                            "condition": _condition("RUNNING"),
                            "action": {"targetDuration": {"access": "read"}},
                        }
                    ]
                }
            }
        },
        reported_state={"hobZone1": {"targetDuration": "RUNNING"}},
    )

    assert flat_result.constraint_fields == {"access": "read"}
    assert nested_result.constraint_fields == {"access": "read"}


def test_composes_disjoint_constraint_fields() -> None:
    capabilities = {
        "mode": {
            "triggers": [
                {
                    "condition": _condition("AUTO"),
                    "action": {
                        "fanSpeedSetting": {
                            "access": "read",
                            "disabled": True,
                            "values": {"AUTO": {}},
                        }
                    },
                }
            ]
        }
    }

    result = resolve_trigger_actions(
        "fanSpeedSetting",
        capabilities=capabilities,
        reported_state={"mode": "AUTO"},
    )

    assert result.constraint_fields == {
        "access": "read",
        "disabled": True,
        "values": {"AUTO": {}},
    }
    assert result.conflicts == ()


def test_absent_condition_matches_the_action() -> None:
    capabilities = {
        "mode": {
            "triggers": [
                {
                    "action": {
                        "fanSpeedSetting": {
                            "access": "readwrite",
                        }
                    }
                }
            ]
        }
    }

    result = resolve_trigger_actions(
        "fanSpeedSetting",
        capabilities=capabilities,
        reported_state={},
    )

    assert result.constraint_fields == {"access": "readwrite"}


def test_identical_repeated_fields_are_composed_once() -> None:
    capabilities = {
        "mode": {
            "triggers": [
                {
                    "condition": _condition("AUTO"),
                    "action": {"target": {"access": "read"}},
                }
            ]
        },
        "availability": {
            "triggers": [
                {
                    "condition": _condition("AUTO", capability="availability"),
                    "action": {"target": {"access": "read"}},
                }
            ]
        },
    }

    result = resolve_trigger_actions(
        "target",
        capabilities=capabilities,
        reported_state={"mode": "AUTO", "availability": "AUTO"},
    )

    assert result.constraint_fields == {"access": "read"}
    assert result.conflicts == ()
    assert len(result.matches) == 2


def test_multiple_matching_triggers_from_one_driver_can_conflict() -> None:
    capabilities = {
        "mode": {
            "triggers": [
                {
                    "condition": _condition("AUTO"),
                    "action": {"target": {"disabled": False}},
                },
                {
                    "condition": {
                        "operator": "ne",
                        "operand_1": "value",
                        "operand_2": "OFF",
                    },
                    "action": {"target": {"disabled": True}},
                },
            ]
        }
    }

    result = resolve_trigger_actions(
        "target",
        capabilities=capabilities,
        reported_state={"mode": "AUTO"},
    )

    assert len(result.matches) == 2
    assert len(result.conflicts) == 1
    assert [candidate.match.trigger_index for candidate in result.conflicts[0].candidates] == [0, 1]


@pytest.mark.parametrize(
    ("field", "left", "right"),
    [
        ("access", "read", "readwrite"),
        ("disabled", False, True),
        ("values", {"ON": {}}, {"STOPRESET": {}}),
        ("min", 1, 2),
        ("max", 5, 10),
        ("step", 1, 2),
    ],
)
def test_distinct_same_field_values_are_explicit_conflicts(
    field: str,
    left: Any,
    right: Any,
) -> None:
    capabilities = {
        "first": {
            "triggers": [
                {
                    "condition": _condition("ON", capability="first"),
                    "action": {"target": {field: left}},
                }
            ]
        },
        "second": {
            "triggers": [
                {
                    "condition": _condition("ON", capability="second"),
                    "action": {"target": {field: right}},
                }
            ]
        },
    }

    result = resolve_trigger_actions(
        "target",
        capabilities=capabilities,
        reported_state={"first": "ON", "second": "ON"},
    )

    assert field not in result.constraint_fields
    assert len(result.conflicts) == 1
    conflict = result.conflicts[0]
    assert conflict.field == field
    assert len(conflict.distinct_values) == 2
    assert [candidate.match.source_capability for candidate in conflict.candidates] == [
        "first",
        "second",
    ]


def test_strict_values_do_not_treat_boolean_and_integer_as_identical() -> None:
    capabilities = {
        "first": {
            "triggers": [
                {
                    "condition": _condition("ON", capability="first"),
                    "action": {"target": {"disabled": True}},
                }
            ]
        },
        "second": {
            "triggers": [
                {
                    "condition": _condition("ON", capability="second"),
                    "action": {"target": {"disabled": 1}},
                }
            ]
        },
    }

    result = resolve_trigger_actions(
        "target",
        capabilities=capabilities,
        reported_state={"first": "ON", "second": "ON"},
    )

    assert len(result.conflicts) == 1
    assert result.conflicts[0].field == "disabled"


def test_pure_defaults_are_separate_from_constraint_fields() -> None:
    capabilities = {
        "option": {
            "triggers": [
                {
                    "condition": _condition("ON", capability="option"),
                    "action": {"other": {"default": False}},
                },
                {
                    "condition": _condition("OFF", capability="option"),
                    "action": {"other": {"default": "$default"}},
                },
                {
                    "condition": _condition("ON", capability="option"),
                    "action": {
                        "other": {
                            "default": True,
                            "access": "readwrite",
                        }
                    },
                },
            ]
        }
    }

    result = resolve_trigger_actions(
        "other",
        capabilities=capabilities,
        reported_state={"option": "ON"},
    )

    assert result.constraint_fields == {"default": True, "access": "readwrite"}
    assert len(result.defaults) == 1
    assert result.defaults[0].value is False
    assert result.defaults[0].is_sentinel is False


def test_default_sentinel_is_retained_as_explicit_separate_default() -> None:
    capabilities = {
        "mode": {
            "triggers": [
                {
                    "condition": _condition("AUTO"),
                    "action": {"target": {"default": "$default"}},
                }
            ]
        }
    }

    result = resolve_trigger_actions(
        "target",
        capabilities=capabilities,
        reported_state={"mode": "AUTO"},
    )

    assert len(result.defaults) == 1
    assert result.defaults[0].value == "$default"
    assert result.defaults[0].is_sentinel is True
    assert result.constraint_fields == {}


def test_match_and_action_order_is_stable() -> None:
    capabilities = {
        "first": {
            "triggers": [
                {
                    "condition": _condition("ON", capability="first"),
                    "action": {
                        "target": {"disabled": True},
                        "$self": {"access": "readwrite"},
                    },
                },
                {
                    "condition": _condition("ON", capability="first"),
                    "action": {"target": {"values": {"ON": {}}}},
                },
            ]
        },
        "second": {
            "triggers": [
                {
                    "condition": _condition("ON", capability="second"),
                    "action": {"target": {"min": 1}},
                }
            ]
        },
    }

    result = resolve_trigger_actions(
        "target",
        capabilities=capabilities,
        reported_state={"first": "ON", "second": "ON"},
    )

    assert [
        (
            match.source_capability,
            match.trigger_index,
            match.action_index,
            match.original_target,
        )
        for match in result.matches
    ] == [
        ("first", 0, 0, "target"),
        ("first", 1, 0, "target"),
        ("second", 0, 0, "target"),
    ]


def test_resolver_does_not_mutate_capabilities_or_reported_state() -> None:
    capabilities = {
        "mode": {
            "triggers": [
                {
                    "condition": _condition("AUTO"),
                    "action": {"target": {"values": {"AUTO": {}}}},
                }
            ]
        }
    }
    reported_state = {"mode": "AUTO"}
    original_capabilities = deepcopy(capabilities)
    original_reported = deepcopy(reported_state)

    result = resolve_trigger_actions(
        "target",
        capabilities=capabilities,
        reported_state=reported_state,
    )
    result.constraint_fields["values"]["AUTO"]["mutated"] = True
    result.matches[0].definition["values"]["AUTO"]["mutated"] = True

    assert capabilities == original_capabilities
    assert reported_state == original_reported


def test_malformed_action_shapes_are_skipped() -> None:
    capabilities = {
        "mode": {
            "triggers": [
                {"condition": _condition("AUTO"), "action": []},
                {"condition": _condition("AUTO"), "action": {"target": 7}},
                {"condition": _condition("AUTO"), "action": {"": {"access": "read"}}},
            ]
        }
    }

    assert (
        resolve_trigger_actions(
            "target",
            capabilities=capabilities,
            reported_state={"mode": "AUTO"},
        ).matches
        == ()
    )


def test_action_resolution_is_case_sensitive_for_capability_paths() -> None:
    capabilities = {
        "mode": {
            "triggers": [
                {
                    "condition": _condition("AUTO"),
                    "action": {"Fanspeed": {"access": "read"}},
                }
            ]
        }
    }

    exact = resolve_trigger_actions(
        "Fanspeed",
        capabilities=capabilities,
        reported_state={"mode": "AUTO"},
    )
    alternate_case = resolve_trigger_actions(
        "FanSpeed",
        capabilities=capabilities,
        reported_state={"mode": "AUTO"},
    )

    assert exact.matches
    assert not alternate_case.matches
