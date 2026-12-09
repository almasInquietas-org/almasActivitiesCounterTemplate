---
name: aws-lambda
description: >-
  Instructions and ARN references for setting up and working with the AWS Lambda
  functions ClubCounterAPI-PRE and ClubCounterAPI-PROD in eu-north-1.
---

Fetch https://docs.aws.amazon.com/lambda/latest/dg/samples/aws-lambda-agent-setup.md

# Working on: arn:aws:lambda:eu-north-1:137972146837:function:ClubCounterAPI-PRE
# Working on: arn:aws:lambda:eu-north-1:137972146837:function:ClubCounterAPI-PROD

## DynamoDB IAM Permissions (`eu-north-1`)
Both `ClubCounterAPI-PRE` and `ClubCounterAPI-PROD` execution roles require:
- Base tables (`ATHLETES_<ENV>`, `ACTIVITIES_<ENV>`): `dynamodb:GetItem`, `dynamodb:PutItem`, `dynamodb:UpdateItem`, `dynamodb:Query`, `dynamodb:Scan`
- Activities GSI (`club_date_index`): `dynamodb:Query` on:
  - `arn:aws:dynamodb:eu-north-1:137972146837:table/ACTIVITIES_PRE/index/club_date_index`
  - `arn:aws:dynamodb:eu-north-1:137972146837:table/ACTIVITIES_PROD/index/club_date_index`

## Lambda Handler & Packaging Cutover
- **Handler:** `api.backend_source.process_activities`
- **Package structure:** Zip the `api/` directory intact from the repo root so Python resolves `api.*` package imports natively without `sys.modules` shims:
  ```bash
  zip -r function.zip api -x "*.env*" -x "*__pycache__*" -x "*.pyc"
  ```
- **Cutover & IAM (`ClubCounterAPI-PRE` / `ClubCounterAPI-PROD`):** `.github/workflows/_deploy-lambda.yaml` runs `aws lambda update-function-configuration --handler api.backend_source.process_activities` before `update-function-code --publish`, so the CI/CD deploy role requires `lambda:UpdateFunctionConfiguration` (or perform the handler update once manually via AWS CLI/Console for both functions).
