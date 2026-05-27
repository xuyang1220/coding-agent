"""Tools the agent can call. Read tools are always allowed; write/shell tools
are gated by the caller (see agent.py)."""
from __future__ import annotations

import fnmatch
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

# ---------- Schemas exposed to the Anthropic API ----------

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "list_dir",
        "description": (
            "List entries in a directory (non-recursive by default). "
            "Use this to explore the repo layout before reading files."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path relative to repo root, '.' for root."},
                "recursive": {"type": "boolean", "default": False},
                "max_entries": {"type": "integer", "default": 200},
            },
            "required": ["path"],
        },
    },
    {
        "name": "view_file",
        "description": (
            "Read the contents of a single text file. Returns numbered lines. "
            "Use `start_line` and `end_line` for large files."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "start_line": {"type": "integer", "default": 1},
                "end_line": {"type": "integer", "default": -1, "description": "-1 means EOF."},
            },
            "required": ["path"],
        },
    },
    {
        "name": "grep",
        "description": (
            "Search files for a regex pattern. Returns matching lines with paths and line numbers. "
            "Prefer this over reading many files when looking for a symbol or string."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "path": {"type": "string", "default": "."},
                "glob": {"type": "string", "default": "*.py", "description": "Filename glob filter."},
                "max_results": {"type": "integer", "default": 100},
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "write_file",
        "description": (
            "Create a new file OR overwrite an existing one. "
            "REQUIRES write permission. Prefer str_replace for small edits."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"},
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "str_replace",
        "description": (
            "Replace an exact string in a file with a new string. "
            "`old` must match exactly once. REQUIRES write permission."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "old": {"type": "string"},
                "new": {"type": "string"},
            },
            "required": ["path", "old", "new"],
        },
    },
    {
        "name": "run_shell",
        "description": (
            "Run a shell command from the repo root. Useful for `pytest`, `pip install`, `git diff`, "
            "`python scripts/...`. REQUIRES write permission. Times out after 120s."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "timeout": {"type": "integer", "default": 120},
            },
            "required": ["command"],
        },
    },
]

READ_TOOLS = {"list_dir", "view_file", "grep"}
WRITE_TOOLS = {"write_file", "str_replace", "run_shell"}


# ---------- Sandbox / path safety ----------


@dataclass
class Sandbox:
    """Restricts file ops to the repo root. Refuses .. traversal."""

    root: Path

    def resolve(self, rel: str) -> Path:
        p = (self.root / rel).resolve()
        if self.root.resolve() not in p.parents and p != self.root.resolve():
            raise ValueError(f"Path '{rel}' escapes the repo root.")
        return p


# ---------- Tool implementations ----------


_IGNORE_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules", ".mypy_cache", ".pytest_cache"}


def _list_dir(sb: Sandbox, path: str, recursive: bool = False, max_entries: int = 200) -> str:
    base = sb.resolve(path)
    if not base.exists():
        return f"ERROR: {path} does not exist."
    if not base.is_dir():
        return f"ERROR: {path} is not a directory."
    out: list[str] = []
    if recursive:
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in _IGNORE_DIRS]
            for f in filenames:
                rel = Path(dirpath, f).relative_to(sb.root)
                out.append(str(rel))
                if len(out) >= max_entries:
                    out.append(f"... (truncated at {max_entries})")
                    return "\n".join(out)
    else:
        for entry in sorted(base.iterdir()):
            if entry.name in _IGNORE_DIRS:
                continue
            marker = "/" if entry.is_dir() else ""
            out.append(f"{entry.name}{marker}")
    return "\n".join(out) if out else "(empty)"


def _view_file(sb: Sandbox, path: str, start_line: int = 1, end_line: int = -1) -> str:
    p = sb.resolve(path)
    if not p.exists():
        return f"ERROR: {path} does not exist."
    if not p.is_file():
        return f"ERROR: {path} is not a file."
    try:
        text = p.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return f"ERROR: {path} is not a text file."
    lines = text.splitlines()
    if end_line == -1 or end_line > len(lines):
        end_line = len(lines)
    start_line = max(1, start_line)
    chunk = lines[start_line - 1 : end_line]
    width = len(str(end_line))
    return "\n".join(f"{i + start_line:>{width}}  {ln}" for i, ln in enumerate(chunk))


def _grep(sb: Sandbox, pattern: str, path: str = ".", glob: str = "*.py", max_results: int = 100) -> str:
    base = sb.resolve(path)
    try:
        regex = re.compile(pattern)
    except re.error as e:
        return f"ERROR: bad regex: {e}"
    hits: list[str] = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if d not in _IGNORE_DIRS]
        for f in filenames:
            if not fnmatch.fnmatch(f, glob):
                continue
            fp = Path(dirpath, f)
            try:
                for i, line in enumerate(fp.read_text(encoding="utf-8").splitlines(), 1):
                    if regex.search(line):
                        rel = fp.relative_to(sb.root)
                        hits.append(f"{rel}:{i}: {line.rstrip()}")
                        if len(hits) >= max_results:
                            hits.append(f"... (truncated at {max_results})")
                            return "\n".join(hits)
            except (UnicodeDecodeError, PermissionError):
                continue
    return "\n".join(hits) if hits else "(no matches)"


def _write_file(sb: Sandbox, path: str, content: str) -> str:
    p = sb.resolve(path)
    existed = p.exists()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    verb = "Overwrote" if existed else "Created"
    return f"{verb} {path} ({len(content)} bytes, {len(content.splitlines())} lines)."


def _str_replace(sb: Sandbox, path: str, old: str, new: str) -> str:
    p = sb.resolve(path)
    if not p.exists():
        return f"ERROR: {path} does not exist."
    text = p.read_text(encoding="utf-8")
    count = text.count(old)
    if count == 0:
        return f"ERROR: `old` string not found in {path}."
    if count > 1:
        return f"ERROR: `old` string matches {count} times in {path}; make it more specific."
    p.write_text(text.replace(old, new, 1), encoding="utf-8")
    return f"Edited {path} (1 replacement)."


def _run_shell(sb: Sandbox, command: str, timeout: int = 120) -> str:
    try:
        proc = subprocess.run(
            command,
            shell=True,
            cwd=sb.root,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return f"ERROR: command timed out after {timeout}s."
    parts = [f"exit code: {proc.returncode}"]
    if proc.stdout:
        parts.append(f"--- stdout ---\n{proc.stdout.rstrip()}")
    if proc.stderr:
        parts.append(f"--- stderr ---\n{proc.stderr.rstrip()}")
    return "\n".join(parts)


# ---------- Dispatcher ----------


def dispatch(name: str, args: dict[str, Any], sb: Sandbox) -> str:
    fns: dict[str, Callable[..., str]] = {
        "list_dir": _list_dir,
        "view_file": _view_file,
        "grep": _grep,
        "write_file": _write_file,
        "str_replace": _str_replace,
        "run_shell": _run_shell,
    }
    fn = fns.get(name)
    if fn is None:
        return f"ERROR: unknown tool '{name}'."
    try:
        return fn(sb, **args)
    except TypeError as e:
        return f"ERROR: bad arguments for {name}: {e}"
    except Exception as e:  # pragma: no cover
        return f"ERROR: {type(e).__name__}: {e}"
