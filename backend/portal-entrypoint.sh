#!/bin/sh
# Option A: a virtual screen with the portal window, shared through noVNC (http://localhost:6080, bound to
# 127.0.0.1 by docker-compose, so only this computer can open it).
set -e
Xvfb :99 -screen 0 1440x900x24 -nolisten tcp &
sleep 1
x11vnc -display :99 -forever -shared -nopw -localhost -quiet &
websockify --web /usr/share/novnc 6080 localhost:5900 &
exec "$@"
