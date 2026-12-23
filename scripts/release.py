#!/usr/bin/env python3
"""Works out the next release from the conventional commits since the last `v*` tag.

    release.py plan [--version X.Y.Z]            print the next version
    release.py apply X.Y.Z [--notes FILE]        update package.blood and CHANGELOG.md, write the notes
    release.py stamp X.Y.Z                       put the version in the source, just before a build
    release.py check-title TITLE                 fail unless TITLE is a conventional commit

`feat` is a minor bump and a breaking change a major one (a minor one before 1.0). Everything else is
a patch, including commits that don't follow the format.
"""
import argparse, datetime, pathlib, re, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPO_URL = "https://github.com/lukeshay/envfuse"
SEMVER = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
SUBJECT = re.compile(r"(?P<type>[A-Za-z]+)(?:\((?P<scope>[^()]+)\))?(?P<bang>!)?: +(?P<text>\S.*)$")
BREAKING = re.compile(r"^BREAKING[ -]CHANGE: +(.+)", re.M)
SECTIONS = {"feat": "Features", "fix": "Fixes", "perf": "Performance", "revert": "Reverts", "docs": "Documentation"}
TYPES = ["feat", "fix", "perf", "revert", "docs", "style", "refactor", "test", "build", "ci", "chore"]
MANIFEST = ("package.blood", re.compile(r'^(    version: ")[^"]+(")', re.M))
SOURCE = ("src/version.blood", re.compile(r'^(pub const VERSION: str = ")[^"]+(")', re.M))


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout


def last_version():
    tags = [t[1:] for t in git("tag", "--merged", "HEAD", "--list", "v*").split() if SEMVER.match(t[1:])]
    return max(tags, key=lambda v: tuple(map(int, v.split("."))), default=None)


def commits(since):
    """Newest first, merges left out."""
    raw = git("log", "--no-merges", "--format=%H%x1f%s%x1f%b%x1e", f"v{since}..HEAD" if since else "HEAD")
    out = []
    for record in filter(None, (r.strip("\n") for r in raw.split("\x1e"))):
        sha, subject, body = record.split("\x1f")
        m, note = SUBJECT.match(subject), BREAKING.search(body)
        out.append({
            "sha": sha,
            "type": m["type"].lower() if m else None,
            "scope": m["scope"] if m else None,
            "text": m["text"] if m else subject,
            "breaking": (note[1] if note else m["text"] if m and m["bang"] else None),
        })
    return out


def next_version(since, found):
    if not since:
        name, pattern = MANIFEST
        return pattern.search((ROOT / name).read_text())[0].split('"')[1]
    major, minor, patch = map(int, since.split("."))
    breaking = any(c["breaking"] for c in found)
    if breaking and major:
        return f"{major + 1}.0.0"
    if breaking or any(c["type"] == "feat" for c in found):
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def render(found):
    groups = {}
    for c in found:
        line = f"- {'**' + c['scope'] + ':** ' if c['scope'] else ''}{c['text']} ([{c['sha'][:7]}]({REPO_URL}/commit/{c['sha']}))"
        groups.setdefault(SECTIONS.get(c["type"], "Other changes"), []).append(line)
        if c["breaking"]:
            groups.setdefault("Breaking changes", []).append(f"- {c['breaking']}")
    order = ["Breaking changes", *SECTIONS.values(), "Other changes"]
    return "\n\n".join(f"### {name}\n\n" + "\n".join(groups[name]) for name in order if name in groups) + "\n"


def plan(override):
    since = last_version()
    found = commits(since)
    if not found:
        sys.exit(f"nothing to release: no commits since v{since}")
    if not override:
        return next_version(since, found)
    if not SEMVER.match(override):
        sys.exit(f"{override!r} is not a version like 1.2.3")
    if since and tuple(map(int, override.split("."))) <= tuple(map(int, since.split("."))):
        sys.exit(f"{override} is not newer than {since}")
    return override


def set_version(target, version):
    if not SEMVER.match(version):
        sys.exit(f"{version!r} is not a version like 1.2.3")
    name, pattern = target
    path = ROOT / name
    text, count = pattern.subn(rf"\g<1>{version}\g<2>", path.read_text())
    if count != 1:
        sys.exit(f"{name}: expected one version, found {count}")
    path.write_text(text)


def apply(version, notes):
    set_version(MANIFEST, version)
    since = last_version()
    body = render(commits(since))
    log = ROOT / "CHANGELOG.md"
    old = log.read_text().removeprefix("# Changelog\n") if log.exists() else ""
    today = datetime.datetime.now(datetime.timezone.utc).date()
    log.write_text(f"# Changelog\n\n## {version} ({today})\n\n{body}{old}")
    if notes:
        compare = f"\n[All changes]({REPO_URL}/compare/v{since}...v{version})\n" if since else ""
        pathlib.Path(notes).write_text(body + compare)


def check_title(title):
    m = SUBJECT.match(title)
    if not m or m["type"] not in TYPES:
        sys.exit(f"{title!r} is not a conventional commit.\nUse `type: text` or `type(scope): text`, with `!` before the colon for a breaking change.\nTypes: {', '.join(TYPES)}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("plan")
    a.add_argument("--version", default="")
    b = sub.add_parser("apply")
    b.add_argument("version")
    b.add_argument("--notes")
    sub.add_parser("stamp").add_argument("version")
    c = sub.add_parser("check-title")
    c.add_argument("title")
    args = p.parse_args()
    if args.cmd == "plan":
        print(plan(args.version))
    elif args.cmd == "stamp":
        set_version(SOURCE, args.version)
    elif args.cmd == "check-title":
        check_title(args.title)
    else:
        apply(args.version, args.notes)
