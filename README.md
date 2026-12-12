# Student Feedback API – Serverless REST API with Canary Releases

**Course:** IT317E DevOps Engineering | **Use Case:** UC06 | **Region:** ap-southeast-2 (Sydney)

## Problem
A student feedback API needs frequent updates with low risk. Every new version should first
reach a small share of users, and roll back automatically if errors rise.

## What this project does
- REST API to create, list, read, update and delete student feedback
- Runs fully serverless on **API Gateway + AWS Lambda + DynamoDB**
- Everything is defined as code (**AWS SAM / CloudFormation**) – nothing was clicked together in the console
- Every release goes out as a **canary**: 10% of traffic for 5 minutes, then 100%
- A **CloudWatch alarm** on 5xx errors makes **CodeDeploy roll back automatically**, and **SNS** emails an alert
- **CI/CD:** GitHub Actions runs tests and a security scan on every pull request; a merge to `main`
  triggers **AWS CodePipeline** (package → manual approval → canary deploy)
- Two environments: **AWS** (cloud) and **local** (same code on a laptop, no AWS needed)

## Architecture
![Architecture diagram](architecture.png)

Editable source: `uc06-architecture.drawio` (open in app.diagrams.net).

## Design decisions

### Why serverless (no VPC / subnets)
API Gateway, Lambda and DynamoDB are fully managed regional services. AWS runs them across
multiple Availability Zones automatically, so the API stays available even if one AZ fails.
There are no servers, subnets or load balancers to manage, which keeps the design simple and
the cost near zero for a class project.

### High availability and scalability
| Decision | Why |
|---|---|
| Lambda instead of EC2 | Scales automatically with requests, runs in multiple AZs, no server to patch |
| DynamoDB on-demand (PAY_PER_REQUEST) | Scales with traffic, data replicated across 3 AZs, point-in-time recovery on |
| Canary deployment (10% for 5 min) | A bad release reaches only a small share of users |
| CloudWatch alarm + auto rollback | A bad release is rolled back without a human |

### Mapping to the AWS Well-Architected pillars
| Pillar | How this project follows it |
|---|---|
| Operational Excellence | Everything as code (SAM + CloudFormation), CI/CD pipeline, CloudWatch dashboard, structured logs |
| Security | Least-privilege IAM roles, admin token in Secrets Manager, HTTPS only, encryption at rest, Bandit scan, no access keys anywhere |
| Reliability | Multi-AZ managed services, canary releases, automatic rollback on errors, DynamoDB point-in-time recovery |
| Performance Efficiency | Serverless scales per request; DynamoDB gives single-digit millisecond reads |
| Cost Optimization | Pay only per request, no idle servers, tags on all resources, cleanup after the demo |
| Sustainability | No always-on servers, so no idle compute or wasted energy |

## AWS services used
| Service | Role in the project |
|---|---|
| API Gateway | Public HTTPS endpoint `/feedback` |
| Lambda | Runs `src/app.py`; versions + `live` alias for canary releases |
| DynamoDB | Stores feedback; encrypted, on-demand, point-in-time recovery |
| CloudFormation (SAM) | Builds the whole stack from `template.yaml` and `pipeline.yaml` |
| CodeDeploy | Canary traffic shifting (`Canary10Percent5Minutes`) and automatic rollback |
| CodePipeline | GitHub source → package → manual approval → deploy |
| CloudWatch | Logs, 2 alarms (API 5xx, Lambda errors), dashboard |
| SNS | Emails alarm notifications |
| Secrets Manager | Admin token required for DELETE |
| IAM | One least-privilege role per component |
| S3 | Pipeline artifacts and packaged Lambda code |
| X-Ray | Request tracing (`Tracing: Active`) |

## Repository structure
```
src/app.py                 Lambda function (all CRUD routes, validation, admin check)
tests/test_app.py          24 unit tests (moto fakes DynamoDB and Secrets Manager)
template.yaml              App stack: API, Lambda, DynamoDB, canary, alarms, SNS, secret, dashboard
pipeline.yaml              CD stack: GitHub connection, packager Lambda, CodePipeline, IAM roles
.github/workflows/ci.yml   CI: unit tests + Bandit scan on every push and pull request
local_server.py            Local environment: same Lambda code on http://localhost:3000
requirements-dev.txt       Test and scan tools
samconfig.toml             Saved settings for `sam deploy`
DEMO_SCRIPT.md             Step-by-step demo plan
```

## CI/CD flow
```
Feature work on dev ──► Pull request to main
                          │  GitHub Actions: 24 unit tests + Bandit scan (must be green)
                          ▼
                       Merge to main
                          │  CodePipeline
                          ├─ Source:   GitHub (main) via CodeStar connection
                          ├─ Package:  Lambda zips src/ to S3, writes packaged.yaml
                          ├─ Approval: manual review
                          └─ Deploy:   CloudFormation → CodeDeploy canary 10% / 5 min → 100%
                                       (5xx alarm during canary → automatic rollback)
```
**Branching:** `main` = production, `dev` = development. Changes reach `main` only through pull requests.

**Why GitHub Actions + a packager Lambda instead of CodeBuild:** on this new AWS account the
CodeBuild concurrent-build quota is 0 and GitHub OIDC sign-in is blocked. Tests therefore run in
GitHub Actions before merge, and packaging runs in a small Lambda function inside the pipeline.

## Environments
| Environment | Where | How to run |
|---|---|---|
| AWS (dev) | API Gateway + Lambda + DynamoDB in ap-southeast-2 | Deployed by CodePipeline (or `sam deploy`) |
| Local | Your laptop, `http://localhost:3000/feedback` | `python local_server.py` – same Lambda code, in-memory DynamoDB and Secrets Manager (moto) |

## Setup and run steps

### Prerequisites
Python 3.14, Git, AWS CLI v2 (2.32+), AWS SAM CLI (1.146+).

### Sign in (no access keys)
```
aws login --profile uc06        # opens the browser, gives short-lived credentials
setx AWS_PROFILE uc06           # then reopen the terminal
aws sts get-caller-identity
```

### Test locally
```
python -m pip install -r requirements-dev.txt
python -m pytest -v
python -m bandit -r src --severity-level high
sam validate --lint
```

### Deploy the app stack by hand (first time)
```
sam build
sam deploy --guided             # stack name: uc06-feedback-api, region: ap-southeast-2
```

### Create the pipeline
```
aws cloudformation deploy --template-file pipeline.yaml --stack-name uc06-feedback-pipeline --capabilities CAPABILITY_NAMED_IAM --parameter-overrides AlertEmail=<your-email>
```
Then approve the GitHub connection once: CodePipeline → Settings → Connections → `uc06-github-source` →
Update pending connection → choose the GitHub app → Connect. From now on, every merge to `main` releases.

### Run the local environment
```
python local_server.py
```

## Using the API
Base URL (AWS): output `ApiUrl` of the stack, e.g. `https://<id>.execute-api.ap-southeast-2.amazonaws.com/Prod/feedback`

| Method | Path | Body / header | Result |
|---|---|---|---|
| POST | `/feedback` | `{"student_name", "course", "rating" 1–5, "comment"}` | 201 + new item |
| GET | `/feedback` | – | 200 + `version`, `items`, `count` |
| GET | `/feedback/{id}` | – | 200 or 404 |
| PUT | `/feedback/{id}` | any of the 4 fields | 200 or 404 |
| DELETE | `/feedback/{id}` | header `X-Admin-Token` | 200, 403 without a valid token, 404 |

PowerShell examples:
```
$url = "<ApiUrl>"
Invoke-RestMethod -Method Post -Uri $url -ContentType "application/json" -Body '{"student_name":"Palak","course":"IT317E","rating":5,"comment":"Great class"}'
Invoke-RestMethod -Uri $url
```

## Security
- **No access keys anywhere:** `aws login` gives short-lived credentials; the pipeline uses service roles
- **Least privilege:** the Lambda can only read/write its own table and read its own secret; each pipeline stage has its own role
- **Secrets Manager:** DELETE needs an admin token that AWS generated; it never appears in code or Git
- **Encryption:** DynamoDB and S3 encrypted at rest; API Gateway serves HTTPS only; artifact bucket denies non-TLS access
- **Bandit** (SAST) runs on every pull request and fails on HIGH severity issues
- **Input validation** on every request; internal errors return a generic 500, details go only to CloudWatch Logs

## Monitoring and reliability
- **Dashboard** `uc06-feedback-api-dashboard`: requests, 4xx/5xx, latency (avg, p99), Lambda invocations/errors/throttles, alarm status
- **Alarms:** API 5xx ≥ 1 per minute; Lambda errors ≥ 1 per minute → SNS email; both are attached to the canary deployment
- **Logs:** `sam logs -n FeedbackFunction --stack-name uc06-feedback-api -s "15min ago"`

### Canary and rollback – what was tested
| Release | What happened |
|---|---|
| v2 | Canary 10% for 5 min, no errors → promoted to 100% |
| v3 (code bug) | No traffic reached it during the canary, so it was promoted and broke the API. Found the `KeyError` in CloudWatch Logs and fixed it. Lesson: a canary only catches bugs when there is traffic |
| v4 | Released through CodePipeline (dashboard + Secrets Manager) → 100% |
| v5 (config bug) | Unit tests passed, but 10% of live traffic got 500s → alarm → SNS email → CodeDeploy rolled back → pipeline stopped. Reverted on `main` with `git revert` |

## Cost estimate (AWS Free plan, monthly, light class usage)
| Item | Approx. cost |
|---|---|
| Lambda, API Gateway, DynamoDB (a few thousand requests) | well under $0.10 |
| Secrets Manager (1 secret) | about $0.40 |
| CloudWatch (2 alarms; first 3 dashboards free) | about $0.20 |
| CodePipeline V2 (charged per action minute, small free allowance) | a few cents |
| S3 (artifacts, a few MB) | under $0.01 |
| **Total** | **under $1 per month** – covered by Free-plan credits, no bill on the Free plan |

All resources carry `Project`, `Owner` and `Environment` tags. Verify the estimate in the
[AWS Pricing Calculator](https://calculator.aws/).

## Cleanup (after the demo)
```
sam delete --stack-name uc06-feedback-api
```
Empty both pipeline buckets in the S3 console (the **Empty** button also removes old versions), then:
```
aws cloudformation delete-stack --stack-name uc06-feedback-pipeline
```
Finally empty and delete the `aws-sam-cli-managed-default` stack's bucket and stack, created by `sam deploy`.
