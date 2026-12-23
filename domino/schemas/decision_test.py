from typing import Literal, Self

from pydantic import model_validator

from .decision import DecisionInput
from .evidence import Number, Record, Text
from .model import MathematicalModel


class DecisionTest(Record):
    identifier: Text
    target_metric: Text
    operator: Literal["<", "<=", "==", "!=", ">=", ">"]
    threshold: Number
    scenario_scope: Text


class Scenario(Record):
    identifier: Text
    overrides: dict[Text, Number]
    hypothetical_outputs: dict[Text, Number]


class Specification(Record):
    decision: DecisionInput
    models: tuple[MathematicalModel, ...]
    scenarios: tuple[Scenario, ...]
    tests: tuple[DecisionTest, ...]

    @model_validator(mode="after")
    def validate_links(self) -> Self:
        variables = {v.identifier: v for v in self.decision.variables}
        ids = set(variables) | {a.identifier for a in self.decision.assumptions}
        metrics = set(variables)
        scopes = {"all"}
        for item in (*self.models, *self.scenarios, *self.tests):
            if item.identifier in ids:
                raise ValueError("duplicate identifier")
            ids.add(item.identifier)
        for model in self.models:
            if model.references() - variables.keys() or model.output_metric in metrics:
                raise ValueError("unknown variable or ambiguous metric")
            metrics.add(model.output_metric)
        for scenario in self.scenarios:
            if scenario.identifier == "all" or scenario.hypothetical_outputs.keys() - metrics:
                raise ValueError("reserved scope or unknown metric")
            scopes.add(scenario.identifier)
            for name, value in scenario.overrides.items():
                if name not in variables:
                    raise ValueError("unknown override")
                bounds = variables[name].approved_bounds
                if bounds and not bounds.lower <= value <= bounds.upper:
                    raise ValueError("override outside bounds")
        for test in self.tests:
            if test.target_metric not in metrics or test.scenario_scope not in scopes:
                raise ValueError("unknown metric or scenario")
        return self
