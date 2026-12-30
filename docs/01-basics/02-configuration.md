---
title: Configuration
description: List the variables to set in envfuse.json.
---

# Configuration

envfuse reads `envfuse.json` from the current folder, or the nearest parent that has one. To use another file, add `--config <path>`.

| Key | What it's for |
|---|---|
| `env` | The [variables to set](#variables). Required |
| `envFrom` | [SSM paths](#every-parameter-under-a-path) to load every parameter from |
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

A variable that's already set in your environment, and not empty, is left as it is and never fetched. With [`envFrom`](#every-parameter-under-a-path) it's also left as it is, but its parameter is still fetched.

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

## Every parameter under a path

To load every SSM parameter under a path without listing each one, add the path to `envFrom`:

```json title="envfuse.json"
{
  "envFrom": [
    "ssm:///app/{env}/*",
    { "from": "ssm:///shared/*", "include": "{ci}", "optional": true }
  ],
  "env": {}
}
```

Each parameter sets the variable named after the last part of its name, so `/app/dev/API_KEY` sets `API_KEY`. Only those directly under the path count, not those in deeper levels. `env` is still required, but it can be empty.

An address is `ssm:///`, a path, then `/*`. An item can also be an object with `from`, `include` and `optional`, which work [as they do in `env`](#variables). A path with no parameters is an error, unless it's `optional`.

If more than one place has a variable, the first of these wins:

1. Your environment, if it's already set and not empty
2. `env`. To leave a variable out, give it `"include": false` there, with any `from` or `default`
3. The last path in `envFrom` that has it

A path is always read in full, even the parameters that another place wins over. `envfuse set` only works for variables in `env`.

> [!WARNING]
> With `envFrom`, your config no longer shows exactly what gets set. Anyone who can create a parameter under the path can set a variable for your command, including ones that change how programs run, such as `PATH` or `LD_PRELOAD`. Only use a path that your team alone can write to. `envfuse check` shows what a path sets.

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
