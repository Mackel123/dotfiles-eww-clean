#!/usr/bin/env bash

cliphist list | rofi -dmenu -p "Clipboard" -theme ~/.config/rofi/theme/greenclip.rasi | cliphist decode | wl-copy
