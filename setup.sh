#!/usr/bin/env bash
# One-time local setup: backend deps (uv, Python 3.12), DB migrations, frontend deps. Safe to re-run.
set -euo pipefail
cd "$(dirname "$0")"
command -v uv >/dev/null || { echo "uv is required: https://docs.astral.sh/uv/ (curl -LsSf https://astral.sh/uv/install.sh | sh)"; exit 1; }
command -v npm >/dev/null || { echo "Node.js 20+ with npm is required"; exit 1; }
[ -f .env ] || (umask 077 && cp .env.example .env)
chmod 600 .env                       # holds the provider API key: owner-only
(cd backend && uv sync --frozen --python 3.12 && uv run alembic upgrade head)
(cd frontend && npm ci --no-audit --no-fund)
if ! command -v soffice >/dev/null && [ ! -x /Applications/LibreOffice.app/Contents/MacOS/soffice ]; then
  echo "NOTE: LibreOffice not found. The app runs, but calculations stay disabled until it is installed:"
  echo "      macOS: brew install --cask libreoffice   |   Debian/Ubuntu: sudo apt-get install -y libreoffice-calc"
fi
echo "Setup complete. Start: (cd backend && uv run uvicorn app.main:app --port 8000)  and  (cd frontend && npm run dev)"
