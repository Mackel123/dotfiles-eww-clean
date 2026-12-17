#!/usr/bin/env bash
# Detached Wallhaven download/set worker with progress reporting.
source "$HOME/.config/eww/secrets.conf" 2>/dev/null
WP_DIR="$HOME/Pictures/Wallpaper"
PROGRESS="$HOME/.cache/eww-wallpaper-download.json"
mkdir -p "$WP_DIR"

write_progress() {
  local active="$1" fraction="$2" percent="$3" status="$4" error="$5" dest="$6" action="$7" name="$8"
  jq -cn --argjson active "$active" --argjson fraction "$fraction" --argjson percent "$percent" \
    --arg status "$status" --arg error "$error" --arg dest "$dest" --arg action "$action" --arg name "$name" \
    '{active:$active, fraction:$fraction, percent:$percent, status:$status, error:$error, dest:$dest, action:$action, name:$name}' \
    > "$PROGRESS.tmp" 2>/dev/null && mv -f "$PROGRESS.tmp" "$PROGRESS"
}

apply_wallpaper() {
  local src="$1"
  local qp="$HOME/.config/quickshell/quickpaper/commands.sh"
  if [ -x "$qp" ]; then
    "$qp" "$src" >/dev/null 2>&1
  else
    "$HOME/.config/eww/scripts/wallpaper.sh" set "$src" >/dev/null 2>&1
  fi
}

download_url() {
  local url="$1" action="$2"
  local base name ext dest tmp total curlpid size rc frac pct
  base="${url%%\?*}"
  name="${base##*/}"
  ext="${name##*.}"
  case "$ext" in jpg|jpeg|png|webp) ;; *) ext="jpg" ;; esac
  dest="$WP_DIR/haven-$(date +%s)-$RANDOM.$ext"
  tmp="$WP_DIR/.download-$$.part"
  rm -f "$tmp" "$PROGRESS.tmp"
  total=$(curl -sIL --max-time 15 "$url" 2>/dev/null | awk 'BEGIN{IGNORECASE=1} /^content-length:/{v=$2} END{gsub("\r","",v); print v+0}')
  write_progress true 0 0 "Downloading" "" "$dest" "$action" "$name"
  curl -L --fail --silent --show-error --output "$tmp" "$url" >/dev/null 2>&1 &
  curlpid=$!
  while kill -0 "$curlpid" 2>/dev/null; do
    size=$(stat -c%s "$tmp" 2>/dev/null || echo 0)
    if [ "${total:-0}" -gt 0 ]; then
      frac=$(awk -v s="$size" -v t="$total" 'BEGIN{r=s/t; if(r>1)r=1; printf "%.4f", r}')
      pct=$(( size * 100 / total ))
      [ "$pct" -gt 100 ] && pct=100
    else
      frac=0; pct=0
    fi
    write_progress true "$frac" "$pct" "Downloading" "" "$dest" "$action" "$name"
    sleep 0.2
  done
  wait "$curlpid"; rc=$?
  if [ "$rc" -ne 0 ] || [ ! -s "$tmp" ]; then
    rm -f "$tmp"
    write_progress false 0 0 "Download failed" "Download failed" "$dest" "$action" "$name"
    exit 1
  fi
  mv -f "$tmp" "$dest"
  if [ "$action" = "download" ]; then
    write_progress true 1 100 "Downloaded" "" "$dest" "$action" "$name"
    sleep 1.5
    rm -f "$PROGRESS"
    exit 0
  fi
  write_progress true 1 100 "Applying wallpaper…" "" "$dest" "$action" "$name"
  if apply_wallpaper "$dest"; then
    rm -f "$PROGRESS"
    exit 0
  else
    write_progress false 1 100 "Failed to set wallpaper" "Failed to set wallpaper" "$dest" "$action" "$name"
    exit 1
  fi
}

case "${1:-}" in
  progress)
    if [ -f "$PROGRESS" ]; then cat "$PROGRESS"; else
      jq -cn '{active:false, fraction:0, percent:0, status:"", error:"", dest:"", action:"", name:""}'
    fi
    ;;
  download)
    url="${2:-}"
    [[ "$url" =~ ^https?:// ]] || { write_progress false 0 0 "Download failed" "Not a remote URL" "" "download" ""; exit 1; }
    download_url "$url" download
    ;;
  set)
    target="${2:-}"
    if [[ "$target" =~ ^https?:// ]]; then
      download_url "$target" set
    else
      rm -f "$PROGRESS"
      apply_wallpaper "$target" || { write_progress false 0 100 "Failed to set wallpaper" "Failed to set wallpaper" "$target" "set" ""; exit 1; }
    fi
    ;;
  *)
    echo "usage: $0 {progress|download|set} [url|path]" >&2
    exit 2
    ;;
esac
