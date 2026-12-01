#!/usr/bin/env python3
"""Hook PreToolUse (Edit/Write): blokuje edycje plikow z danymi i sekretami (baza SQLite, cache geokodera, kopie, .env)."""
import json
import re
import sys

try:
    path = (json.load(sys.stdin).get("tool_input") or {}).get("file_path", "").replace("\\", "/")
except ValueError:
    sys.exit(0)
BLOCKED = (r"\.db(-wal|-shm|-journal)?$", r"(^|/)data/[^/]+\.json$", r"(^|/)backups/", r"(^|/)\.env$", r"geocache[^/]*\.json$")
if any(re.search(p, path) for p in BLOCKED):
    print(f"Zablokowano edycje {path}: to plik z danymi lub sekretami (baza, cache, kopie zapasowe, .env). "
          "Zmien dane przez aplikacje albo poproscic uzytkownika.", file=sys.stderr)
    sys.exit(2)
