"""Checks `export --format github` against the real runner. Only works in a GitHub Actions job.
`write <envfuse>` exports to $GITHUB_ENV, and `read`, in a later step, checks what arrived."""
import json, os, subprocess, sys, tempfile

VALUES = {"PLAIN": "x", "EMPTY": "", "LINES": "a\nb", "ENDS": "a\n", "ENDS_TWICE": "a\n\n", "STARTS": "\n\na", "ONLY": "\n", "SPACES": " \ta ", "PERCENT": "100%0A%25 %",
          "QUOTES": "it's \"$HOME\" `id` \\", "UNICODE": "é 日本 \U0001f511", "INJECT": "x\nENVFUSE_EVIL=1\nENVFUSE_EVIL<<EOF\n1\nEOF"}
VALUES = {f"ENVFUSE_{k}": v for k, v in VALUES.items()}

if sys.argv[1] == "write":
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "envfuse.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"env": {k: {"default": v} for k, v in VALUES.items()}}, f)
        with open(os.environ["GITHUB_ENV"], "ab") as out:
            subprocess.run([sys.argv[2], "-c", path, "export", "--format", "github"], stdout=out, check=True)
else:
    # An empty variable may not reach the next step at all, which is as good.
    bad = {k: os.environ.get(k) for k, v in VALUES.items() if os.environ.get(k, "") != v}
    if "ENVFUSE_EVIL" in os.environ:
        bad["ENVFUSE_EVIL"] = os.environ["ENVFUSE_EVIL"]
    print(f"wrong: {bad}" if bad else "all arrived")
    sys.exit(bool(bad))
