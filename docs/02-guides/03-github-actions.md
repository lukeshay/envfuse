---
title: GitHub Actions
description: Load secrets in a workflow.
---

# GitHub Actions

This signs in to AWS with OIDC, then runs a deploy with its secrets loaded:

```yaml title=".github/workflows/deploy.yml" {11-12}
permissions:
  id-token: write
  contents: read

steps:
  - uses: actions/checkout@v7
  - uses: aws-actions/configure-aws-credentials@v6
    with:
      role-to-assume: arn:aws:iam::123456789012:role/deploy
      aws-region: us-east-1
  - uses: lukeshay/envfuse@v0.2.0
  - run: envfuse --var env=prod -- npm run deploy
```

The action installs the version you pin it to. Set its `version` input to install another one, or `latest`.

## Check pull requests

Pull requests from forks can't sign in to AWS. [`check --offline`](../01-basics/04-commands.md#check-without-aws) finds mistakes in your config without it. Run it once for each environment:

```yaml title=".github/workflows/check.yml" {14-15}
on: pull_request

permissions:
  contents: read

jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: lukeshay/envfuse@v0.2.0
        with:
          version: latest
      - run: envfuse --var env=dev check --offline
      - run: envfuse --var env=prod check --offline
```

## Share variables with later steps

If envfuse can't run the command that needs the variables, such as when it's inside another action, set them for the rest of the job:

```yaml
  - run: envfuse --var env=prod export --format github >> "$GITHUB_ENV"
    shell: bash
  - uses: some/deploy-action@v1
```

> [!WARNING]
> Every later step in the job can then read your secrets, including third-party actions. When you can, run the command with `envfuse --` instead, so that only that command gets them.

GitHub shows these variables in the log of each later step, so don't set `ENVFUSE_NO_MASK` here. [Secrets are hidden](#secrets-in-logs), but other values aren't.

Keep `shell: bash` on Windows, as PowerShell can change the line breaks in your values.

envfuse stops, names the variable and sets nothing if GitHub doesn't allow a name, or if a value has a carriage return. GitHub doesn't allow `NODE_OPTIONS`, or the variables it sets itself, such as `GITHUB_SHA` and `RUNNER_OS`.

## Secrets in logs

In a workflow, envfuse asks GitHub to hide your secrets, so that they show as `***` in the job's logs. This covers everything from Secrets Manager, and `SecureString` parameters from SSM. Other parameters, defaults and variables that were already set aren't hidden.

GitHub only hides exact matches. If your command prints a secret in another form, such as Base64 or one field of a JSON secret, it still shows. In a value with several lines, those shorter than 4 characters aren't hidden either.

> [!WARNING]
> envfuse does this by printing the secrets to stderr, where GitHub picks them up. If a step sends envfuse's stderr somewhere else, such as with `2>&1` into a file, the secrets go there and aren't hidden. Set `ENVFUSE_NO_MASK=1` for that step.
