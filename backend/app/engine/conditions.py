"""
engine/conditions.py - decides if a condition is TRUE or FALSE.

Example condition (this is what gets stored in the database):
    {"field": "order.total", "op": ">", "value": 100}

Example data (what the trigger sent when the workflow started):
    {"order": {"total": 250}}

Result: True, because 250 > 100.

Why not just use Python's eval()? Because eval would run ANY code a user
typed, which is dangerous. Here we only support the fixed list of
comparisons below, so there is nothing to exploit.
"""

from typing import Any

# A tiny "lookup table": each operator name maps to a small function that
# compares two values. Adding a new operator later = adding one line here.
OPERATORS = {
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    ">": lambda a, b: a > b,
    "<": lambda a, b: a < b,
    ">=": lambda a, b: a >= b,
    "<=": lambda a, b: a <= b,
    # "contains" works for text ("hello" contains "ell") and lists.
    "contains": lambda a, b: b in a,
}

# A unique marker meaning "this field does not exist".
# We can't use None for that, because None could be a real value in the data.
_MISSING = object()


def get_field(data: dict, path: str) -> Any:
    """
    Look up a value using a dotted path.

        get_field({"order": {"total": 250}}, "order.total")  ->  250

    We walk down one level per dot. If any level is missing, we return
    _MISSING instead of crashing.
    """
    current: Any = data
    for key in path.split("."):
        if isinstance(current, dict) and key in current:
            current = current[key]
        else:
            return _MISSING
    return current


def evaluate_condition(condition: dict, data: dict) -> bool:
    """
    Return True or False for one condition.

    Rules we decided on (and will explain in the README):
      * Field is missing from the data      -> False
      * Values can't be compared (5 > "hi") -> False
      * Unknown operator                    -> raise an error, because that is
                                               a bug in the workflow, not a
                                               normal "no".
    """
    op = condition["op"]
    if op not in OPERATORS:
        raise ValueError(f"Unknown operator: {op!r}")

    actual = get_field(data, condition["field"])
    if actual is _MISSING:
        return False

    try:
        return bool(OPERATORS[op](actual, condition["value"]))
    except TypeError:
        # e.g. comparing a number with text, or "contains" on a number.
        # A failed comparison simply means "the condition is not met".
        return False
