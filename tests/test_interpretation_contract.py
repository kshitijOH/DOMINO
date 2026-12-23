"""Synthetic responses only, including cases that the old flat schema allowed."""
import json

import pytest

from domino.generation.errors import DiscoveryError
from domino.generation.interpretation import interpret, schema
from domino.generation.provider import MockProvider

BASE = dict(name="Output", detail="Synthetic", evidence="ai_hypothesis")
NUMERIC = dict(BASE, kind="input", value=0, unit="units")
TARGET = dict(BASE, kind="requirement", unit="units", value=40, operator=">=")
UNKNOWN = dict(BASE, kind="missing", unit="units")
RELATION = dict(BASE, kind="relationship")


def parse(text, *items, questions=None):
    data = dict(suggestions=items, questions=[] if questions is None else questions)
    mock = MockProvider(json.dumps(data))
    try:
        return interpret(json.dumps(dict(decision=text)), mock)
    finally:
        assert mock.calls == [False]


def test_flat_wire_shape():
    contract = schema()
    item = contract["properties"]["suggestions"]["items"]
    assert not any(k in json.dumps(contract) for k in ("$ref", "anyOf", "oneOf", "allOf"))
    assert set(item["required"]) == {"kind", "name", "detail", "evidence"}
    assert set(item["properties"]) == set(NUMERIC) | set(TARGET) | {"role"}
    assert set(item["properties"]["kind"]["enum"]) == {
        row["kind"] for row in (NUMERIC, TARGET, UNKNOWN, RELATION)}
    assert not item["additionalProperties"]


@pytest.mark.parametrize("details", [None, [], {"error": None}, {"error": {"details": "private"}}])
def test_unstructured_http_error(details):
    from domino.generation.gemini_client import _http_detail
    assert _http_detail(400, details) == "provider_http status=400"


def test_sdk_http_error_is_allowlisted():
    import httpx2
    from unittest.mock import patch
    from pydantic import SecretStr
    from domino.config import Settings
    from domino.generation.errors import DiscoveryError
    from domino.generation.interpretation import Interpreter

    path = "generation_config.response_json_schema.properties.suggestions.items"
    error = dict(code=400, message="private", status="INVALID_ARGUMENT", details=[
        dict(reason="private", fieldViolations=[dict(field=path, description="private"),
             dict(field=path+".private"), dict(field="private")])])

    def respond(request):
        return httpx2.Response(400, request=request, json={"error": error})

    with patch.object(httpx2.Client, "_send_single_request", side_effect=respond) as send:
        client = Interpreter(Settings(api_key=SecretStr("test-placeholder"), model="offline"))
        with pytest.raises(DiscoveryError) as caught:
            interpret(json.dumps(dict(decision="Output 0")), client)
        assert send.call_count == 1
        assert f"status=400 category=INVALID_ARGUMENT field={path}" in str(caught.value)
        assert "private" not in str(caught.value)


@pytest.mark.parametrize("bad,field,reason", [
    (NUMERIC, "value","missing_value_for_input"),
    (NUMERIC, "unit","missing_unit_for_input"),
    (TARGET, "operator","missing_operator_for_requirement"),
    (TARGET, "value","missing_value_for_requirement"),
    (TARGET, "unit","missing_unit_for_requirement"),
    (UNKNOWN, "unit","missing_unit_for_missing"),
])
@pytest.mark.parametrize("omit",[False,True])
def test_conditional_fields(bad,field,reason,omit):
    item = bad | {field:None}
    if omit:
        del item[field]
    with pytest.raises(DiscoveryError) as exc:
        parse("Output 0", RELATION, item)
    assert f"$.suggestions[1].{field}: {reason}" in exc.value.detail


@pytest.mark.parametrize("item,why",[
    (NUMERIC|dict(kind="assumption"),"kind: invalid_suggestion_type"),
    (NUMERIC|dict(role="invented"),"role: invalid_role"),
    (NUMERIC|dict(evidence="user_provided"),"evidence: invalid_evidence"),
    (NUMERIC|dict(unit="INR//units"),"unit: unsupported_unit"),
    (NUMERIC|dict(operator="=="),"operator: unexpected_operator_for_input"),
    (TARGET|dict(role="controlled"),"role: unexpected_role_for_requirement"),
    (TARGET|dict(operator="="),"operator: invalid_operator"),
    (UNKNOWN|dict(value=0),"value: unexpected_value_for_missing"),
    (UNKNOWN|dict(operator="=="),"operator: unexpected_operator_for_missing"),
    (RELATION|dict(unit="ratio"),"unit: unexpected_unit_for_relationship"),
    (RELATION|dict(role="fixed"),"role: unexpected_role_for_relationship"),
    (RELATION|dict(operator="<"),"operator: unexpected_operator_for_relationship"),
    (RELATION|dict(value=0),"value: unexpected_value_for_relationship"),
])
def test_contradictions(item,why):
    with pytest.raises(DiscoveryError) as exc:
        parse("Output 0",item|dict(detail="PRIVATE_SENTINEL"))
    assert "$.suggestions[0]."+why in exc.value.detail
    assert "PRIVATE_SENTINEL" not in str(exc.value)


@pytest.mark.parametrize("text,name,value,unit",[
    ("Discount 15%","Discount",.15,"ratio"),
    ("Discount 0.15","Discount",.15,"ratio"),
    ("Fee INR 800","Fee",800,"INR"),
    ("Fee 800","Fee",800,"INR"),
    ("Fee INR 400,000","Fee",400000,"INR"),
    ("Fee INR 400000","Fee",400000,"INR"),
    ("Fee INR 82.25 per customer","Fee",82.25,"INR/customers"),
    ("Fee INR 82 per unit","Fee",82,"INR/units"),
    ("Correction INR -12.50","Correction",-12.5,"INR"),
    ("Output 0","Output",0,"units"),
])
def test_numeric_mentions(text,name,value,unit):
    item=NUMERIC|dict(name=name,value=value,unit=unit)
    assert parse(text,item).suggestions[0].value==value


@pytest.mark.parametrize("text,item,reason",[
    ("Output 50, scrap 7", NUMERIC|dict(value=7),"number_not_linked_to_metric"),
    ("Output is at least 40. Budget at least 30.", TARGET|dict(value=30),"number_not_linked_to_metric"),
    ("Output at most 40",TARGET,"comparison_not_supported_by_brief"),
    ("Output 40",TARGET,"comparison_not_supported_by_brief"),
    ("Output at least 41",TARGET,"number_not_in_brief"),
    ("Output 15%",NUMERIC|dict(value=15),"number_not_in_brief"),
    ("Output INR 0",NUMERIC,"unit_conflicts_with_brief"),
    ("Output INR 0 per customer",NUMERIC|dict(unit="INR"),"unit_conflicts_with_brief"),
    ("Output INR 0 per customer",NUMERIC|dict(unit="INR/orders"),"unit_conflicts_with_brief"),
    ("Output 4.5",NUMERIC|dict(value=5),"number_not_in_brief"),
    ("Output -5",NUMERIC|dict(value=5),"number_not_in_brief"),
    ("Output 1e3",NUMERIC|dict(value=3),"number_not_in_brief"),
    ("Labour cost 60, freight cost 40",NUMERIC|dict(name="Labour cost",value=40),"number_not_linked_to_metric"),
])
def test_mismatched_evidence(text,item,reason):
    with pytest.raises(DiscoveryError) as exc:
        parse(text,item)
    assert reason in exc.value.detail


@pytest.mark.parametrize("subject,measure,unit",[
    ("Factory", "Rejects","units"), ("Hotel","Bookings","rooms"),
    ("Solar plant","Production","kWh"), ("Restaurant","Customers","customers")])
def test_mixed_domains(subject,measure,unit):
    text=f"{subject}. {measure} 0. Output at least 40."
    inputs=[NUMERIC|dict(name=measure,unit=unit),TARGET,UNKNOWN|dict(name="Losses"),RELATION]
    result=parse(text,*inputs,questions=["How might conditions change?"])
    nullable=[dict.fromkeys(("value","role","unit","operator")) | item for item in inputs]
    assert result==parse(text,*nullable,questions=list(result.questions))
    assert result.suggestions[2].value is None
    assert result.suggestions[3].unit is None


@pytest.mark.parametrize("questions",[[None],[{"question":"PRIVATE_SENTINEL"}],[""],["Q"]*9])
def test_questions(questions):
    with pytest.raises(DiscoveryError) as exc:
        parse("Output 0",NUMERIC,questions=questions)
    assert "$.questions" in exc.value.detail and "PRIVATE_SENTINEL" not in str(exc.value)


def test_offline_sdk_serialization():
    import httpx2
    from unittest.mock import patch
    from pydantic import SecretStr
    from domino.config import Settings
    from domino.generation.interpretation import Interpreter

    def respond(request):
        body = json.loads(request.content)
        assert body["generationConfig"]["responseJsonSchema"] == schema()
        assert body["systemInstruction"]["parts"][0]["text"] == Interpreter.instruction
        part = dict(text=json.dumps(dict(suggestions=[NUMERIC], questions=[])))
        return httpx2.Response(200, request=request, json={"candidates":[{"content":{"parts":[part]}}]})

    with patch.object(httpx2.Client, "_send_single_request", side_effect=respond) as send:
        client = Interpreter(Settings(api_key=SecretStr("test-placeholder"),model="offline"))
        result=interpret(json.dumps(dict(decision="Output 0")),client)
        assert send.call_count == 1 and result.suggestions[0].value==0
