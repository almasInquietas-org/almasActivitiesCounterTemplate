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
