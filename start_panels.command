#!/bin/zsh
# Double-click to start on a Mac. The first start installs the Python packages.
cd "$(dirname "$0")" || exit 1
if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv || exit 1
fi
if ! .venv/bin/python -c "import hid, Quartz" 2>/dev/null; then
  .venv/bin/pip install hidapi pyobjc-framework-Quartz || { echo "Setup failed."; exit 1; }
fi
exec .venv/bin/python run_panels.py "$@"
