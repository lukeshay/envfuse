---
title: GitHub Actions
section: Guides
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
