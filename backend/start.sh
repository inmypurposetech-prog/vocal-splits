#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/backend"
if [[ ! -d .venv ]]; then
  python3 -m venv .venv
  source .venv/bin/activate
  pip install --upgrade pip
  pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
  pip install -r requirements.txt
else
  source .venv/bin/activate
fi
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
