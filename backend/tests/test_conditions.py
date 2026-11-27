"""
Tests for the condition evaluator. Run with:  pytest -v

These are plain function tests: no database, no server. Fast and simple.
"""

import pytest

from app.engine.conditions import evaluate_condition, get_field

DATA = {"order": {"total": 250, "status": "paid", "tags": ["vip", "new"]}, "name": "Asha"}


def cond(field, op, value):
    """Tiny helper so the tests below read nicely."""
    return {"field": field, "op": op, "value": value}


# ---- every operator, one true case and one false case ----

@pytest.mark.parametrize(
    "condition, expected",
    [
        (cond("order.total", ">", 100), True),
        (cond("order.total", ">", 300), False),
        (cond("order.total", "<", 300), True),
        (cond("order.total", "<", 100), False),
        (cond("order.total", ">=", 250), True),
        (cond("order.total", "<=", 249), False),
        (cond("order.status", "==", "paid"), True),
        (cond("order.status", "==", "refunded"), False),
        (cond("order.status", "!=", "refunded"), True),
        (cond("order.tags", "contains", "vip"), True),      # item in a list
        (cond("name", "contains", "sh"), True),             # text inside text
        (cond("order.tags", "contains", "gold"), False),
    ],
)
def test_operators(condition, expected):
    assert evaluate_condition(condition, DATA) is expected


# ---- edge cases we decided on ----

def test_missing_field_is_false():
    assert evaluate_condition(cond("order.coupon", "==", "X"), DATA) is False


def test_missing_field_is_false_even_for_not_equal():
    # Consistent rule: if the field isn't there, the answer is always False.
    assert evaluate_condition(cond("order.coupon", "!=", "X"), DATA) is False


def test_path_through_a_non_dict_is_missing():
    # "name" is text, so "name.first" can't exist.
    assert evaluate_condition(cond("name.first", "==", "A"), DATA) is False


def test_incomparable_types_are_false_not_a_crash():
    assert evaluate_condition(cond("name", ">", 5), DATA) is False
    assert evaluate_condition(cond("order.total", "contains", 2), DATA) is False


def test_none_value_is_not_confused_with_missing():
    data = {"coupon": None}
    assert evaluate_condition(cond("coupon", "==", None), data) is True


def test_unknown_operator_raises():
    with pytest.raises(ValueError):
        evaluate_condition(cond("order.total", "DROP", 1), DATA)


def test_get_field_walks_nested_path():
    assert get_field(DATA, "order.total") == 250
