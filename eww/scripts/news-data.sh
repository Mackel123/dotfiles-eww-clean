#!/bin/bash
f="$HOME/.cache/eww-news.json"
if [ -s "$f" ]; then
  cat "$f"
else
  echo '{"updated":0,"updated_display":"","items":[],"category_counts":{},"labels":{}}'
fi
