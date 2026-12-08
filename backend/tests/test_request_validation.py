"""Request-body validation at the API boundary (rule 17).

Regression guard for the class of bug where a valid-JSON non-object body
(`[1]`, `"x"`, `0`) reached `dict.get()` and surfaced as a 500 — on the public
report endpoint that also emailed an admin alert.
"""

from __future__ import annotations

import pytest


@pytest.fixture()
def auth_headers():
    return {"X-Test-User-Id": "request-validation-user"}


@pytest.mark.parametrize("body", [[1, 2], "just a string", 0, True])
def test_non_object_body_is_a_400_not_a_500(client, auth_headers, body):
    response = client.post("/api/todos", json=body, headers=auth_headers)

    assert response.status_code == 400
    assert response.is_json
    assert "JSON object" in response.get_json()["error"]


def test_public_report_rejects_non_object_body(client):
    """This endpoint is unauthenticated: a 500 here pages an admin."""
    response = client.post("/api/report-problem", json=[1, 2, 3])

    assert response.status_code == 400
    assert response.is_json
    assert "JSON object" in response.get_json()["error"]


def test_missing_required_body_is_a_400(client, auth_headers):
    response = client.post("/api/todos", headers=auth_headers)

    assert response.status_code == 400
    assert response.is_json


def test_optional_body_endpoint_accepts_no_body(client, auth_headers):
    """`required=False` keeps the old `or {}` behaviour for optional bodies."""
    response = client.put("/api/settings", headers=auth_headers)

    assert response.status_code == 200


def test_schema_validation_reports_the_offending_field():
    from flask import Flask
    from pydantic import BaseModel

    from app.errors import RequestValidationError
    from app.routes._helpers import parse_json

    class Demo(BaseModel):
        label: str

    app = Flask(__name__)
    with (
        app.test_request_context("/", method="POST", json={"label": 5}),
        pytest.raises(RequestValidationError) as caught,
    ):
        parse_json(Demo)

    assert "label" in caught.value.message


def test_schema_validation_accepts_a_valid_body():
    from flask import Flask
    from pydantic import BaseModel

    from app.routes._helpers import parse_json

    class Demo(BaseModel):
        label: str

    app = Flask(__name__)
    with app.test_request_context("/", method="POST", json={"label": "laptop"}):
        assert parse_json(Demo).label == "laptop"
