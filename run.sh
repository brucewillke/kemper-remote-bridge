#!/bin/sh
# Start the Kemper Remote -> MIDI bridge. Ctrl-C to stop.
# usage: ./run.sh REMOTE_IP
[ -n "$1" ] || { echo "usage: $0 REMOTE_IP   (the Remote's address on your network)"; exit 1; }
cd "$(dirname "$0")" && exec ./.venv/bin/python bridge.py "$1" --log bridge.log
