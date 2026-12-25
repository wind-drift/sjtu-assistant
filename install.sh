#!/bin/sh
set -eu
cd "$(dirname "$0")"
chmod +x sjtu
if command -v uv >/dev/null 2>&1; then
    exec uv run --no-project --python 3.12 python -X utf8 -B setup.py --uv "$@"
fi
if command -v python3.12 >/dev/null 2>&1; then
    exec python3.12 -X utf8 -B setup.py "$@"
fi
echo "Install Python 3.12 and python3.12-venv, or install uv." >&2
exit 1
