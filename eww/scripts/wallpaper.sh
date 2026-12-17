#!/bin/bash
source "$HOME/.config/eww/secrets.conf" 2>/dev/null

# Eww daemon may not inherit NIRI_SOCKET from niri.
if [ -z "${NIRI_SOCKET:-}" ]; then
  NIRI_SOCKET=$(ls -t "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"/niri.wayland-*.sock 2>/dev/null | head -n1)
fi
[ -n "${NIRI_SOCKET:-}" ] && export NIRI_SOCKET

WP_DIR="$HOME/Pictures/Wallpaper"
STATE="$HOME/.cache/eww-wallpaper-state.json"
CACHE_DIR="$HOME/.cache/eww-wallpapers"
HAVEN_CACHE="$HOME/.cache/eww-wallhaven-list.json"
mkdir -p "$WP_DIR" "$CACHE_DIR"
[ -f "$STATE" ] || echo '{"tab":"local","local":0,"wallhaven":0}' > "$STATE"

ensure_thumb() {
  src="$1"
  hash=$(echo -n "$src" | md5sum | cut -d' ' -f1)
  out="$CACHE_DIR/$hash-panel-wide.jpg"
  if [ ! -f "$out" ]; then
    if [[ "$src" =~ ^https?:// ]]; then
      tmp=$(mktemp --suffix=.jpg)
      curl -sL "$src" -o "$tmp" 2>/dev/null
      magick "$tmp" -auto-orient -resize "640x360" -background "#1e1e2e" -gravity center -extent 640x360 -quality 85 "$out" 2>/dev/null
      rm -f "$tmp"
    else
      magick "${src}[0]" -auto-orient -resize "640x360" -background "#1e1e2e" -gravity center -extent 640x360 -quality 85 "$out" 2>/dev/null
    fi
    [ -f "$out" ] && echo "$out" || echo ""
  else
    echo "$out"
  fi
}

local_list() {
  find "$1" -maxdepth 1 -type f \
    \( -iname '*.jpg' -o -iname '*.jpeg' -o -iname '*.png' -o -iname '*.webp' \) 2>/dev/null | sort
}

haven_list() {
  # A valid cache may be empty, but a 0-byte/invalid file must never be
  # mistaken for a fresh result (that made `current` emit no JSON at all).
  if [ -s "$HAVEN_CACHE" ] && jq -e 'type == "array"' "$HAVEN_CACHE" >/dev/null 2>&1; then
    age=$(( $(date +%s) - $(stat -c %Y "$HAVEN_CACHE") ))
    len=$(jq 'length' "$HAVEN_CACHE" 2>/dev/null)
    case "$len" in ''|*[!0-9]*) len=0 ;; esac
    ttl=1800
    [ "$len" -eq 0 ] && ttl=60
    if [ "$age" -lt "$ttl" ]; then
      cat "$HAVEN_CACHE"
      return
    fi
  fi

  key=$(cat "$HOME/.config/eww/wallhaven.key" 2>/dev/null)
  # 昨日热门 + 4K + 动漫 + 全部纯度；Wallhaven 上的壁纸本身都是静态图。
  url="https://wallhaven.cc/api/v1/search?sorting=toplist&topRange=1d&categories=010&purity=111&atleast=3840x2160"
  [ -n "$key" ] && url="$url&apikey=$key"
  raw=$(mktemp)
  tmp=$(mktemp)
  if curl -fsS --max-time 20 "$url" -o "$raw" 2>/dev/null \
     && jq -e '.data | type == "array"' "$raw" >/dev/null 2>&1 \
     && jq '[.data[] | {path: .path, thumb: .thumbs.large, name: .id}]' "$raw" > "$tmp" 2>/dev/null \
     && jq -e 'type == "array"' "$tmp" >/dev/null 2>&1; then
    mv -f "$tmp" "$HAVEN_CACHE"
    cat "$HAVEN_CACHE"
    rm -f "$raw" "$tmp"
    return
  fi
  rm -f "$raw" "$tmp"

  # Network/API failure: keep an existing valid (possibly stale) result.
  if [ -s "$HAVEN_CACHE" ] && jq -e 'type == "array"' "$HAVEN_CACHE" >/dev/null 2>&1; then
    cat "$HAVEN_CACHE"
    return
  fi
  # Cache the failure as a valid empty result for a short interval instead of
  # leaving a 0-byte file that makes every poll fail.
  printf '[]\n' > "$HAVEN_CACHE"
  printf '[]\n'
}

download() {
  url="$1"
  ext="${url##*.}"; ext="${ext%%\?*}"
  [ -z "$ext" ] || [ ${#ext} -gt 4 ] && ext="jpg"
  dest="$WP_DIR/haven-$(date +%s).$ext"
  curl -sL "$url" -o "$dest" && echo "$dest"
}

case "$1" in
  count)
    tab="$2"
    case "$tab" in
      local) local_list "$WP_DIR" | wc -l | tr -d ' ' ;;
      *) haven_list | jq 'length' 2>/dev/null || echo 0 ;;
    esac
    ;;

  current)
    tab=$(jq -r '.tab // "local"' "$STATE" 2>/dev/null)
    case "$tab" in local|wallhaven) ;; *) tab="local" ;; esac
    idx=$(jq -r --arg t "$tab" '.[$t] // 0' "$STATE" 2>/dev/null)
    case "$idx" in ''|*[!0-9]*) idx=0 ;; esac

    if [ "$tab" = "local" ]; then
      dir="$WP_DIR"
      mapfile -t arr < <(local_list "$dir")
      total=${#arr[@]}
      if [ "$total" -eq 0 ]; then
        jq -cn --arg tab "$tab" --argjson idx "$idx" '{path:"", name:"(No local wallpapers)", thumb:"", total:0, tab:$tab, index:$idx}'
        exit 0
      fi
      idx=$(( (idx % total + total) % total ))
      src="${arr[$idx]}"
      thumb=$(ensure_thumb "$src")
      jq -cn --arg p "$src" --arg n "$(basename "$src")" --arg t "$thumb" --argjson c "$total" --arg tab "$tab" --argjson idx "$idx" \
        '{path:$p, name:$n, thumb:$t, total:$c, tab:$tab, index:$idx}'
    else
      json=$(haven_list)
      total=$(printf '%s' "$json" | jq 'length' 2>/dev/null)
      case "$total" in ''|*[!0-9]*) total=0 ;; esac
      if [ "$total" -eq 0 ]; then
        jq -cn --arg tab "$tab" --argjson idx "$idx" '{path:"", name:"(No Wallhaven results)", thumb:"", total:0, tab:$tab, index:$idx}'
        exit 0
      fi
      idx=$(( (idx % total + total) % total ))
      item=$(echo "$json" | jq --argjson i "$idx" '.[$i]')
      full=$(echo "$item" | jq -r '.path')
      turl=$(echo "$item" | jq -r '.thumb')
      name=$(echo "$item" | jq -r '.name')
      thumb=$(ensure_thumb "$turl")
      jq -cn --arg p "$full" --arg n "$name" --arg t "$thumb" --argjson c "$total" --arg tab "$tab" --argjson idx "$idx" \
        '{path:$p, name:$n, thumb:$t, total:$c, tab:$tab, index:$idx}'
    fi
    ;;

  set)
    src="$2"
    if [[ "$src" =~ ^https?:// ]]; then
      src=$(download "$src") || { echo "Download failed"; exit 1; }
    fi
    [ -f "$src" ] || { echo "File not found: $src"; exit 1; }

    quickpaper="$HOME/.config/quickshell/quickpaper/commands.sh"
    if [ -x "$quickpaper" ]; then
      # Keep awww, Matugen, current_wallpaper and the blurred swaybg in sync.
      "$quickpaper" "$src" >/dev/null 2>&1 &
      echo "ok: $src"
      exit 0
    fi

    # Fallback when QuickPaper is unavailable.
    wall_cache="$HOME/.cache/wallpaper"
    mkdir -p "$wall_cache"
    cp -f "$src" "$wall_cache/current_wallpaper"
    if command -v matugen >/dev/null 2>&1; then
      printf '%s' 'default' > "$HOME/.cache/eww-matugen-mode"
      matugen image "$src" >/dev/null 2>&1 &
    else
      awww img "$src" --transition-type any --transition-duration 0.8 >/dev/null 2>&1 &
    fi
    blurred="$wall_cache/current_wallpaper_blur"
    magick "$src" -blur 20x20 -quality 90 "$blurred"
    pkill -x swaybg 2>/dev/null
    sleep 0.1
    if command -v niri >/dev/null 2>&1; then
      niri msg action spawn -- swaybg -i "$blurred" -m fill >/dev/null 2>&1 ||         setsid -f swaybg -i "$blurred" -m fill >/dev/null 2>&1
    else
      setsid -f swaybg -i "$blurred" -m fill >/dev/null 2>&1
    fi
    echo "ok: $src"
    ;;

  download)
    url="$2"
    [[ "$url" =~ ^https?:// ]] || { echo "Not a remote URL"; exit 1; }
    download "$url"
    ;;

  open)
    xdg-open "$2" >/dev/null 2>&1 &
    ;;

  *)
    echo "用法: $0 {count|current|set|download|open} [args...]" >&2
    exit 1
    ;;
esac
