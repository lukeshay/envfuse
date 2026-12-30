---
title: Commands
description: Every envfuse command and option.
---

# Commands

| Command | What it does |
|---|---|
| `envfuse [options] -- <command> [args...]` | Loads the variables, then runs the command |
| `envfuse [options] set <NAME> [value]` | [Stores a value](../02-guides/01-setting-values.md) where `NAME`'s `from` points |
| `envfuse [options] set --from <file>` | [Stores every value in a `.env` file](../02-guides/01-setting-values.md#set-everything-in-a-env-file) |
| `envfuse [options] check [--offline]` | [Shows where each variable comes from](#check-your-config), without its value |
| `envfuse [options] export` | [Prints the variables and their values](../02-guides/04-exporting.md) |
| `envfuse init [file]` | [Creates `envfuse.json`](01-getting-started.md#start-from-a-env-file), with the names in a `.env` file if you give one |
| `envfuse schema` | Prints the JSON Schema for `envfuse.json` |
| `envfuse update` | Installs the latest release over this one (needs `curl`). If you used Homebrew, run `brew upgrade envfuse` instead |
| `envfuse version` | Prints the version (also `--version`) |
| `envfuse help` | Prints the help (also `--help`, `-h`) |

## Options

| Option | What it does |
|---|---|
| `-c`, `--config <path>` | Uses this config file. By default, envfuse looks for `envfuse.json` in the current folder, then each parent |
| `--var <name=value>` | Sets a var that the config declares. Repeat it to set more |
| `--profile <name>` | Uses this AWS profile, ignoring any AWS credentials in the environment |
| `--override` | Fetches variables that are [already set](02-configuration.md#variables-that-are-already-set) too, and replaces their values |
| `--offline` | With `check`, only [checks the config](#check-without-aws), without contacting AWS |
| `--format <format>` | With `export`, one of `dotenv` (the default), `docker`, `github`, `json` or `shell` |
| `--from <file>` | With `set`, the `.env` file to store the values of |
| `-y`, `--yes` | With `set`, skips the confirmation |

## Check your config

`envfuse check` looks up every variable, as running a command would, but only shows where each one comes from:

```console
$ envfuse --var env=prod check
DATABASE_URL  found         ssm:///app/prod/DATABASE_URL
SENTRY_DSN    skipped       ssm:///app/prod/SENTRY_DSN
LOG_LEVEL     default       ssm:///app/prod/LOG_LEVEL
DEBUG_TOKEN   not included
NODE_ENV      already set
```

| Result | Meaning |
|---|---|
| `found` | It has a value there |
| `default` | It uses its `default` |
| `skipped` | It wasn't found, but it's `optional` |
| `missing` | It wasn't found, and it's required |
| `not checked` | It has a source, but [`--offline`](#check-without-aws) doesn't look there |
| `not included` | Its `include` is false |
| `already set` | It's in your environment, so envfuse leaves it as it is |

Variables from a [path](02-configuration.md#every-parameter-under-a-path) come after those in `env`. A path with no parameters shows as `skipped` or `missing`, under its place in the config, such as `envFrom[0]`. With `--offline`, every path does, as `not checked`.

It exits with 1 if anything is missing or can't be read, so you can use it in CI. It needs the same AWS permissions as running a command.

With `--override`, variables that are already set are looked up too. `already set` then means that an `optional` one wasn't found, so it keeps the value it has.

### Check without AWS

`envfuse check --offline` checks the config, vars, expressions and addresses, but never contacts AWS. It doesn't need credentials or a region, so it works anywhere, such as on pull requests from forks:

```console
$ envfuse --var env=prod check --offline
DATABASE_URL  not checked   ssm:///app/prod/DATABASE_URL
SENTRY_DSN    not checked   ssm:///app/prod/SENTRY_DSN
LOG_LEVEL     not checked   ssm:///app/prod/LOG_LEVEL
DEBUG_TOKEN   not included
NODE_ENV      already set
```

It exits with 1 if the config has a mistake. It can't tell whether the values exist, so anything with a source is `not checked`, even if it has a `default` or is `optional`.

As when running a command, the addresses and expressions of variables that are `not included` or `already set` aren't checked. Use `--var` to check each environment in turn, as each can include different variables.

## How your command runs

Your command replaces the envfuse process, so signals, input, output and the exit code all behave as if you'd run it directly. Windows can't do that, so there envfuse waits for your command and passes on its exit code. If envfuse fails first, it exits with 1, or with 127 if it can't find the command.

## Update checks

envfuse checks for a new release at most once a day, and tells you if there is one. It only checks when you're at a terminal, never in CI. Set `ENVFUSE_NO_UPDATE_CHECK=1` to turn it off.
