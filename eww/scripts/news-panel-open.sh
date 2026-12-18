#!/bin/bash
export PATH="$HOME/.local/bin:$PATH"
~/.config/eww/scripts/panel-control.sh open >/dev/null 2>&1 || true
timeout 2 eww --config "$HOME/.config/eww" update current-page=news >/dev/null 2>&1 || true
