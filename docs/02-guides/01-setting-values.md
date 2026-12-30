---
title: Setting Values
description: Store a secret, or a whole .env file, with envfuse set.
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

## Set everything in a .env file

`set --from` stores the value of each variable in a `.env` file, after asking once:

```console
$ envfuse --var env=dev set --from .env
Skipping:
  OLD_KEY is not in env
Set 2 variables?
  DATABASE_URL
    ssm:///app/dev/DATABASE_URL
    us-east-1, replaces version 3
  API_KEY
    ssm:///app/dev/API_KEY
    us-east-1, new
[y/N] y
Set DATABASE_URL (version 4)
Set API_KEY (version 1)
```

It skips variables that aren't in `envfuse.json`, that have no value, or that [can't be set](#what-you-cant-set). It checks everything it can before it stores the first value. If AWS then refuses one, the error says which were already stored.

Keys of the same Secrets Manager secret are stored together, in one new version.

> [!IMPORTANT]
> When it's done, check that nothing you need was skipped, then delete the `.env` file. It still has your secrets in it.

The file is read like this:

| In the file | What's stored |
|---|---|
| `A=some text # note` | `some text`. A comment needs a space before the `#`, so `A=pass#word` keeps all of it |
| `A='text'` or `` A=`text` `` | The text exactly as it is |
| `A="text"` | The text, with `\n`, `\r`, `\t`, `\"` and `\\` replaced by what they stand for |
| `A=$B` or `A=${B}` | `$B` or `${B}` as it is. envfuse doesn't fill in other variables |

A value in quotes can have several lines. If a name is there twice, the last one counts.

> [!NOTE]
> The `dotenv` package for Node.js starts a comment at any `#` that isn't in quotes, so it reads `A=pass#word` as `pass`. It also leaves `\t`, `\"` and `\\` as they are.

## Without a terminal

To use `set` where there's no terminal, add `--yes`.

## What you can't set

You can't set a variable that isn't in `env`, even if it comes from a path in `envFrom`, or one that has no `from`, is pinned to a version or label, or uses an ARN.

## Permissions

`set` needs [more AWS permissions](02-aws.md#permissions) than reading does.
