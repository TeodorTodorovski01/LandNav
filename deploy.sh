#!/bin/sh
# Copy code to the Pi and restart its service. DEM tiles are copied; osm.sqlite is not (the Pi refreshes it with "Map update"); output/, maps/ and .venv stay put.
set -e
cd "$(dirname "$0")"
rsync -a --exclude .venv --exclude output --exclude __pycache__ --exclude '*.pbf' --exclude .git --exclude maps --exclude 'osm*.sqlite' ./ pivpn:LandNav/
ssh pivpn 'systemctl --user restart landnav && systemctl --user is-active landnav'
