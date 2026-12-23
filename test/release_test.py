#!/usr/bin/env python3
"""Runs scripts/release.py against throwaway git repos."""
import pathlib, shutil, subprocess, sys, tempfile, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


class Release(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        for name in ["scripts/release.py", "package.blood", "src/version.blood"]:
            (self.dir / name).parent.mkdir(exist_ok=True)
            shutil.copy(ROOT / name, self.dir / name)
        self.git("init", "-q")
        self.git("add", "-A")

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=self.dir, check=True, capture_output=True)

    def commit(self, *messages):
        for m in messages:
            self.git("commit", "--allow-empty", "-m", m)

    def run_script(self, *args):
        return subprocess.run([sys.executable, "scripts/release.py", *args], cwd=self.dir, capture_output=True, text=True)

    def bump(self, since, *messages, version=""):
        self.commit("start")
        self.git("tag", f"v{since}")
        self.commit(*messages)
        r = self.run_script("plan", "--version", version)
        return r.stdout.strip() or r.stderr.strip()

    def test_first_release_uses_the_package_version(self):
        self.commit("feat: start")
        version = (self.dir / "package.blood").read_text().split('version: "')[1].split('"')[0]
        self.assertEqual(self.run_script("plan").stdout.strip(), version)

    def test_patch(self):
        self.assertEqual(self.bump("0.1.0", "fix: a", "docs: b"), "0.1.1")

    def test_unconventional_is_a_patch(self):
        self.assertEqual(self.bump("0.1.9", "Update stuff", "feature add: nope", "feat:missing space"), "0.1.10")

    def test_minor(self):
        self.assertEqual(self.bump("0.1.3", "fix: a", "feat(cli): b", "whatever"), "0.2.0")

    def test_breaking_before_one(self):
        self.assertEqual(self.bump("0.1.3", "feat!: b"), "0.2.0")

    def test_breaking_bang(self):
        self.assertEqual(self.bump("1.2.3", "refactor(api)!: b"), "2.0.0")

    def test_breaking_footer(self):
        self.assertEqual(self.bump("1.2.3", "fix: b\n\nbody\n\nBREAKING CHANGE: gone"), "2.0.0")

    def test_minor_after_one(self):
        self.assertEqual(self.bump("1.2.3", "feat: b"), "1.3.0")

    def test_newest_tag_is_numeric(self):
        self.commit("start")
        self.git("tag", "v0.9.0")
        self.git("tag", "v0.10.0")
        self.commit("fix: a")
        self.assertEqual(self.run_script("plan").stdout.strip(), "0.10.1")

    def test_nothing_to_release(self):
        self.assertIn("nothing to release", self.bump("0.1.0"))

    def test_override(self):
        self.assertEqual(self.bump("0.4.0", "fix: a", version="1.0.0"), "1.0.0")

    def test_override_must_be_newer_and_valid(self):
        self.assertIn("not newer", self.bump("0.4.0", "fix: a", version="0.4.0"))
        self.assertIn("not a version", self.run_script("plan", "--version", "1.0; rm").stderr)

    def test_stamp(self):
        self.assertEqual(self.run_script("stamp", "1.2.3").returncode, 0)
        self.assertIn('VERSION: str = "1.2.3"\n', (self.dir / "src/version.blood").read_text())
        self.assertEqual(self.run_script("stamp", '1"').returncode, 1)

    def test_check_title(self):
        for title in ["feat: a", "fix(cli): b", "refactor!: c", "chore(release)!: d"]:
            self.assertEqual(self.run_script("check-title", "--", title).returncode, 0, title)
        for title in ["Add a thing", "feat:a", "feat:", "Feat: a", "feature: a", "feat(): a", "feat : a", "", "-h"]:
            self.assertEqual(self.run_script("check-title", "--", title).returncode, 1, title)

    def test_apply(self):
        self.commit("start")
        self.git("tag", "v0.1.0")
        self.commit("feat(cli)!: new flags", "Tidy up", "fix: a bug")
        for version in ["0.2.0", "0.3.0"]:
            r = self.run_script("apply", version, "--notes", "notes.md")
            self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('    version: "0.3.0"\n', (self.dir / "package.blood").read_text())
        self.assertIn('VERSION: str = "dev"\n', (self.dir / "src/version.blood").read_text())
        notes = (self.dir / "notes.md").read_text()
        for part in ["### Breaking changes\n\n- new flags", "### Features\n\n- **cli:** new flags ([", "### Fixes\n\n- a bug", "### Other changes\n\n- Tidy up", "compare/v0.1.0...v0.3.0"]:
            self.assertIn(part, notes)
        log = (self.dir / "CHANGELOG.md").read_text()
        self.assertEqual(log.count("# Changelog\n"), 1)
        self.assertLess(log.index("## 0.3.0"), log.index("## 0.2.0"))


if __name__ == "__main__":
    unittest.main()
