import json
import os
import sys

import boto3
import pytest
from moto import mock_aws

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import app  # noqa: E402

TABLE = "test-feedback"
VALID = {"student_name": "Palak", "course": "IT317E", "rating": 5, "comment": "Great class"}


@pytest.fixture(autouse=True)
def dynamodb_table(monkeypatch):
    monkeypatch.setenv("TABLE_NAME", TABLE)
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-south-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    with mock_aws():
        boto3.resource("dynamodb").create_table(
            TableName=TABLE,
            KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        app._table = None
        yield
        app._table = None


def call(method, body=None, feedback_id=None):
    event = {
        "httpMethod": method,
        "path": "/feedback",
        "pathParameters": {"id": feedback_id} if feedback_id else None,
        "body": json.dumps(body) if isinstance(body, dict) else body,
    }
    result = app.lambda_handler(event, None)
    return result["statusCode"], json.loads(result["body"])


def test_create_then_get():
    status, created = call("POST", VALID)
    assert status == 201
    assert created["rating"] == 5
    status, fetched = call("GET", feedback_id=created["id"])
    assert status == 200
    assert fetched["comment"] == "Great class"
    assert fetched["rating"] == 5  # stays a number, not "5"


def test_list_returns_created_items():
    call("POST", VALID)
    call("POST", {**VALID, "student_name": "Riya"})
    status, body = call("GET")
    assert status == 200
    assert body["count"] == 2


def test_update_changes_only_given_fields():
    _, created = call("POST", VALID)
    status, updated = call("PUT", {"rating": 3}, created["id"])
    assert status == 200
    assert updated["rating"] == 3
    assert updated["course"] == "IT317E"
    assert "updated_at" in updated


def test_delete_then_get_is_404():
    _, created = call("POST", VALID)
    assert call("DELETE", feedback_id=created["id"])[0] == 200
    assert call("GET", feedback_id=created["id"])[0] == 404


@pytest.mark.parametrize("method,body", [("GET", None), ("PUT", {"rating": 4}), ("DELETE", None)])
def test_missing_id_is_404(method, body):
    assert call(method, body, "does-not-exist")[0] == 404


@pytest.mark.parametrize(
    "body",
    [
        None,
        "not json",
        {"student_name": "Palak"},
        {**VALID, "rating": 9},
        {**VALID, "rating": "5"},
        {**VALID, "rating": True},
        {**VALID, "student_name": "   "},
        {**VALID, "comment": "x" * 501},
        {**VALID, "hacker": "field"},
    ],
)
def test_create_rejects_bad_input(body):
    assert call("POST", body)[0] == 400


def test_update_with_empty_body_is_400():
    _, created = call("POST", VALID)
    assert call("PUT", {}, created["id"])[0] == 400


def test_unknown_route_is_405():
    assert call("PATCH")[0] == 405


def test_unexpected_error_returns_500_without_details(monkeypatch):
    def broken():
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(app, "get_table", broken)
    status, body = call("GET")
    assert status == 500
    assert "secret" not in json.dumps(body)
