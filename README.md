# envfuse

Run any command with its secrets loaded as environment variables. You list the variables in a JSON file, and envfuse fetches them from AWS SSM Parameter Store, sets them, and starts your command.

```sh
envfuse --var env=dev -- npm start
```

Secrets are never written to disk. envfuse is a single binary that doesn't need the AWS CLI.

> [!WARNING]
> envfuse fetches secrets using [Blood](https://blood-lang.org)'s TLS and cryptography, which are pre-alpha and haven't been audited.

## Install

On Linux or macOS:

```sh
curl -fsSL https://github.com/lukeshay/envfuse/releases/latest/download/install.sh | sh
```

This installs to `~/.local/bin`. To choose the version or folder:

```sh
curl -fsSL https://github.com/lukeshay/envfuse/releases/latest/download/install.sh | sh -s -- --version 0.1.0 --dir /usr/local/bin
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

## Quick start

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

## Commands

| Command | What it does |
|---|---|
| `envfuse [options] -- <command> [args...]` | Loads the variables, then runs the command |
| `envfuse [options] set <NAME> [value]` | [Stores a value](#setting-a-value) where `NAME`'s `from` points |
| `envfuse schema` | Prints the JSON Schema for `envfuse.json` |
| `envfuse update` | Installs the latest release over this one (needs `curl`). If you used Homebrew, run `brew upgrade envfuse` instead |
| `envfuse version` | Prints the version (also `--version`) |
| `envfuse help` | Prints the help (also `--help`, `-h`) |

| Option | What it does |
|---|---|
| `-c`, `--config <path>` | Uses this config file. By default, envfuse looks for `envfuse.json` in the current folder, then each parent |
| `--var <name=value>` | Sets a var that the config declares. Repeat it to set more |
| `--profile <name>` | Uses this AWS profile, ignoring any AWS credentials in the environment |
| `-y`, `--yes` | With `set`, skips the confirmation |

Your command replaces the envfuse process, so signals, input, output and the exit code all behave as if you'd run it directly. Windows can't do that, so there envfuse waits for your command and passes on its exit code. If envfuse fails first, it exits with 1, or with 127 if it can't find the command.

envfuse checks for a new release at most once a day, and tells you if there is one. It only checks when you're at a terminal, never in CI. Set `ENVFUSE_NO_UPDATE_CHECK=1` to turn it off.

### Setting a value

```console
$ envfuse --var env=dev set DATABASE_URL
Value for DATABASE_URL:
Set DATABASE_URL?
  ssm:///app/dev/DATABASE_URL
  us-east-1, replaces version 3
[y/N] y
Set DATABASE_URL (version 4)
```

If you leave the value out, envfuse reads it from stdin when something is piped in, and otherwise asks for it without showing it. Prefer those to `set NAME value`, which leaves the secret in your shell history. For a value with several lines, use stdin: `envfuse set TLS_KEY < key.pem`. One line break at the end is dropped.

A new parameter is created as a `SecureString`. An existing one keeps its type, KMS key and tier. To use `set` where there's no terminal, add `--yes`.

You can't set a variable that has no `from`, is pinned to a version or label, or uses an ARN.

## Config

[`examples/envfuse.json`](examples/envfuse.json) shows every feature. Set `$schema`, as in the quick start, to get completion and checks in your editor.

### `env`: the variables to set

Each value is either where to find it, or an object:

```json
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

`optional` and `include` take `true`, `false` or a [condition](#expressions).

A variable that's already set in your environment, and not empty, is left as it is and never fetched.

SSM is the only source so far:

| `from` | Parameter |
|---|---|
| `ssm:///app/API_KEY` | `/app/API_KEY` |
| `ssm://api-key` | `api-key`, with no leading slash |
| `ssm:///app/API_KEY:3` | Version 3. Labels work too |
| `ssm://arn:aws:ssm:us-east-1:123456789012:parameter/app/API_KEY` | One shared from another account |

### `vars`: values to reuse

Declare a var once, then use it in `env` as `{name}`:

```json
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
- `file` reads a whole file, with the path relative to the config.
- `value` is a fixed value.

An empty variable or file counts as having no value.

`type` is one of:

- `string`, the default
- `number`
- `boolean`: `false`, `0`, `no`, `off` and empty are false, and anything else is true

### Expressions

Anything inside `{ }` is an expression, so you can compare vars as well as insert them. A condition is a single expression that gives a boolean:

```json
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

### `defaults`: source settings

`defaults.ssm.region` sets the AWS region.

## AWS

envfuse needs permission for `ssm:GetParameters`, plus `kms:Decrypt` if your parameters use your own KMS key. `envfuse set` needs `ssm:DescribeParameters` and `ssm:PutParameter`, plus `kms:Encrypt` for your own KMS key (`kms:GenerateDataKey` in the advanced tier).

**Region:** the first of `AWS_REGION`, `defaults.ssm.region`, `AWS_DEFAULT_REGION` and your profile's region.

**Credentials:** envfuse looks in the same places as the AWS CLI, in the same order:

1. Environment variables
2. A role in your profile (`role_arn`)
3. Web identity, such as GitHub Actions OIDC
4. SSO (`aws sso login`)
5. The shared credentials file
6. `aws login`
7. `credential_process`
8. The config file
9. The legacy `AWS_CREDENTIAL_FILE` and Boto2 config
10. Container credentials (ECS, EKS Pod Identity)
11. The EC2 instance role

SSO and `aws login` sessions are refreshed when they can be, and the new tokens are saved in `~/.aws` for your other AWS tools.

**Not supported:** HTTP proxies, custom CA bundles, IPv6-only endpoints and servers without TLS 1.3. Roles that need MFA ask for a code on every run.

## GitHub Actions

```yaml
permissions:
  id-token: write
  contents: read

steps:
  - uses: actions/checkout@v7
  - uses: aws-actions/configure-aws-credentials@v6
    with:
      role-to-assume: arn:aws:iam::123456789012:role/deploy
      aws-region: us-east-1
  - uses: lukeshay/envfuse@v0.1.0
  - run: envfuse --var env=prod -- npm run deploy
```

The action installs the version you pin it to. Set its `version` input to install another one, or `latest`.

## Development

You need [Blood](https://blood-lang.org) 0.0.23 and Clang 16 or newer.

```sh
blood pkg fetch
blood test
blood build envfuse.main -o ./envfuse
```

The end-to-end tests run the binary against a fake AWS, and check that it picks the same credentials as botocore:

```sh
pip install -r test/requirements.txt
python3 test/e2e.py
```

Local builds have the version `dev`, which can't update itself, so the update tests are skipped. To run them, stamp a version before building, and don't commit it:

```sh
blood run scripts/release.blood -- stamp 0.0.1
```

To add a source, give it a scheme in `parse_ref` and a case in `fetch`, both in `src/source.blood`, then allow it in `src/schema.blood`.

### Releasing

1. Run the **Prepare release** workflow from the Actions tab. It works out the next version and opens a PR that updates `package.blood` and `CHANGELOG.md`. Run it again to add anything merged since.
2. On the PR, choose **Approve workflows to run**, as GitHub doesn't start checks on its own for PRs that a workflow opens.
3. Merge it. The **Release** workflow builds and tests every platform, then tags, publishes and updates the Homebrew tap.

Updating the tap needs a `HOMEBREW_TAP_KEY` secret: the private half of a deploy key with write access to [`lukeshay/homebrew-tap`](https://github.com/lukeshay/homebrew-tap).

The action is listed on the [GitHub Marketplace](https://github.com/marketplace?type=actions). GitHub only allows the first listing by hand: edit the latest release, tick **Publish this Action to the GitHub Marketplace** and save. Later releases should be added on their own. If one is missing, do the same for it.

If any build fails, nothing is published. Run **Release** by hand to try again. It runs on every push to `main`, but does nothing unless the version in `package.blood` is in the changelog and not yet released.

The version comes from the [conventional commits](https://www.conventionalcommits.org) since the last release, which are the PR titles:

| Change | Before 1.0 | From 1.0 |
|---|---|---|
| Breaking (`feat!:`) | minor | major |
| `feat:` | minor | minor |
| Anything else | patch | patch |

To choose the version yourself, such as `1.0.0`, enter it when you start **Prepare release**.

## License

[Apache 2.0](LICENSE)
