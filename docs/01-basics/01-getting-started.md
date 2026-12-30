---
title: Getting Started
description: Install envfuse and run your first command with it.
---

# Getting Started

## Install envfuse

<Tabs>
<TabItem label="Linux and macOS">

```sh
curl -fsSL https://github.com/lukeshay/envfuse/releases/latest/download/install.sh | sh
```

This installs to `~/.local/bin`. To choose the version or folder:

```sh
curl -fsSL https://github.com/lukeshay/envfuse/releases/latest/download/install.sh | sh -s -- --version 0.2.0 --dir /usr/local/bin
```

</TabItem>
<TabItem label="Homebrew">

On Linux or an Apple silicon Mac:

```sh
brew install lukeshay/tap/envfuse
```

</TabItem>
<TabItem label="Windows">

In PowerShell:

```powershell
irm https://github.com/lukeshay/envfuse/releases/latest/download/install.ps1 | iex
```

This installs to `%LOCALAPPDATA%\Programs\envfuse` and adds it to your `PATH`. Set `$env:ENVFUSE_VERSION` or `$env:ENVFUSE_DIR` first to choose the version or folder.

</TabItem>
</Tabs>

There are builds for Linux (x64, arm64), macOS on Apple silicon, and Windows (x64). Windows support is experimental.

## Run a command

<Steps>

1. Create `envfuse.json` in your project. `envfuse init` makes one to start from:

   ```json title="envfuse.json"
   {
     "$schema": "https://github.com/lukeshay/envfuse/releases/latest/download/envfuse.schema.json",
     "vars": {
       "env": { "from": [{ "env": "ENVIRONMENT" }, { "value": "dev" }] }
     },
     "defaults": { "ssm": { "region": "us-east-1" } },
     "env": {
       "DATABASE_URL": "ssm:///app/{env}/DATABASE_URL",
       "LOG_LEVEL": { "default": "info" }
     }
   }
   ```

2. Run your command after `--`:

   ```sh
   envfuse -- npm start
   ```

</Steps>

`npm start` now sees `DATABASE_URL`, read from `/app/dev/DATABASE_URL`, and `LOG_LEVEL`.

> [!IMPORTANT]
> You need AWS credentials that can read the parameter. See [AWS](../02-guides/02-aws.md).

## Start from a .env file

If your project has a `.env` file, give it to `envfuse init`:

```sh
envfuse init .env
```

This creates an `envfuse.json` that reads each of its variables from SSM, at `/<folder>/{env}/<NAME>`. It only copies the names, never the values. For anything that isn't a secret, replace the address with `{ "default": "..." }`.

Then store the values where `envfuse.json` now points:

```sh
envfuse set --from .env
```

It shows where each one goes and asks before it stores them. Delete the `.env` file afterwards, as it still has your secrets in it. See [Setting Values](../02-guides/01-setting-values.md#set-everything-in-a-env-file).

## Next steps

- [Choose which variables to set](02-configuration.md)
- [Use one config for every environment](03-vars.md)
- [Store a secret](../02-guides/01-setting-values.md)
- [Use envfuse in GitHub Actions](../02-guides/03-github-actions.md)
