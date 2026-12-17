#!/bin/bash
case "$1" in
  wifi-toggle) nmcli radio wifi toggle ;;
  dnd-toggle) ~/.config/eww/scripts/dnd.sh toggle ;;
  mihomo-toggle) if systemctl is-active --quiet mihomo; then systemctl stop mihomo; else systemctl start mihomo; fi ;;
esac
