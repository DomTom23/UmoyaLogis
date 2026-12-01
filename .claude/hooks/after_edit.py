#!/usr/bin/env python3
"""Hook PostToolUse (Edit/Write): po zmianie pliku .py sprawdza jego skladnie (natychmiast, bez uruchamiania testow)."""
import json
import py_compile
import sys

try:
    path = (json.load(sys.stdin).get("tool_input") or {}).get("file_path", "")
except ValueError:
    sys.exit(0)
if path.endswith(".py"):
    try:
        py_compile.compile(path, doraise=True)
    except py_compile.PyCompileError as e:
        print(f"Blad skladni w {path}:\n{e.msg}", file=sys.stderr)
        sys.exit(2)               # kod 2 = komunikat trafia do Claude
