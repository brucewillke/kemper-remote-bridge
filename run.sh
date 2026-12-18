#!/bin/sh
# Start the Kemper Remote -> MIDI bridge. Ctrl-C to stop.
# usage: ./run.sh [REMOTE_IP]   (without an address it finds the Remote itself)
cd "$(dirname "$0")" && exec ./.venv/bin/python bridge.py "$@"
