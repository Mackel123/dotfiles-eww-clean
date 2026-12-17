#!/bin/bash
source "$HOME/.config/eww/secrets.conf" 2>/dev/null

CONF="$HOME/.config/eww/ai.conf"
CURRENT_FILE="$HOME/.config/eww/ai-current"
current=$(cat "$CURRENT_FILE" 2>/dev/null || echo "")
available=()
ollama_models=""
if command -v ollama >/dev/null 2>&1; then
  ollama_models=$(timeout 3 ollama list 2>/dev/null || true)
fi

valid_key() {
  local key="${!1}"
  [ -n "$key" ] || return 1
  case "$key" in
    *"你的"*|*"your"*|*"YOUR"*|*"placeholder"*|*"PLACEHOLDER"*) return 1 ;;
  esac
  return 0
}

while IFS='|' read -r id name backend model keyvar; do
  [ -z "$id" ] && continue
  [[ "$id" == \#* ]] && continue
  case "$backend" in
    gemini)
      if valid_key "$keyvar" && [[ "${!keyvar}" == AIza* ]]; then
        available+=("$id|$name|$backend")
      fi
      ;;
    deepseek)
      if valid_key "$keyvar" && [[ "${!keyvar}" == sk-* ]]; then
        available+=("$id|$name|$backend")
      fi
      ;;
    ollama)
      if printf '%s\n' "$ollama_models" | awk 'NR>1 {print $1}' | grep -qx "$model"; then
        available+=("$id|$name|$backend")
      fi
      ;;
  esac
done < "$CONF"

if ! printf '%s\n' "${available[@]}" | grep -q "^$current|"; then
  current=$(printf '%s\n' "${available[@]}" | head -1 | cut -d'|' -f1)
  if [ -n "$current" ]; then echo -n "$current" > "$CURRENT_FILE"; fi
fi

backend=$(printf '%s\n' "${available[@]}" | awk -F'|' -v c="$current" '$1 == c {print $3; exit}')

jq -cn --arg cur "$current" --arg back "$backend" \
  --argjson list "$(printf '%s\n' "${available[@]}" | jq -R -s 'split("\n") | map(select(. != "") | (split("|") | {id: .[0], name: .[1], backend: .[2]}))')" \
  '{current: $cur, backend: $back, list: $list}'
