---
title: AWS
description: The permissions, region and credentials that envfuse uses.
---

# AWS

## Permissions

You only need the ones for the sources you use:

| | SSM | Secrets Manager |
|---|---|---|
| Running a command | `ssm:GetParameters`, and `ssm:GetParametersByPath` for [paths](../01-basics/02-configuration.md#every-parameter-under-a-path) | `secretsmanager:GetSecretValue` |
| `envfuse set` | `ssm:DescribeParameters`, `ssm:PutParameter` | `secretsmanager:DescribeSecret`, `secretsmanager:PutSecretValue`, and `secretsmanager:CreateSecret` for new secrets. To set one key, `secretsmanager:GetSecretValue` too |

AWS checks `ssm:GetParametersByPath` against the path itself, not the parameters under it. For `ssm:///app/dev/*`, allow it on `arn:aws:ssm:<region>:<account>:parameter/app/dev`. Allowing only `parameter/app/dev/*` isn't enough, and denying a single parameter under the path doesn't hide it.

If you use your own KMS key, you also need `kms:Decrypt` to read. To set, you need `kms:Encrypt` for SSM (`kms:GenerateDataKey` in the advanced tier), or `kms:GenerateDataKey` and `kms:Decrypt` for Secrets Manager.

## Region

envfuse uses the first of `AWS_REGION`, the source's region in [`defaults`](../01-basics/02-configuration.md#defaults), `AWS_DEFAULT_REGION` and your profile's region.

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

> [!NOTE]
> Roles that need MFA ask for a code on every run.
