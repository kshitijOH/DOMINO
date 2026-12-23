from typing import Protocol


class Provider(Protocol):
    def generate(self, data: str, *, repair: bool) -> str: ...


class MockProvider:
    def __init__(self, *responses: str):
        self.responses = iter(responses)
        self.calls: list[bool] = []

    def generate(self, data: str, *, repair: bool) -> str:
        self.calls.append(repair)
        return next(self.responses)
