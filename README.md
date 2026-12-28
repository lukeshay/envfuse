# envfuse

Run any command with its secrets loaded as environment variables. You list the variables in a JSON file, and envfuse fetches them from AWS SSM Parameter Store or Secrets Manager, sets them, and starts your command.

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

1. Create `envfuse.json` in your project. `envfuse init` makes one to start from, and `envfuse init .env` fills it with the names in your `.env` file:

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

## Documentation

Read the [documentation](https://lukeshay.github.io/envfuse) for more:

- [Configuration](https://lukeshay.github.io/envfuse/basics/configuration.html)
- [Vars and expressions](https://lukeshay.github.io/envfuse/basics/vars.html)
- [Commands](https://lukeshay.github.io/envfuse/basics/commands.html)
- [Setting values](https://lukeshay.github.io/envfuse/guides/setting-values.html)
- [AWS permissions, region and credentials](https://lukeshay.github.io/envfuse/guides/aws.html)
- [GitHub Actions](https://lukeshay.github.io/envfuse/guides/github-actions.html)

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

### Documentation

The documentation is in `docs/`. To preview it, install [docfuse](https://github.com/lukeshay/docfuse) and run `docfuse dev`.

Only a release publishes it, so the site always matches the latest version.

### Releasing

The **Release** workflow runs on every push to `main`. It keeps a release PR open that updates `package.blood` and `CHANGELOG.md` with everything merged since the last release.

1. On the release PR, choose **Approve workflows to run**, as GitHub doesn't start checks on its own for PRs that a workflow opens. Each update to the PR needs this again.
2. Merge it. The workflow then builds and tests every platform, tags, publishes, and updates the Homebrew tap and the documentation site.

Updating the tap needs a `HOMEBREW_TAP_KEY` secret: the private half of a deploy key with write access to [`lukeshay/homebrew-tap`](https://github.com/lukeshay/homebrew-tap).

The action is listed on the [GitHub Marketplace](https://github.com/marketplace?type=actions). GitHub only allows the first listing by hand: edit the latest release, tick **Publish this Action to the GitHub Marketplace** and save. Later releases should be added on their own. If one is missing, do the same for it.

If any build fails, nothing is published. Run **Release** by hand to try again.

The version comes from the [conventional commits](https://www.conventionalcommits.org) since the last release, which are the PR titles:

| Change | Before 1.0 | From 1.0 |
|---|---|---|
| Breaking (`feat!:`) | minor | major |
| `feat:` | minor | minor |
| Anything else | patch | patch |

To choose the version yourself, such as `1.0.0`, enter it when you run **Release** by hand. Later merges keep it, unless the commits call for a higher one.

## License

[Apache 2.0](LICENSE)
