"""Check tracked Python syntax and files that must stay out of the repository."""

from pathlib import Path
import ast
import json
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
LOCAL_ONLY_PARTS = {
    ".private",
    ".pdf-tools",
    "node_modules",
    ".pixi",
    "check-config",
}
MAX_GIT_FILE_BYTES = 100 * 1024 * 1024


def git(*args):
    """Run a read-only Git command at the repository root."""

    return subprocess.check_output(["git", *args], cwd=ROOT)


def main():
    """Print a JSON report and fail when a repository check finds an error."""

    result = {"tracked_files": 0, "python_files": 0, "errors": []}
    for raw in git("ls-files", "-z").split(b"\0"):
        if not raw:
            continue
        name = raw.decode()
        path = ROOT / name
        result["tracked_files"] += 1
        if any(part in LOCAL_ONLY_PARTS for part in path.relative_to(ROOT).parts):
            result["errors"].append("Local-only file tracked: " + name)
        if path.stat().st_size >= MAX_GIT_FILE_BYTES:
            result["errors"].append("Oversized Git blob: " + name)
        if path.suffix in {".py", ".FCMacro"}:
            result["python_files"] += 1
            try:
                ast.parse(path.read_text(encoding="utf-8-sig"), filename=name)
            except (SyntaxError, UnicodeError) as exc:
                result["errors"].append(str(exc))

    result["passed"] = not result["errors"]
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
