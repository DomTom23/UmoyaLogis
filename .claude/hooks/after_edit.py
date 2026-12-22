#!/usr/bin/env python3
"""Hook PostToolUse (Edit/Write): szybka kontrola po zmianie pliku - składnia .py albo typy TypeScript (web/src/*.ts, *.tsx).
Błąd wraca do Claude (kod 2), zanim zacznie dalej."""
import json
import os
import py_compile
import subprocess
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

norm = path.replace("\\", "/")
if "/web/src/" in norm and norm.endswith((".ts", ".tsx")):
    web = norm.split("/web/src/")[0] + "/web"
    tsc = os.path.join(web, "node_modules", ".bin", "tsc" + (".cmd" if os.name == "nt" else ""))
    if os.path.exists(tsc):       # bez node_modules (npm ci) kontrola typów jest pomijana
        try:
            res = subprocess.run([tsc, "--noEmit", "-p", web], capture_output=True, text=True, timeout=90)
        except subprocess.TimeoutExpired:
            sys.exit(0)
        if res.returncode != 0:
            print("Bledy typow TypeScript (cd web && npx tsc --noEmit):\n" + (res.stdout + res.stderr)[-3000:], file=sys.stderr)
            sys.exit(2)
