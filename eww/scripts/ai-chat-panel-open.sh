#!/bin/bash
# Open lifecycle for the Eww panel AI chat: if a user message is waiting,
# pull the server-side DSH result instead of sending a new prompt.
export PATH="$HOME/.local/bin:$PATH"
DIR="$(cd "$(dirname "$0")" && pwd)"
LOG="$HOME/.cache/eww-ai.log"
[ -f "$LOG" ] || exit 0
last=$(tail -n 1 "$LOG" 2>/dev/null | jq -r '.role // empty' 2>/dev/null)
[ "$last" = "user" ] || exit 0
raw=$(timeout 10s python3 "$DIR/dsh_bridge.py" pull 2>/dev/null) || exit 0
[ -n "$raw" ] || exit 0
reasoning=$(printf '%s' "$raw" | jq -r '.reasoning // empty')
text=$(printf '%s' "$raw" | jq -r '.text // empty')
kind=$(printf '%s' "$raw" | jq -r '.reason.kind // empty')
[ -z "$text" ] && text="Task cancelled."
if [ -n "$reasoning" ] && [ "$reasoning" != "null" ]; then
  jq -cn --arg r "$reasoning" --arg t "$(date +%s)" --arg h "$(date +%H:%M)" --arg m "$kind" '
    ($r | length) as $n |
    {role:"thinking",text:$r,ts:($t|tonumber),time:$h,model:$m,
     width:(if (24 + $n*6) > 300 then 300 elif (24 + $n*6) < 70 then 70 else (24 + $n*6) end)}' >> "$LOG"
fi
jq -cn --arg r "$text" --arg t "$(date +%s)" --arg h "$(date +%H:%M)" --arg m "standard" '
  ($r | length) as $n |
  {role:"ai",text:$r,ts:($t|tonumber),time:$h,model:$m,
   width:(if (24 + $n*6) > 300 then 300 elif (24 + $n*6) < 70 then 70 else (24 + $n*6) end)}' >> "$LOG"
