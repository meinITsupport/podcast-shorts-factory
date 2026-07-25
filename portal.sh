#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo "Bitte zuerst bash install.sh ausführen."
  exit 1
fi
exec .venv/bin/python portal.py "$@"
