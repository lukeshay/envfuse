---
title: Exporting Values
description: Print your variables for tools that envfuse can't start.
---

# Exporting Values

If envfuse can start your command, [let it](../01-basics/01-getting-started.md#run-a-command). For anything else, such as an editor or a container, `envfuse export` prints the variables:

```console
$ envfuse --var env=dev export
DATABASE_URL='postgres://localhost/app'
LOG_LEVEL='info'
```

> [!CAUTION]
> This prints your secrets. If you save them to a file, keep it out of Git and delete it when you're done.

It prints what your command would see. That includes variables that are already set in your environment, with the values they have there. Add `--override` to [use the config's values instead](../01-basics/02-configuration.md#variables-that-are-already-set).

## Formats

Choose one with `--format`:

| Format | For |
|---|---|
| `dotenv` | `.env` files, including Docker Compose's. The default |
| `docker` | `docker run --env-file`, which doesn't understand quotes |
| `github` | [Later steps of a GitHub Actions job](03-github-actions.md#share-variables-with-later-steps) |
| `json` | Scripts and other programs |
| `shell` | `eval` in sh, Bash or Zsh |

`json` can hold any value. If another format can't hold one, such as a value with line breaks in `docker`, envfuse stops and names the variable, and prints nothing.

## Examples

Set the variables for [later steps of a GitHub Actions job](03-github-actions.md#share-variables-with-later-steps):

```bash
envfuse export --format github >> "$GITHUB_ENV"
```

Run a container, without saving a file. This needs Bash or Zsh:

```bash
docker run --env-file <(envfuse export --format docker) my-image
```

Load the variables into your shell with [direnv](https://direnv.net):

```bash title=".envrc"
eval "$(envfuse export --format shell)"
```
