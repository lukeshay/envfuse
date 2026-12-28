---
title: envfuse
description: Run any command with its secrets loaded as environment variables.
---

# envfuse

Run any command with its secrets loaded as environment variables. You list the variables in a JSON file, and envfuse fetches them from AWS SSM Parameter Store or Secrets Manager, sets them, and starts your command.

```bash
envfuse --var env=dev -- npm start
```

- **Nothing is written to disk.** Secrets go straight into your command's environment.
- **One file for every environment.** Use [vars and expressions](01-basics/03-vars.md) to switch between dev and prod.
- **It uses the AWS sign-in you already have.** envfuse is a single binary that doesn't need the AWS CLI, and it finds [credentials](02-guides/02-aws.md) in the same places.

To set it up, read [Getting Started](01-basics/01-getting-started.md).

> [!WARNING]
> envfuse fetches secrets using [Blood](https://blood-lang.org)'s TLS and cryptography, which are pre-alpha and haven't been audited.

<CardGrid>
<LinkCard title="Configuration" description="List the variables to set in envfuse.json." href="01-basics/02-configuration.md" />
<LinkCard title="Setting Values" description="Store a secret with envfuse set." href="02-guides/01-setting-values.md" />
<LinkCard title="AWS" description="The permissions, region and credentials that envfuse uses." href="02-guides/02-aws.md" />
<LinkCard title="GitHub Actions" description="Load secrets in a workflow." href="02-guides/03-github-actions.md" />
</CardGrid>
