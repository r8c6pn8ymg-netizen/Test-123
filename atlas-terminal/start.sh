#!/usr/bin/env bash
# Atlas Terminal – Start für macOS und Linux.
# Legt beim ersten Mal eine virtuelle Umgebung (.venv) an, installiert die
# Abhängigkeiten, startet die App und öffnet http://localhost:8000 im Browser.
set -euo pipefail
cd "$(dirname "$0")"

PY=""
for cand in python3.13 python3.12 python3.14 python3.11 python3.10 python3 python; do
  if command -v "$cand" >/dev/null 2>&1; then
    if "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
      PY="$cand"; break
    fi
  fi
done
if [ -z "$PY" ]; then
  echo "FEHLER: Python 3.10 oder neuer wurde nicht gefunden. Bitte von https://www.python.org installieren."
  exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "[Atlas] Lege virtuelle Umgebung an ($($PY --version)) ..."
  "$PY" -m venv .venv
fi
VPY=".venv/bin/python"

STAMP=".venv/.atlas-installed"
WANT="$(cat requirements.txt requirements-torch.txt | "$VPY" -c 'import sys,hashlib;print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())')"
if [ ! -f "$STAMP" ] || [ "$(cat "$STAMP")" != "$WANT" ]; then
  echo "[Atlas] Installiere Abhängigkeiten (einmalig, einige Minuten) ..."
  "$VPY" -m pip install --upgrade pip >/dev/null
  if [ "$(uname -s)" = "Darwin" ]; then
    "$VPY" -m pip install -r requirements-torch.txt
  else
    "$VPY" -m pip install -r requirements-torch.txt --index-url https://download.pytorch.org/whl/cpu
  fi
  "$VPY" -m pip install -r requirements.txt
  echo "$WANT" > "$STAMP"
fi

echo "[Atlas] Starte Atlas Terminal auf http://localhost:8000 (Beenden mit Strg+C) ..."
exec "$VPY" run.py "$@"
