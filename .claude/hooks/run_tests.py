#!/usr/bin/env python3
"""Hook Stop: gdy w repozytorium sa niezatwierdzone zmiany w kodzie .py, na koniec tury uruchamia testy.
Blad testow wraca do Claude (kod 2), zeby naprawil, zanim uzna zadanie za skonczone."""
import json
import subprocess
import sys

try:
    data = json.load(sys.stdin)
except ValueError:
    data = {}
if data.get("stop_hook_active"):          # nie zapetlaj: po jednej poprawce pozwol zakonczyc
    sys.exit(0)
changed = subprocess.run(["git", "status", "--porcelain", "--", "*.py"], capture_output=True, text=True).stdout.strip()
if not changed:
    sys.exit(0)
try:
    res = subprocess.run([sys.executable, "-m", "pytest", "tests", "-q", "-x", "--no-header"], capture_output=True, text=True,
                         timeout=170)
except subprocess.TimeoutExpired:
    print("Testy nie skonczyly sie w 170 s - sprawdz recznie: python -m pytest tests -q", file=sys.stderr)
    sys.exit(0)
if res.returncode != 0:
    print("Testy NIE przechodza (python -m pytest tests -q -x):\n" + (res.stdout + res.stderr)[-3500:], file=sys.stderr)
    sys.exit(2)
