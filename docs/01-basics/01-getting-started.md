---
title: Getting Started
section: Basics
description: Install envfuse and run your first command with it.
---

# Getting Started

## Install envfuse

On Linux or macOS:

```sh
curl -fsSL https://github.com/lukeshay/envfuse/releases/latest/download/install.sh | sh
```

This installs to `~/.local/bin`. To choose the version or folder:

```sh
curl -fsSL https://github.com/lukeshay/envfuse/releases/latest/download/install.sh | sh -s -- --version 0.2.0 --dir /usr/local/bin
```

With Homebrew, on Linux or an Apple silicon Mac:

```sh
brew install lukeshay/tap/envfuse
```

On Windows, in PowerShell:

```powershell
irm https://github.com/lukeshay/envfuse/releases/latest/download/install.ps1 | iex
```

This installs to `%LOCALAPPDATA%\Programs\envfuse` and adds it to your `PATH`. Set `$env:ENVFUSE_VERSION` or `$env:ENVFUSE_DIR` first to choose the version or folder.

There are builds for Linux (x64, arm64), macOS on Apple silicon, and Windows (x64). Windows support is experimental.

## Run a command

1. Create `envfuse.json` in your project:

   ```json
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

`npm start` now sees `DATABASE_URL`, read from `/app/dev/DATABASE_URL`, and `LOG_LEVEL`.

You need AWS credentials that can read the parameter. See [AWS](../guides/aws.html).

## Next steps

- [Choose which variables to set](configuration.html)
- [Use one config for every environment](vars.html)
- [Store a secret](../guides/setting-values.html)
- [Use envfuse in GitHub Actions](../guides/github-actions.html)
