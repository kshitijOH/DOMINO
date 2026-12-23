from decimal import Decimal, localcontext

import pytest
from pydantic import ValidationError

from domino.engine.interpreter import evaluate
from domino.engine.runner import compare
from domino.schemas.execution import Status
from domino.schemas.model import Binary, Constant, MathematicalModel, Reference


def var(name):
    return Reference(kind="variable", identifier=name)


def binary(op, left=None, right=None):
    return Binary(kind="binary", operator=op, left=left or var("a"), right=right or var("b"))


def model(expr):
    return MathematicalModel(identifier="m", version="1", output_metric="result", expression=expr)


@pytest.mark.parametrize("op,expected", [("+", 10), ("-", 6), ("*", 16), ("/", 4)])
def test_arithmetic(op, expected):
    assert evaluate(model(binary(op)), {"a": 8, "b": 2}).value == expected


def test_nested_and_immutable():
    expr = binary("*", binary("+"), Constant(kind="constant", value=3))
    m = model(expr)
    before = m.model_dump_json()
    values = {"a": 0.1, "b": 0.2}
    assert evaluate(m, values).value == Decimal("0.9")
    assert values == {"a": 0.1, "b": 0.2} and m.model_dump_json() == before


def test_precision_is_local():
    with localcontext() as context:
        context.prec = 2
        assert evaluate(model(binary("/")), {"a": 1, "b": 3}).value == Decimal("0." + "3"*34)
        assert context.prec == 2


@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan"), Decimal("NaN"),
                                    Decimal("sNaN"), 1e61, 1e-61, 10**1000, None, False, "1"])
def test_invalid_numbers(value):
    result = evaluate(model(var("a")), {"a": value})
    assert result.error and result.value is None


@pytest.mark.parametrize("a,b", [(1e60, 10), (1e-60, 0.1), (1e60, 1e60)])
def test_bounded_intermediate(a, b):
    expr = binary("/", binary("*"), var("b"))
    assert evaluate(model(expr), {"a": a, "b": b}).error.code == "numeric_limit"


def test_zero_division_and_missing():
    m = model(binary("/"))
    assert evaluate(m, {"a": 1, "b": 0}).error.code == "division_by_zero"
    assert evaluate(m, {"a": 1}).error.code == "missing_input"


def test_unsupported_operation_even_on_unchecked_copy():
    bad = binary("+").model_copy(update={"operator": "**"})
    assert evaluate(model(var("a")).model_copy(update={"expression": bad}), {}).error
    with pytest.raises(ValidationError):
        binary("**")


@pytest.mark.parametrize("balanced,levels", [(True, 6), (False, 15)])
def test_runtime_tree_limits(balanced, levels):
    node = var("a")
    for _ in range(levels):
        node = binary("+", node, node if balanced else var("a"))
    valid = model(node)
    assert evaluate(valid, {"a": 1}).value
    too_large = valid.model_copy(update={"expression": binary("+", node, var("a"))})
    assert evaluate(too_large, {"a": 1}).error.code == "expression_limit"


@pytest.mark.parametrize("op,passed", [
    ("<", False), ("<=", True), ("==", True), ("!=", False), (">=", True), (">", False)])
@pytest.mark.parametrize("threshold", [0, -5, 5])
def test_exact_boundary(op, passed, threshold):
    status, actual, margin, violation = compare(threshold, op, threshold, "INR")
    assert status == (Status.PASS if passed else Status.FAIL)
    assert actual == threshold and margin == violation == 0


@pytest.mark.parametrize("op,actual,threshold,margin,violation", [
    (">=", 2135000, 2500000, -365000, 365000), ("<=", 1080000, 1000000, -80000, 80000),
    ("==", -2, -1, -1, 1), ("!=", 0, -2, 2, 0), (">", -2, -3, 1, 0),
    ("<", 1, 0, -1, 1)])
def test_signed_margin(op, actual, threshold, margin, violation):
    assert compare(actual, op, threshold, "ratio")[2:] == (margin, violation)


@pytest.mark.parametrize("value,expected", [(1.005, "1.00"), (1.015, "1.02"), (-1.025, "-1.02")])
def test_money_rounding(value, expected):
    status, actual, *_ = compare(value, "==", Decimal(expected), "INR")
    assert status == Status.PASS and actual == Decimal(expected)
