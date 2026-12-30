---
title: Setting Values
description: Store a secret with envfuse set.
---

# Setting Values

`envfuse set` stores a value in the parameter or secret that a variable's `from` points to:

```console
$ envfuse --var env=dev set DATABASE_URL
Value for DATABASE_URL:
Set DATABASE_URL?
  ssm:///app/dev/DATABASE_URL
  us-east-1, replaces version 3
[y/N] y
Set DATABASE_URL (version 4)
```

If you leave the value out, envfuse reads it from stdin when something is piped in, and otherwise asks for it without showing it. For a value with several lines, use stdin: `envfuse set TLS_KEY < key.pem`. One line break at the end is dropped.

> [!WARNING]
> Avoid `set NAME value`, which leaves the secret in your shell history.

In SSM, a new parameter is created as a `SecureString`. An existing one keeps its type, KMS key and tier.

In Secrets Manager, an existing secret gets a new version and keeps its KMS key. If `from` names a key, such as `secretsmanager://app/db#password`, only that key changes.

> [!CAUTION]
> Don't set two keys of the same secret at the same time, or one change can be lost.

To use `set` where there's no terminal, add `--yes`.

You can't set a variable that isn't in `env`, even if it comes from a path in `envFrom`, or one that has no `from`, is pinned to a version or label, or uses an ARN.

It also needs [more AWS permissions](02-aws.md#permissions) than reading does.
