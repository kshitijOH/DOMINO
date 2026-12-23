"""Independent comparison against fixture outputs, never supplied to the interpreter."""
from decimal import Decimal

from domino.engine.compiler import compile_tests
from domino.engine.runner import run
from domino.schemas.approval import Reviews
from domino.schemas.decision_test import Specification
from domino.schemas.execution import Status
from scripts.demo_decision_tests import FIXTURE, reviewed_fixture


def main():
    plan, cases, reviews = reviewed_fixture()
    spec = Specification.model_validate_json(FIXTURE.read_bytes())
    for case, reference in zip(cases, spec.scenarios, strict=True):
        suite = compile_tests(plan, case, reviews)
        if run(suite, Reviews(fixture_only=True)).status != Status.INVALID:
            raise RuntimeError("missing approval accepted")
        result = run(suite, reviews)
        print(case.identifier, result.status.value)
        actual = {t.requirement.target_metric: t.actual for t in result.tests}
        for t in result.tests:
            print(f"  {t.requirement.target_metric} {t.actual} {t.requirement.unit} "
                  f"{t.status.value} margin={t.margin} violation={t.violation}")
        for key, value in reference.hypothetical_outputs.items():
            if actual.get(key) != Decimal(str(value)):
                raise RuntimeError(f"{case.identifier} {key}: expected {value}, got {actual.get(key)}")
        if len(result.tests) != 3 or result.status not in (Status.PASS, Status.FAIL):
            raise RuntimeError("invalid fixture result")
    print("Fixture references reproduced. Approval gate verified.")


if __name__ == "__main__":
    main()
