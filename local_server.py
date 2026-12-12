"""Run the Student Feedback API on your laptop - the second (local) environment.

It uses the very same Lambda handler as AWS (src/app.py). DynamoDB and Secrets Manager
are replaced by in-memory fakes from the moto library, so nothing touches AWS, nothing
costs money and no internet is needed. Data disappears when the server stops.

Run:    python local_server.py
Use:    http://localhost:3000/feedback
Stop:   Ctrl+C
"""

import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse

import boto3
from moto import mock_aws

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))
import app  # noqa: E402  (same code that runs in AWS Lambda)

HOST = "127.0.0.1"
PORT = 3000
LOCAL_TABLE = "local-feedback"
LOCAL_ADMIN_TOKEN = "local-admin-token"  # only for this fake local setup, never used in AWS


def create_fake_aws_resources():
    """Create an in-memory DynamoDB table and secret, and point the app at them."""
    os.environ.update({
        "AWS_DEFAULT_REGION": "ap-southeast-2",
        "AWS_ACCESS_KEY_ID": "local-fake",
        "AWS_SECRET_ACCESS_KEY": "local-fake",
    })
    boto3.resource("dynamodb").create_table(
        TableName=LOCAL_TABLE,
        KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )
    secret = boto3.client("secretsmanager").create_secret(
        Name="local-admin-token", SecretString=LOCAL_ADMIN_TOKEN
    )
    os.environ["TABLE_NAME"] = LOCAL_TABLE
    os.environ["ADMIN_SECRET_ARN"] = secret["ARN"]


def to_lambda_event(method, path, headers, body):
    """Turn a local HTTP request into the same event API Gateway sends to Lambda."""
    parts = path.rstrip("/").split("/")  # "/feedback/abc" -> ["", "feedback", "abc"]
    feedback_id = parts[2] if len(parts) == 3 else None
    return {
        "httpMethod": method,
        "path": path,
        "headers": dict(headers),
        "pathParameters": {"id": feedback_id} if feedback_id else None,
        "body": body,
    }


class LocalApiHandler(BaseHTTPRequestHandler):
    def handle_request(self):
        path = urlparse(self.path).path
        if path != "/feedback" and not path.startswith("/feedback/"):
            self.send_error(404, "Only /feedback is served here")
            return
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode("utf-8") if length else None

        result = app.lambda_handler(to_lambda_event(self.command, path, self.headers, body), None)

        payload = result["body"].encode("utf-8")
        self.send_response(result["statusCode"])
        for name, value in result["headers"].items():
            self.send_header(name, value)
        self.send_header("X-Environment", "local")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = do_POST = do_PUT = do_DELETE = handle_request


def main():
    with mock_aws():
        create_fake_aws_resources()
        server = HTTPServer((HOST, PORT), LocalApiHandler)
        print("=" * 60)
        print(" Student Feedback API - LOCAL environment (no AWS used)")
        print(f" URL:          http://localhost:{PORT}/feedback")
        print(f" App version:  {app.APP_VERSION}")
        print(f" Admin token:  {LOCAL_ADMIN_TOKEN}   (local only)")
        print(" Stop with Ctrl+C")
        print("=" * 60)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nLocal server stopped.")
        finally:
            server.server_close()


if __name__ == "__main__":
    main()
