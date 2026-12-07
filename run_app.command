#!/bin/bash
# macOS / Linux launcher for image_sorter_app.py (the GUI app)
# Activates the venv if present, then launches the GUI.

set -e
cd "$(dirname "$0")"

if [ -f ".venv/bin/activate" ]; then
    # shellcheck disable=SC1091
    source ".venv/bin/activate"
fi

# Prefer python3, fall back to python if necessary.
if command -v python3 >/dev/null 2>&1; then
    PY=python3
else
    PY=python
fi

exec "$PY" image_sorter_app.py "$@"
