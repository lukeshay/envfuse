# secret-manager

Loads secrets into environment variables, then runs a command with them. Written in [Blood](https://blood-lang.org), with no AWS CLI or SDK.

```sh
secret-manager --var stage=dev -- sst dev
```

> [!WARNING]
> Blood is pre-alpha and its TLS and cryptography are unaudited. This tool uses both to fetch secrets.

## Install

Linux (x64, arm64) and macOS (Apple silicon):

```sh
curl -fsSL https://github.com/lukeshay/secret-manager/releases/latest/download/install.sh | sh
```

It installs to `~/.local/bin`. Add `-s -- --version 0.1.0 --dir /usr/local/bin` after `sh` to change the version or folder.

In GitHub Actions:

```yaml
- uses: lukeshay/secret-manager@v0.1.0
- run: secret-manager --var stage=dev -- pnpm deploy
```

The action installs the version it's pinned to; `with: version:` picks another, or `latest`.

While this repo is private, `curl` can't reach the script without a token. From a clone, run `GITHUB_TOKEN=$(gh auth token) ./install.sh`. The action needs `with: token:` and only works in repos that this one shares its actions with.

## Config

`secret-manager.json` is found in the current folder or a parent; `--config` picks another. See [`examples/donations.json`](examples/donations.json).

```json
{
  "vars": {
    "stage": { "type": "string", "from": [{ "env": "SST_STAGE" }, { "file": ".sst/stage" }] },
    "ci": { "type": "boolean", "from": [{ "env": "CI" }, { "value": false }] },
    "logLevel": { "from": [{ "value": "info" }] }
  },
  "defaults": { "ssm": { "region": "us-west-2" } },
  "env": {
    "STRIPE_API_KEY": "ssm:///app/{stage}/STRIPE_API_KEY",
    "GITHUB_TOKEN": { "from": "ssm:///app/{stage}/GITHUB_TOKEN", "optional": "{!ci}" },
    "LOG_LEVEL": { "from": "ssm:///app/{stage}/LOG_LEVEL", "default": "{logLevel}" }
  }
}
```

**`vars`**: `--var name=value` wins, then the first `from` source with a value. Types are `string` (the default), `number` and `boolean` (`false`, `0`, `no` and `off` are false, anything else is true). `file` paths are relative to the config file. Empty variables and files count as unset.

**`env`**: a source URI, or an object:

| Key | Meaning |
|---|---|
| `from` | Source URI. `ssm:///a/b` is the parameter `/a/b`; `ssm://name`, ARNs and `:version` or `:label` work too |
| `optional` | `true`, `false`, `"{var}"` or `"{!var}"`. A missing optional parameter is skipped; any other fails |
| `default` | Used when the parameter is missing. Without `from`, it's simply the value |

Use `{{` and `}}` for literal braces. A variable that's already set and not empty is never overwritten or fetched.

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
blood test
blood build sm.main -o ./secret-manager
pip install -r test/requirements.txt && python3 test/e2e.py
python3 test/release_test.py
```

`test/e2e.py` runs each credential setup through botocore and this tool against a fake AWS, and checks that both pick the same credentials.

To add a source, add its scheme to `parse_ref` and an arm to `fetch` in `src/source.blood`.

## Release

Run the **Release** workflow from the Actions tab, on the default branch. It works out the version from the commits since the last tag, builds and tests every platform, then updates `CHANGELOG.md`, tags and publishes. Nothing is pushed or published unless every build passes.

| Commits since the last release | Before 1.0 | From 1.0 |
|---|---|---|
| `feat!:` or a `BREAKING CHANGE:` footer | minor | major |
| `feat:` | minor | minor |
| Anything else, conventional or not | patch | patch |

The first release uses the version in `package.blood`. To pick one yourself, such as `1.0.0`, fill in the workflow's version input.
