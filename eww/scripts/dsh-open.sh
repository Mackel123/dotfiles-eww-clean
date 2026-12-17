#!/bin/bash
# Jump to the running DeepSeek Harness Web UI (Vimma); otherwise open its URL.
id=$(niri msg -j windows 2>/dev/null | jq -r '.[] | select((.app_id // "") | test("vimma"; "i")) | .id' | head -1)
if [ -n "$id" ]; then
  niri msg action focus-window --id "$id" >/dev/null 2>&1
else
  setsid -f xdg-open "http://127.0.0.1:3080/" >/dev/null 2>&1
fi
