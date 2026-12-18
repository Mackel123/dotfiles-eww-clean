#!/bin/bash
f="$HOME/.cache/eww-news-selected.json"
if [ -s "$f" ]; then
  cat "$f"
else
  echo '{}'
fi
