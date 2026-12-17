#!/bin/bash
# Toggle a region recording started through the NCaptura CLI.
state="$HOME/.local/state/ncaptura/recording.json"
if [ -f "$state" ]; then
  ncaptura record stop
else
  ncaptura record start region
fi
