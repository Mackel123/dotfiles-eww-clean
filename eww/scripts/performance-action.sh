#!/bin/bash
# Change the system power profile from the control center.
case "${1:-}" in
  performance|balanced|power-saver)
    powerprofilesctl set "$1"
    ;;
  *)
    exit 2
    ;;
esac
