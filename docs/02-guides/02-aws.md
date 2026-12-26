---
title: AWS
section: Guides
description: The permissions, region and credentials that envfuse uses.
---

# AWS

## Permissions

envfuse needs permission for `ssm:GetParameters`, plus `kms:Decrypt` if your parameters use your own KMS key. `envfuse set` needs `ssm:DescribeParameters` and `ssm:PutParameter`, plus `kms:Encrypt` for your own KMS key (`kms:GenerateDataKey` in the advanced tier).

## Region

envfuse uses the first of `AWS_REGION`, `defaults.ssm.region`, `AWS_DEFAULT_REGION` and your profile's region.

## Credentials

envfuse looks in the same places as the AWS CLI, in the same order:

1. Environment variables
2. A role in your profile (`role_arn`)
3. Web identity, such as GitHub Actions OIDC
4. SSO (`aws sso login`)
5. The shared credentials file
6. `aws login`
7. `credential_process`
8. The config file
9. The legacy `AWS_CREDENTIAL_FILE` and Boto2 config
10. Container credentials (ECS, EKS Pod Identity)
11. The EC2 instance role

SSO and `aws login` sessions are refreshed when they can be, and the new tokens are saved in `~/.aws` for your other AWS tools.

## Not supported

HTTP proxies, custom CA bundles, IPv6-only endpoints and servers without TLS 1.3 aren't supported.

Roles that need MFA ask for a code on every run.
