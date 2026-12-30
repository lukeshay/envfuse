---
title: Configuration
description: List the variables to set in envfuse.json.
---

# Configuration

envfuse reads `envfuse.json` from the current folder, or the nearest parent that has one. To use another file, add `--config <path>`.

| Key | What it's for |
|---|---|
| `env` | The [variables to set](#variables). Required, unless there's an `extends` |
| `vars` | [Values to reuse](03-vars.md) in `env`, such as the environment's name |
| `defaults` | [Settings for the sources](#defaults) |
| `extends` | [Another config to build on](#share-config-between-folders) |
| `$schema` | Gives you completion and checks in your editor |

[This example](https://github.com/lukeshay/envfuse/blob/main/examples/envfuse.json) shows every feature except `extends`.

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

A variable that's already set in your environment, and not empty, is left as it is and never fetched.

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

## Share config between folders

`extends` takes everything from another config. In a monorepo, put what's shared at the top:

```json title="envfuse.json"
{
  "vars": {
    "env": { "from": [{ "env": "ENVIRONMENT" }, { "file": ".environment" }, { "value": "dev" }] }
  },
  "defaults": { "ssm": { "region": "us-east-1" } },
  "env": {
    "SENTRY_DSN": "ssm:///shared/{env}/SENTRY_DSN",
    "LOG_LEVEL": { "default": "info" }
  }
}
```

Then add to it in each app:

```json title="apps/web/envfuse.json"
{
  "extends": "../../envfuse.json",
  "env": {
    "API_KEY": "ssm:///web/{env}/API_KEY",
    "LOG_LEVEL": { "default": "debug" }
  }
}
```

In `apps/web`, this sets `SENTRY_DSN`, `LOG_LEVEL` as `debug`, and `API_KEY`. envfuse never inherits from a parent folder's config unless you add `extends`.

- The path is relative to the config it's in. It can't be a URL, and there can only be one, but that config can extend another.
- A var or variable with the same name replaces the whole inherited one. `defaults` are replaced one source at a time.
- Inherited variables use the final vars, so declaring `env` again changes their addresses too.
- A var's `file` is relative to the config that declares it.

To drop an inherited variable, turn it off:

```json title="apps/web/envfuse.json"
{
  "extends": "../../envfuse.json",
  "env": {
    "SENTRY_DSN": { "default": "", "include": false }
  }
}
```

It needs the `default` because every variable must have that or a `from`.

## Editor support

Set `$schema` to this address:

```json title="envfuse.json"
{
  "$schema": "https://github.com/lukeshay/envfuse/releases/latest/download/envfuse.schema.json"
}
```

`envfuse schema` prints the same schema.
