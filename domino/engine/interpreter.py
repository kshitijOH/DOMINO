"""Bounded arithmetic only. Business execution must go through the compiler and runner."""
from decimal import (Context, Decimal, DecimalException, DivisionByZero, InvalidOperation,
                     Overflow, ROUND_HALF_EVEN, Subnormal, Underflow, localcontext)
from operator import add, mul, sub, truediv

from domino.schemas.evidence import Record
from domino.schemas.execution import Issue
from domino.schemas.model import MAX_DEPTH, MAX_NODES, Binary, Constant, MathematicalModel, Reference

OPS = {"+": add, "-": sub, "*": mul, "/": truediv}
ARITHMETIC = Context(prec=34, rounding=ROUND_HALF_EVEN, Emin=-60, Emax=60,
                     traps=[DivisionByZero, InvalidOperation, Overflow, Underflow, Subnormal])


class Evaluation(Record):
    value: Decimal | None = None
    error: Issue | None = None


def number(value) -> Decimal:
    if type(value) not in (int, float, Decimal) or (type(value) is int and value.bit_length() > 204):
        raise ValueError("invalid_number")
    n = value if isinstance(value, Decimal) else Decimal(str(value))
    if not n.is_finite():
        raise ValueError("nonfinite")
    if not n:
        return Decimal(0)
    if len(n.as_tuple().digits) > 34 or not -60 <= n.adjusted() <= 60:
        raise ValueError("numeric_limit")
    return n


def evaluate(model: MathematicalModel, inputs: dict) -> Evaluation:
    """Return one value or a fixed error code, without interpreting strings."""
    count = 0

    def visit(node, depth):
        nonlocal count
        count += 1
        if count > MAX_NODES or depth > MAX_DEPTH:
            raise ValueError("expression_limit")
        if type(node) is Reference and node.kind == "variable":
            if node.identifier not in values:
                raise KeyError
            return values[node.identifier]
        if type(node) is Constant and node.kind == "constant":
            return number(node.value)
        if type(node) is not Binary or node.kind != "binary" or node.operator not in OPS:
            raise ValueError("unsupported_expression")
        lhs = visit(node.left, depth + 1)
        rhs = visit(node.right, depth + 1)
        if node.operator == "/" and not rhs:
            raise DivisionByZero
        return number(OPS[node.operator](lhs, rhs))

    try:
        if type(model) is not MathematicalModel or type(inputs) is not dict or len(inputs) > 96:
            raise ValueError("invalid_arguments")
        values = {key: number(value) for key, value in inputs.items()}
        with localcontext(ARITHMETIC):
            return Evaluation(value=visit(model.expression, 1))
    except KeyError:
        code = "missing_input"
    except DivisionByZero:
        code = "division_by_zero"
    except DecimalException:
        code = "numeric_limit"
    except ValueError as exc:
        code = str(exc) if str(exc) in {
            "invalid_number", "nonfinite", "numeric_limit", "expression_limit",
            "unsupported_expression", "invalid_arguments",
        } else "invalid_expression"
    except (TypeError, AttributeError):
        code = "invalid_expression"
    return Evaluation(error=Issue(code=code))
