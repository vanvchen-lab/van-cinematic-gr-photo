#!/bin/sh
# One-click setup: creates .venv and installs everything (see setup_env.py).
set -eu
cd "$(dirname "$0")"
exec "${PYTHON:-python3}" setup_env.py "$@"
