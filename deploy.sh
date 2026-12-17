#!/bin/sh
# Copy code to the Pi and restart its service. Data (osm.sqlite, dem/) is copied too; output/ and .venv stay put.
set -e
cd "$(dirname "$0")"
rsync -a --exclude .venv --exclude output --exclude __pycache__ --exclude '*.pbf' --exclude .git ./ pivpn:LandNav/
ssh pivpn 'systemctl --user restart landnav && systemctl --user is-active landnav'
