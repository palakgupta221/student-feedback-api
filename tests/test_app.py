import json
import os
import sys

import boto3
import pytest
from moto import mock_aws

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import app  # noqa: E402

TABLE = "test-feedback"
ADMIN_TOKEN = "test-admin-token"
VALID = {"student_name": "Palak", "course": "IT317E", "rating": 5, "comment": "Great class"}


@pytest.fixture(autouse=True)
def aws_mocks(monkeypatch):
    monkeypatch.setenv("TABLE_NAME", TABLE)
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-southeast-2")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    with mock_aws():
        boto3.resource("dynamodb").create_table(
            TableName=TABLE,
            KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        secret = boto3.client("secretsmanager").create_secret(Name="admin-token", SecretString=ADMIN_TOKEN)
        monkeypatch.setenv("ADMIN_SECRET_ARN", secret["ARN"])
        app._table = app._secrets_client = app._admin_token = None
        yield
        app._table = app._secrets_client = app._admin_token = None


def call(method, body=None, feedback_id=None, headers=None):
    event = {
        "httpMethod": method,
        "path": "/feedback",
        "headers": headers,
        "pathParameters": {"id": feedback_id} if feedback_id else None,
        "body": json.dumps(body) if isinstance(body, dict) else body,
    }
    result = app.lambda_handler(event, None)
    return result["statusCode"], json.loads(result["body"])


def admin_delete(feedback_id):
    return call("DELETE", feedback_id=feedback_id, headers={"X-Admin-Token": ADMIN_TOKEN})


def test_create_then_get():
    status, created = call("POST", VALID)
    assert status == 201
    assert created["rating"] == 5
    status, fetched = call("GET", feedback_id=created["id"])
    assert status == 200
    assert fetched["comment"] == "Great class"
    assert fetched["rating"] == 5  # stays a number, not "5"


def test_list_returns_created_items_and_version():
    call("POST", VALID)
    call("POST", {**VALID, "student_name": "Riya"})
    status, body = call("GET")
    assert status == 200
    assert body["count"] == 2
    assert body["version"] == app.APP_VERSION


def test_update_changes_only_given_fields():
    _, created = call("POST", VALID)
    status, updated = call("PUT", {"rating": 3}, created["id"])
    assert status == 200
    assert updated["rating"] == 3
    assert updated["course"] == "IT317E"
    assert "updated_at" in updated


def test_admin_delete_then_get_is_404():
    _, created = call("POST", VALID)
    assert admin_delete(created["id"])[0] == 200
    assert call("GET", feedback_id=created["id"])[0] == 404


@pytest.mark.parametrize("headers", [None, {}, {"X-Admin-Token": "wrong"}, {"X-Admin-Token": ""}])
def test_delete_without_valid_token_is_403(headers):
    _, created = call("POST", VALID)
    assert call("DELETE", feedback_id=created["id"], headers=headers)[0] == 403
    assert call("GET", feedback_id=created["id"])[0] == 200  # still there


def test_token_header_name_is_case_insensitive():
    _, created = call("POST", VALID)
    assert call("DELETE", feedback_id=created["id"], headers={"x-admin-token": ADMIN_TOKEN})[0] == 200


@pytest.mark.parametrize("method,body", [("GET", None), ("PUT", {"rating": 4})])
def test_missing_id_is_404(method, body):
    assert call(method, body, "does-not-exist")[0] == 404


def test_admin_delete_of_missing_id_is_404():
    assert admin_delete("does-not-exist")[0] == 404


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
