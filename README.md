# envfuse

Fuses secrets into the environment: loads them as variables, then runs a command with them. Written in [Blood](https://blood-lang.org), with no AWS CLI or SDK.

```sh
envfuse --var env=dev -- npm start
```

> [!WARNING]
> Blood is pre-alpha and its TLS and cryptography are unaudited. This tool uses both to fetch secrets.

## Install

Linux (x64, arm64) and macOS (Apple silicon):

```sh
curl -fsSL https://github.com/lukeshay/envfuse/releases/latest/download/install.sh | sh
```

It installs to `~/.local/bin`. Add `-s -- --version 0.1.0 --dir /usr/local/bin` after `sh` to change the version or folder.

In GitHub Actions:

```yaml
- uses: lukeshay/envfuse@v0.1.0
- run: envfuse --var env=dev -- npm run deploy
```

The action installs the version it's pinned to; `with: version:` picks another, or `latest`.

While this repo is private, `curl` can't reach the script without a token. From a clone, run `GITHUB_TOKEN=$(gh auth token) ./install.sh`. The action needs `with: token:` and only works in repos that this one shares its actions with.

## Config

`envfuse.json` is found in the current folder or a parent; `--config` picks another. [`examples/envfuse.json`](examples/envfuse.json) shows every feature.

```json
{
  "vars": {
    "env": { "type": "string", "from": [{ "env": "ENVIRONMENT" }, { "file": ".environment" }] },
    "ci": { "type": "boolean", "from": [{ "env": "CI" }, { "value": false }] },
    "logLevel": { "from": [{ "value": "info" }] }
  },
  "defaults": { "ssm": { "region": "us-west-2" } },
  "env": {
    "STRIPE_API_KEY": "ssm:///app/{env}/STRIPE_API_KEY",
    "GITHUB_TOKEN": { "from": "ssm:///app/{env}/GITHUB_TOKEN", "optional": "{!ci}" },
    "LOG_LEVEL": { "from": "ssm:///app/{env}/LOG_LEVEL", "default": "{logLevel}" }
  }
}
```

**`vars`**: `--var name=value` wins, then the first `from` source with a value. Types are `string` (the default), `number` and `boolean` (`false`, `0`, `no` and `off` are false, anything else is true). `file` paths are relative to the config file. Empty variables and files count as unset.

**`env`**: a source URI, or an object:

| Key | Meaning |
|---|---|
| `from` | Source URI. `ssm:///a/b` is the parameter `/a/b`; `ssm://name`, ARNs and `:version` or `:label` work too |
| `include` | `true` (the default), `false` or a condition. When false, the entry is ignored: not fetched, set or checked |
| `optional` | `true`, `false` (the default) or a condition. A missing optional parameter is skipped; any other fails |
| `default` | Used when the parameter is missing. Without `from`, it's simply the value |

**Expressions** go inside `{ }`, anywhere a var can. A condition is a single one that gives a boolean:

```json
"PAGER_KEY": { "from": "ssm:///app/{env}/PAGER_KEY", "include": "{env == 'prod' && !ci}" }
```

| Operators, loosest first | Works on |
|---|---|
| `\|\|` | booleans |
| `&&` | booleans |
| `==` `!=` | two values of the same type |
| `<` `>` `<=` `>=` | numbers |
| `!` | booleans |

Text goes in single quotes, and parentheses group. Types never convert, so `port == '3000'` is an error when `port` is a number.

Use `{{` and `}}` for literal braces. A variable that's already set and not empty is never overwritten or fetched.

### Editor support

`envfuse schema` prints the config's JSON Schema, which is also attached to each release. Point to it for completion and checks in your editor:

```json
{
  "$schema": "https://github.com/lukeshay/envfuse/releases/latest/download/envfuse.schema.json"
}
```

## AWS

Region: `AWS_REGION`, `defaults.ssm.region`, `AWS_DEFAULT_REGION`, then the profile's.

Credentials, in the AWS CLI's order:

1. Environment variables (skipped with `--profile`)
2. Assume role from the profile (`source_profile`, `credential_source`, `external_id`, `mfa_serial`)
3. Web identity (GitHub Actions and EKS OIDC)
4. SSO
5. Shared credentials file
6. `aws login`
7. `credential_process`
8. Config file
9. `AWS_CREDENTIAL_FILE`
10. Boto2 config
11. Container (ECS, EKS Pod Identity)
12. EC2 instance metadata

Refreshed SSO and login tokens are saved back to the shared `~/.aws` caches.

Not supported: HTTP proxies, IPv6-only endpoints, custom CA bundles (`AWS_CA_BUNDLE`), servers without TLS 1.3, and the AWS CLI's assume-role cache, so a profile with `mfa_serial` asks for a code on every run.

## Develop

Needs Blood 0.0.19 and Clang 16+.

```sh
blood pkg fetch
blood test
blood build envfuse.main -o ./envfuse
pip install -r test/requirements.txt && python3 test/e2e.py
```

`test/e2e.py` runs each credential setup through botocore and this tool against a fake AWS, and checks that both pick the same credentials.

Local builds report their version as `dev`; the release workflow stamps the real one in `src/version.blood` just before compiling.

To add a source, add its scheme to `parse_ref` and an arm to `fetch` in `src/source.blood`, and update `src/schema.blood`.

## Release

Run the **Release** workflow from the Actions tab, on the default branch. It works out the version from the commits since the last tag, builds and tests every platform, then updates `CHANGELOG.md`, tags and publishes. Nothing is pushed or published unless every build passes.

| Commits since the last release | Before 1.0 | From 1.0 |
|---|---|---|
| `feat!:` or a `BREAKING CHANGE:` footer | minor | major |
| `feat:` | minor | minor |
| Anything else, conventional or not | patch | patch |

The first release uses the version in `package.blood`. To pick one yourself, such as `1.0.0`, fill in the workflow's version input.
