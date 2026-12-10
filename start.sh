#!/usr/bin/env bash
# Opens the fantasy report control page in your browser. Press Ctrl+C to stop it.
# Any options are passed along, e.g. ./start.sh --port 8800
cd "$(dirname "$0")" || exit 1
exec python -m fantasy_report app "$@"
