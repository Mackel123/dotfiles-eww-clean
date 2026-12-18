#!/bin/bash
scope="${1:-all}"
DISMISSED="$HOME/.cache/eww-notif-dismissed.json"
mkdir -p "$HOME/.cache"
[ -f "$DISMISSED" ] || echo '{}' > "$DISMISSED"
jq -e 'type == "object"' "$DISMISSED" >/dev/null 2>&1 || echo '{}' > "$DISMISSED"

data=$("$HOME/.config/eww/scripts/mako-notifications.sh" --flat 2>/dev/null || echo '{}')
ids=$(jq -r --arg scope "$scope" '
  if $scope == "all" then
    ((.today // []) + (.yesterday // []) + (.older // []))[] | .id
  elif $scope == "today" then
    (.today // [])[] | .id
  elif $scope == "yesterday" then
    (.yesterday // [])[] | .id
  elif $scope == "older" then
    (.older // [])[] | .id
  elif ($scope | contains("|")) then
    ($scope | split("|")) as $parts
    | (.[$parts[0]] // [])[]
    | select((.app // "") == $parts[1])
    | .id
  else empty end
' <<<"$data" 2>/dev/null)

[ -z "$ids" ] && exit 0

now=$(date +%s)
tmp="$DISMISSED.tmp"
cp "$DISMISSED" "$tmp"
while IFS= read -r id; do
  [ -z "$id" ] && continue
  if jq --arg id "$id" --argjson now "$now" '.[$id] = $now' "$tmp" > "$tmp.next" 2>/dev/null; then
    mv "$tmp.next" "$tmp"
  fi
done <<<"$ids"
mv "$tmp" "$DISMISSED"

current=$(makoctl list -j 2>/dev/null || echo '[]')
if [ "$scope" = "all" ]; then
  makoctl dismiss --all >/dev/null 2>&1 || true
else
  while IFS= read -r id; do
    [ -z "$id" ] && continue
    if jq -e --arg id "$id" 'any(.[]?; (.id | tostring) == $id)' <<<"$current" >/dev/null 2>&1; then
      makoctl dismiss -n "$id" >/dev/null 2>&1 || true
    fi
  done <<<"$ids"
fi
