#!/usr/bin/env python3
"""Persist Claude Code's structured status-line stdin payload for Conky.

Claude Code allows a single statusLine command. To keep an existing one
(e.g. claude-hud), put its command in `statusline-next` next to this script:
the payload is forwarded to it and its output becomes the status line.
"""
from __future__ import annotations
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
target_dir = config_home / "conky" / "conky-ai-usage"
target = target_dir / "claude-status.json"
next_file = target_dir / "statusline-next"

raw = sys.stdin.read()
status = 0

try:
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise ValueError("Expected a JSON object from Claude Code status-line stdin")
    target_dir.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".claude-status-", dir=target_dir)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(payload, handle)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp_name, target)
except Exception as exc:
    print(f"Claude status bridge: {exc}", file=sys.stderr)
    status = 1

# Forward even if saving failed, so the visible status line never disappears.
try:
    next_cmd = next_file.read_text(encoding="utf-8").strip()
except OSError:
    next_cmd = ""
if next_cmd:
    try:
        done = subprocess.run(next_cmd, shell=True, input=raw, text=True,
                              capture_output=True, timeout=10)
        sys.stdout.write(done.stdout)
        sys.stderr.write(done.stderr)
        status = status or done.returncode
    except subprocess.TimeoutExpired:
        print("Claude status bridge: statusline-next timed out", file=sys.stderr)
        status = 1

raise SystemExit(status)
