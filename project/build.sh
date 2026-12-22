#!/bin/sh
# Linux x86_64, Python 3.10-3.14. Использует ./wheels, если есть (без интернета), иначе PyPI.
set -e
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || python3 -m venv .venv
if [ -d wheels ]; then
    .venv/bin/python -m pip install -q --no-index --find-links wheels -r requirements.txt
else
    .venv/bin/python -m pip install -q -r requirements.txt
fi
.venv/bin/python build.py "$@"
