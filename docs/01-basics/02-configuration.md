---
title: Configuration
description: List the variables to set in envfuse.json.
---

# Configuration

envfuse reads `envfuse.json` from the current folder, or the nearest parent that has one. To use another file, add `--config <path>`.

| Key | What it's for |
|---|---|
| `env` | The [variables to set](#variables). Required |
| `vars` | [Values to reuse](03-vars.md) in `env`, such as the environment's name |
| `defaults` | [Settings for the sources](#defaults) |
| `$schema` | Gives you completion and checks in your editor |

[This example](https://github.com/lukeshay/envfuse/blob/main/examples/envfuse.json) shows every feature.

## Variables

Each value is either where to find it, or an object:

```json title="envfuse.json"
{
  "env": {
    "API_KEY": "ssm:///app/API_KEY",
    "SENTRY_DSN": { "from": "ssm:///app/SENTRY_DSN", "optional": true },
    "LOG_LEVEL": { "from": "ssm:///app/LOG_LEVEL", "default": "info" },
    "PORT": { "default": 3000 }
  }
}
```

| Key | Default | Meaning |
|---|---|---|
| `from` | | Where to find the value |
| `default` | | The value to use if it isn't found, or if there's no `from` |
| `optional` | `false` | If true, a value that isn't found is skipped instead of being an error |
| `include` | `true` | If false, the variable is ignored: not fetched, set or checked |

`optional` and `include` take `true`, `false` or a [condition](03-vars.md#expressions).

### Variables that are already set

A variable that's already set in your environment, and not empty, is left as it is and never fetched. To use the config's values instead, add `--override`:

```bash
envfuse --override -- npm start
```

A value that's found, or a `default`, then replaces the one in your environment. If neither exists, an `optional` variable keeps the value it has, and a required one is an error. Variables whose `include` is false are still left alone, and [vars](03-vars.md) can still come from your environment.

## Sources

### SSM Parameter Store

| `from` | Parameter |
|---|---|
| `ssm:///app/API_KEY` | `/app/API_KEY` |
| `ssm://api-key` | `api-key`, with no leading slash |
| `ssm:///app/API_KEY:3` | Version 3. Labels work too |
| `ssm://arn:aws:ssm:us-east-1:123456789012:parameter/app/API_KEY` | One shared from another account |

### Secrets Manager

| `from` | Value |
|---|---|
| `secretsmanager://app/api-key` | The whole secret called `app/api-key` |
| `secretsmanager://app/db#password` | The `password` key of a secret that holds a JSON object |
| `secretsmanager://arn:aws:secretsmanager:us-east-1:123456789012:secret:app/db-a1b2c3#password` | One from another account |

A secret is fetched once, however many of its keys you use. A key that's missing or `null` counts as not found, so `default` and `optional` work. Keys that hold a list or an object give you its JSON.

You always get the current version. Binary secrets aren't supported.

## Defaults

`defaults.ssm.region` and `defaults.secretsmanager.region` set the AWS region for each source. `AWS_REGION` overrides both. See [Region](../02-guides/02-aws.md#region).

```json title="envfuse.json"
{
  "defaults": {
    "ssm": { "region": "us-east-1" },
    "secretsmanager": { "region": "us-east-1" }
  }
}
```

## Editor support

Set `$schema` to this address:

```json title="envfuse.json"
{
  "$schema": "https://github.com/lukeshay/envfuse/releases/latest/download/envfuse.schema.json"
}
```

`envfuse schema` prints the same schema.
