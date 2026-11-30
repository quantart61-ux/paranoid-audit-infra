#!/usr/bin/env python3
"""PreToolUse hook for Edit/Write/NotebookEdit. Exit 2 blocks the call (stderr goes to Claude).
Blocks: paths outside the project (symlinks resolved), protected files and directories,
and changes to EXISTING files under tests/ (new test files are allowed)."""
import json, os, sys

PROTECTED_FILES = {
    "check.sh", "build.sh", "san.sh", "alloc.sh", "requirements.txt", "AGENTS.md",
    "CLAUDE.md", "opencode.json", "docs/MASTER_ARCHITECTURE_SPEC.md", ".gitattributes",
}
PROTECTED_DIRS = ("infra/", "benchmarks/", "tests/fixtures/", ".claude/", ".git/", ".venv/", "build/")


def block(msg):
    print(f"BLOCKED by guard_paths: {msg}. See CLAUDE.md section 2; ask the owner.", file=sys.stderr)
    sys.exit(2)


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        block("could not parse hook input")
    ti = data.get("tool_input") or {}
    path = ti.get("file_path") or ti.get("notebook_path") or ""
    if not path:
        block("no file path in tool input")
    root = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or ".")
    real = os.path.realpath(path)
    if os.path.commonpath([real, root]) != root:
        block(f"{path} resolves outside the project")
    rel = os.path.relpath(real, root).replace(os.sep, "/")
    if rel in PROTECTED_FILES or rel.startswith(PROTECTED_DIRS):
        block(f"{rel} is protected")
    if rel.startswith("tests/") and os.path.exists(real):
        block(f"{rel} is an existing test; only new test files may be added")
    sys.exit(0)


if __name__ == "__main__":
    main()
