#!/bin/bash
export PATH="$HOME/.local/bin:$PATH"
# Status/toggle helper for the Waybar Eww-panel button.
# All state changes go through the single-flight panel controller.
exec ~/.config/eww/scripts/panel-control.sh "${1:-status}"
