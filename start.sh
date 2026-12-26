#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

if [ ! -d .venv ]; then
  if command -v uv >/dev/null 2>&1; then
    uv venv --python "${MIAL_PYTHON:-3.12}" --seed .venv
  else
    python3 -m venv .venv
  fi
fi

# shellcheck disable=SC1091
source .venv/bin/activate

DEPS_HASH="$(python -c "import hashlib; print(hashlib.sha256(open('requirements.txt','rb').read()).hexdigest())")"
if [ ! -f .venv/.deps_ok ] || [ "$(cat .venv/.deps_ok)" != "$DEPS_HASH" ]; then
  echo "A instalar dependências…"
  python -m pip install --upgrade pip >/dev/null
  python -m pip install -r requirements.txt
  echo "$DEPS_HASH" > .venv/.deps_ok
fi

exec python app.py "$@"
