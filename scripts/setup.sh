#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if ! command -v python3 >/dev/null 2>&1; then
    echo "Error: Python 3 is required." >&2
    exit 1
fi

python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt

if [[ ! -f .env ]]; then
    install -m 0600 .env.example .env
fi
python scripts/ensure_secret.py

echo
echo "Environment prepared. Set the initial administrator password with:"
echo "  .venv/bin/python scripts/set_admin_password.py"
echo "Then load .env before running: set -a; source .env; set +a"
