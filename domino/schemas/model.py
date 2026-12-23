from typing import Annotated, Literal

from pydantic import Field, field_validator

from .evidence import Number, Record, Text

MAX_DEPTH = 16
MAX_NODES = 127


class Constant(Record):
    kind: Literal["constant"]
    value: Number


class Reference(Record):
    kind: Literal["variable"]
    identifier: Text


class Binary(Record):
    kind: Literal["binary"]
    operator: Literal["+", "-", "*", "/"]
    left: "Expression"
    right: "Expression"


Expression = Annotated[Constant | Reference | Binary, Field(discriminator="kind")]
Binary.model_rebuild()


class MathematicalModel(Record):
    identifier: Text
    version: Text
    output_metric: Text
    expression: Expression

    @field_validator("expression", mode="before")
    @classmethod
    def limit_tree(cls, root):
        stack = [(root, 1)]
        count = 0
        while stack:
            node, depth = stack.pop()
            count += 1
            if depth > MAX_DEPTH or count > MAX_NODES:
                raise ValueError("expression exceeds limits")
            if isinstance(node, Binary):
                node = vars(node)
            if isinstance(node, dict) and node.get("kind") == "binary":
                stack.extend((node.get(key), depth + 1) for key in ("left", "right"))
        return root

    def references(self) -> set[str]:
        names = set()
        stack = [self.expression]
        while stack:
            node = stack.pop()
            if isinstance(node, Reference):
                names.add(node.identifier)
            elif isinstance(node, Binary):
                stack.extend((node.left, node.right))
        return names
