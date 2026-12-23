import json
import socket

import pytest

from scripts.test_discovery import fixture, mock_draft


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def block(*args, **kwargs):
        pytest.fail("network disabled in offline suite")

    monkeypatch.setattr(socket.socket, "connect", block)
    monkeypatch.setattr(socket, "getaddrinfo", block)


@pytest.fixture
def original():
    return fixture()[1]


@pytest.fixture
def payload():
    return mock_draft(fixture()[0])


@pytest.fixture
def raw(payload):
    return json.dumps(payload)


@pytest.fixture
def wire(payload):
    """Encode the complete reference draft independently of the production decoder."""
    from copy import deepcopy

    data = deepcopy(payload)
    for gap in data["missing"]:
        del gap["value"]

    def flatten(expr, nodes):
        if expr["kind"] == "binary":
            node = dict(operator=expr["operator"], left=flatten(expr["left"], nodes),
                        right=flatten(expr["right"], nodes))
        else:
            node = dict(variable=expr["identifier"])
        name = f"n{len(nodes)}"
        nodes.append(dict(id=name, **node))
        return name

    for model in data["models"]:
        model["nodes"] = []
        flatten(model.pop("expression"), model["nodes"])
    return data
