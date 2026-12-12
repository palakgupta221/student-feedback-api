# Student Feedback API – Serverless REST API with Canary Releases

Course: IT317E DevOps Engineering | Use Case: UC06

## Problem
A student feedback API needs frequent updates with low risk. Every new version
should first go to a small percentage of users, and roll back automatically if errors rise.

## Architecture
![Architecture diagram](architecture.png)

## Solution (planned)
- REST API (create, read, update, delete feedback) using API Gateway + AWS Lambda + DynamoDB
- Infrastructure as Code with AWS SAM / CloudFormation
- CodeDeploy canary release: 10% traffic for 5 minutes, then 100%
- Automatic rollback using a CloudWatch alarm
- CI/CD with CodePipeline + CodeBuild, triggered by GitHub commits
- Monitoring with CloudWatch dashboard + SNS email alerts

## Status
In progress
