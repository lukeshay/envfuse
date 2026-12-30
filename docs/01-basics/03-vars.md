---
title: Vars and Expressions
description: Use one config for every environment.
---

# Vars and Expressions

Declare a var once, then use it in `env` as `{name}`:

```json title="envfuse.json" "{env}"
{
  "vars": {
    "env": {
      "type": "string",
      "from": [{ "env": "ENVIRONMENT" }, { "file": ".environment" }, { "value": "dev" }]
    },
    "ci": {
      "type": "boolean",
      "from": [{ "env": "CI" }, { "value": false }]
    }
  },
  "env": {
    "API_KEY": "ssm:///app/{env}/API_KEY"
  }
}
```

`--var` always wins. Otherwise, envfuse takes the first item in `from` that has a value:

- `env` reads an environment variable.
- `file` reads a whole file, with the path relative to the config that declares the var.
- `value` is a fixed value.

An empty variable or file counts as having no value.

`type` is one of:

- `string`, the default
- `number`
- `boolean`: `false`, `0`, `no`, `off` and empty are false, and anything else is true

## Expressions

Anything inside `{ }` is an expression, so you can compare vars as well as insert them. A condition is a single expression that gives a boolean:

```json title="envfuse.json" "{env == 'prod' && !ci}" "{!ci}"
{
  "vars": {
    "env": { "from": [{ "env": "ENVIRONMENT" }, { "value": "dev" }] },
    "ci": { "type": "boolean", "from": [{ "env": "CI" }, { "value": false }] }
  },
  "env": {
    "PAGER_KEY": { "from": "ssm:///app/{env}/PAGER_KEY", "include": "{env == 'prod' && !ci}" },
    "GITHUB_TOKEN": { "from": "ssm:///app/{env}/GITHUB_TOKEN", "optional": "{!ci}" }
  }
}
```

| Operators | Work on |
|---|---|
| `!` | booleans |
| `==` `!=` `<` `>` `<=` `>=` | two values of the same type; ordering needs numbers |
| `&&` | booleans |
| `\|\|` | booleans |

The table runs from tightest to loosest, and parentheses group. Put text in single quotes. Types never convert, so comparing a number with `'3000'` is an error.

For a literal brace, write `{{` or `}}`.
