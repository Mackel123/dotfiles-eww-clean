#!/bin/bash
CURFILE="$HOME/.config/eww/ai-current"; current=$(cat "$CURFILE" 2>/dev/null)
mapfile -t ids < <(~/.config/eww/scripts/ai-models.sh | jq -r '.list[].id')
[ ${#ids[@]} -eq 0 ] && exit 0
next=""; for i in "${!ids[@]}"; do if [ "${ids[$i]}" = "$current" ]; then next="${ids[$(( (i + 1) % ${#ids[@]} ))]}"; break; fi; done
[ -z "$next" ] && next="${ids[0]}"; echo -n "$next" > "$CURFILE"
