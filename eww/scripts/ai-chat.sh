#!/bin/bash
LOG="$HOME/.cache/eww-ai.log"; mkdir -p "$(dirname "$LOG")"; touch "$LOG"
QUEUE="$HOME/.cache/eww-ai-queue.jsonl"
QUEUE_LOCK="$HOME/.cache/eww-ai-queue.lock"
DIR="$(cd "$(dirname "$0")" && pwd)"
case "${1:-}" in
  read)
    tail -n 20 "$LOG" | jq -R -s 'split("\n") | map(select(. != "") | fromjson?)' | python3 "$DIR/ai-chat-wrap.py"
    ;;
  clear)
    : > "$LOG"
    : > "$QUEUE"
    "$DIR/dsh_approval.sh" clear
    python3 "$DIR/dsh_bridge.py" clear >/dev/null 2>&1 || true
    ;;
  send)
    msg="$2"; [ -z "$msg" ] && exit 0
    mkdir -p "$HOME/.cache"
    exec 8>"$QUEUE_LOCK"
    flock -x 8

    # Sending the same message twice while the previous one is still pending
    # was creating multiple concurrent DSH workers. Collapse that duplicate.
    last_role=$(tail -n 1 "$LOG" 2>/dev/null | jq -r '.role // empty' 2>/dev/null)
    last_text=$(tail -n 1 "$LOG" 2>/dev/null | jq -r '.text // empty' 2>/dev/null)
    queued_dupe=$(jq -s --arg m "$msg" 'any(.[]; .text == $m)' "$QUEUE" 2>/dev/null || echo false)
    if [ "$queued_dupe" = "true" ] || { [ "$last_role" = "user" ] && [ "$last_text" = "$msg" ]; }; then
      flock -u 8
      exit 0
    fi

    jq -cn --arg u "$msg" --arg t "$(date +%s)" --arg h "$(date +%H:%M)" '
      ($u | length) as $n |
      {role:"user",text:$u,ts:($t|tonumber),time:$h,
       width:(if (24 + $n*6) > 300 then 300 elif (24 + $n*6) < 70 then 70 else (24 + $n*6) end)}' >> "$LOG"
    jq -cn --arg text "$msg" '{text:$text}' >> "$QUEUE"
    flock -u 8

    if ! pgrep -f '^python3 .*dsh_approvals.py$' >/dev/null 2>&1; then
      setsid -f python3 "$DIR/dsh_approvals.py" >/dev/null 2>&1 &
    fi
    nohup "$DIR/ai-chat-worker.sh" >/dev/null 2>&1 &
    ;;
esac
