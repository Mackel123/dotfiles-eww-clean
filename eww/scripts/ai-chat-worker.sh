#!/bin/bash
LOG="$HOME/.cache/eww-ai.log"
QUEUE="$HOME/.cache/eww-ai-queue.jsonl"
QUEUE_LOCK="$HOME/.cache/eww-ai-queue.lock"
WORKER_LOCK="$HOME/.cache/eww-ai-worker.lock"
DIR="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$HOME/.cache"

# Only one worker may talk to DSH at a time. Extra sends simply stay queued.
exec 9>"$WORKER_LOCK"
flock -n 9 || exit 0

while :; do
  entry=""
  exec 8>"$QUEUE_LOCK"
  flock -x 8
  if [ -s "$QUEUE" ]; then
    entry=$(head -n 1 "$QUEUE")
    tmp=$(mktemp "${QUEUE}.XXXXXX")
    tail -n +2 "$QUEUE" > "$tmp" && mv -f "$tmp" "$QUEUE"
  fi
  flock -u 8
  [ -z "$entry" ] && break

  msg=$(printf '%s' "$entry" | jq -r '.text // empty' 2>/dev/null)
  [ -z "$msg" ] && continue
  mode=$(cat "$HOME/.cache/eww-dsh-mode" 2>/dev/null)
  case "$mode" in standard|cordis) ;; *) mode="standard" ;; esac

  raw=$(printf '%s' "$msg" | python3 "$DIR/dsh_bridge.py" send --mode "$mode" --timeout 600 2>/tmp/eww-dsh-chat.err)
  rc=$?
  if [ $rc -ne 0 ] || [ -z "$raw" ]; then
    err=$(tail -n 3 /tmp/eww-dsh-chat.err 2>/dev/null | tr '\n' ' ')
    jq -cn --arg r "DSH request failed: ${err:-not running or no response}" --arg t "$(date +%s)" --arg h "$(date +%H:%M)" '
      ($r | length) as $n |
      {role:"ai",text:$r,ts:($t|tonumber),time:$h,model:"dsh-error",
       width:(if (24 + $n*6) > 300 then 300 elif (24 + $n*6) < 70 then 70 else (24 + $n*6) end)}' >> "$LOG"
    continue
  fi
  reasoning=$(printf '%s' "$raw" | jq -r '.reasoning // empty' 2>/dev/null)
  text=$(printf '%s' "$raw" | jq -r '.text // empty' 2>/dev/null)
  [ -z "$text" ] && text="(empty DSH reply)"
  if [ -n "$reasoning" ] && [ "$reasoning" != "null" ]; then
    jq -cn --arg r "$reasoning" --arg t "$(date +%s)" --arg h "$(date +%H:%M)" --arg m "$mode" '
      ($r | length) as $n |
      {role:"thinking",text:$r,ts:($t|tonumber),time:$h,model:$m,
       width:(if (24 + $n*6) > 300 then 300 elif (24 + $n*6) < 70 then 70 else (24 + $n*6) end)}' >> "$LOG"
  fi
  jq -cn --arg r "$text" --arg t "$(date +%s)" --arg h "$(date +%H:%M)" --arg m "$mode" '
    ($r | length) as $n |
    {role:"ai",text:$r,ts:($t|tonumber),time:$h,model:$m,
     width:(if (24 + $n*6) > 300 then 300 elif (24 + $n*6) < 70 then 70 else (24 + $n*6) end)}' >> "$LOG"
done
