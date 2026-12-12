"""Student Feedback API - one Lambda function that handles all CRUD routes.

Routes (via API Gateway):
    POST   /feedback        -> create feedback
    GET    /feedback        -> list all feedback
    GET    /feedback/{id}   -> get one feedback
    PUT    /feedback/{id}   -> update one feedback
    DELETE /feedback/{id}   -> delete one feedback (needs the X-Admin-Token header)
"""

import hmac
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

logger = logging.getLogger()
logger.setLevel(logging.INFO)

APP_VERSION = "v5"
MIN_RATING = 1
MAX_RATING = 5
MAX_COMMENT_LENGTH = 500

# Timeouts and retries so a slow DynamoDB call never hangs the function.
_boto_config = Config(connect_timeout=2, read_timeout=5, retries={"max_attempts": 3})
_table = None
_secrets_client = None
_admin_token = None


def get_table():
    """Create the DynamoDB table client once and reuse it across invocations."""
    global _table
    if _table is None:
        table_name = os.environ["TABLE_NAME"]
        _table = boto3.resource("dynamodb", config=_boto_config).Table(table_name)
    return _table


def get_admin_token():
    """Read the admin token from Secrets Manager once; it is never stored in code."""
    global _secrets_client, _admin_token
    if _admin_token is None:
        if _secrets_client is None:
            _secrets_client = boto3.client("secretsmanager", config=_boto_config)
        secret = _secrets_client.get_secret_value(SecretId=os.environ["ADMIN_SECRET_ARN"])
        _admin_token = secret["SecretString"]
    return _admin_token


def is_admin(event):
    """True only if the request carries the correct X-Admin-Token header."""
    headers = {key.lower(): value for key, value in (event.get("headers") or {}).items()}
    supplied = headers.get("x-admin-token") or ""
    # compare_digest takes the same time for any wrong token, so it cannot be guessed by timing
    return bool(supplied) and hmac.compare_digest(supplied, get_admin_token())


def to_json_value(value):
    """DynamoDB returns numbers as Decimal; turn them back into int/float for JSON."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return str(value)


def response(status_code, body):
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json", "X-App-Version": APP_VERSION},
        "body": json.dumps(body, default=to_json_value),
    }


def parse_body(event):
    """Return the JSON body as a dict, or None if it is missing or not valid JSON."""
    raw = event.get("body")
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def validate_feedback(data, partial=False):
    """Return a list of error messages. partial=True is used for updates."""
    errors = []
    required = ["student_name", "course", "rating", "comment"]
    if not partial:
        errors += [f"'{field}' is required" for field in required if field not in data]

    if "student_name" in data and not str(data["student_name"]).strip():
        errors.append("'student_name' cannot be empty")
    if "course" in data and not str(data["course"]).strip():
        errors.append("'course' cannot be empty")
    if "rating" in data:
        rating = data["rating"]
        if isinstance(rating, bool) or not isinstance(rating, int) or not MIN_RATING <= rating <= MAX_RATING:
            errors.append(f"'rating' must be a whole number from {MIN_RATING} to {MAX_RATING}")
    if "comment" in data and len(str(data["comment"])) > MAX_COMMENT_LENGTH:
        errors.append(f"'comment' must be at most {MAX_COMMENT_LENGTH} characters")

    allowed = set(required)
    unknown = set(data) - allowed
    if unknown:
        errors.append(f"unknown fields: {', '.join(sorted(unknown))}")
    if partial and not data:
        errors.append("send at least one field to update")
    return errors


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def create_feedback(event):
    data = parse_body(event)
    if data is None:
        return response(400, {"error": "request body must be a JSON object"})
    errors = validate_feedback(data)
    if errors:
        return response(400, {"errors": errors})

    item = {
        "id": str(uuid.uuid4()),
        "student_name": str(data["student_name"]).strip(),
        "course": str(data["course"]).strip(),
        "rating": data["rating"],
        "comment": str(data["comment"]),
        "created_at": now_iso(),
    }
    get_table().put_item(Item=item)
    logger.info("Created feedback %s", item["id"])
    return response(201, item)


def list_feedback(_event):
    # Scan is fine for a small class project; a large table would need pagination.
    result = get_table().scan(Limit=100)
    return response(200, {
        "version": APP_VERSION,
        "items": result.get("Items", []),
        "count": result.get("Count", 0),
    })


def get_feedback(feedback_id):
    item = get_table().get_item(Key={"id": feedback_id}).get("Item")
    if item is None:
        return response(404, {"error": f"feedback '{feedback_id}' not found"})
    return response(200, item)


def update_feedback(feedback_id, event):
    data = parse_body(event)
    if data is None:
        return response(400, {"error": "request body must be a JSON object"})
    errors = validate_feedback(data, partial=True)
    if errors:
        return response(400, {"errors": errors})

    data["updated_at"] = now_iso()
    names = {f"#{key}": key for key in data}
    names["#pk"] = "id"
    values = {f":{key}": value for key, value in data.items()}
    update_expression = "SET " + ", ".join(f"#{key} = :{key}" for key in data)
    try:
        result = get_table().update_item(
            Key={"id": feedback_id},
            UpdateExpression=update_expression,
            ExpressionAttributeNames=names,
            ExpressionAttributeValues=values,
            ConditionExpression="attribute_exists(#pk)",
            ReturnValues="ALL_NEW",
        )
    except ClientError as err:
        if err.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return response(404, {"error": f"feedback '{feedback_id}' not found"})
        raise
    logger.info("Updated feedback %s", feedback_id)
    return response(200, result["Attributes"])


def delete_feedback(feedback_id):
    try:
        get_table().delete_item(
            Key={"id": feedback_id},
            ConditionExpression="attribute_exists(#pk)",
            ExpressionAttributeNames={"#pk": "id"},
        )
    except ClientError as err:
        if err.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return response(404, {"error": f"feedback '{feedback_id}' not found"})
        raise
    logger.info("Deleted feedback %s", feedback_id)
    return response(200, {"deleted": feedback_id})


def route(event):
    method = event.get("httpMethod")
    feedback_id = (event.get("pathParameters") or {}).get("id")

    if feedback_id is None:
        if method == "POST":
            return create_feedback(event)
        if method == "GET":
            return list_feedback(event)
    else:
        if method == "GET":
            return get_feedback(feedback_id)
        if method == "PUT":
            return update_feedback(feedback_id, event)
        if method == "DELETE":
            if not is_admin(event):
                return response(403, {"error": "a valid X-Admin-Token header is required to delete"})
            return delete_feedback(feedback_id)
    return response(405, {"error": f"method {method} not allowed here"})


def lambda_handler(event, _context):
    try:
        return route(event)
    except Exception:
        # Log the full error for CloudWatch, but never leak details to the caller.
        logger.exception("Unhandled error for %s %s", event.get("httpMethod"), event.get("path"))
        return response(500, {"error": "internal server error"})
