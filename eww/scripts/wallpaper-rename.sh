#!/bin/bash
# Rename a local wallpaper file and keep the selected index consistent.
old="$1"
new="$2"
WP_DIR="$HOME/Pictures/Wallpaper"
STATE="$HOME/.cache/eww-wallpaper-state.json"

fail() {
  notify-send -a Eww "Could not rename wallpaper" "$1" 2>/dev/null || true
  echo "$1" >&2
  exit 1
}

[ -n "$old" ] && [ -f "$old" ] || fail "Current wallpaper file not found"
new="$(printf '%s' "$new" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')"
[ -n "$new" ] || fail "Filename cannot be empty"
# Do not allow path separators or traversal via the filename field.
case "$new" in
  */*|*\\*|"."|"..") fail "Filename cannot contain path separators" ;;
esac

dir=$(dirname -- "$old")
case "$dir" in
  "$WP_DIR") tab="local" ;;
  *) fail "Only local wallpapers can be renamed" ;;
esac

# Preserve the original extension when the user types only a basename.
case "$new" in
  *.*) ;;
  *) new="$new.${old##*.}" ;;
esac
case "${new,,}" in
  *.jpg|*.jpeg|*.png|*.webp) ;;
  *) fail "Only jpg/jpeg/png/webp are supported" ;;
esac

newpath="$dir/$new"
[ "$newpath" = "$old" ] && exit 0
[ -e "$newpath" ] && fail "A file with that name already exists"

mv -- "$old" "$newpath" || fail "Rename failed"

mkdir -p "$HOME/.cache"
[ -f "$STATE" ] || echo '{"tab":"local","local":0,"wallhaven":0}' > "$STATE"
mapfile -t arr < <(find "$dir" -maxdepth 1 -type f \
  \( -iname '*.jpg' -o -iname '*.jpeg' -o -iname '*.png' -o -iname '*.webp' \) 2>/dev/null | sort)
newidx=0
for i in "${!arr[@]}"; do
  if [ "${arr[$i]}" = "$newpath" ]; then newidx="$i"; break; fi
done
jq --arg t "$tab" --argjson n "$newidx" '.[$t] = $n' "$STATE" > "$STATE.tmp" && mv "$STATE.tmp" "$STATE"
