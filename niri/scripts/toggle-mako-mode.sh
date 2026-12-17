#!/bin/bash
# Toggles Do Not Disturb mode in Mako

if makoctl mode 2>/dev/null | grep -q do-not-disturb; then
  makoctl mode -r do-not-disturb && notify-send "DND OFF"
else
  makoctl mode -a do-not-disturb && notify-send "DND ON"
fi
