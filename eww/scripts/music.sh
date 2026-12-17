#!/bin/bash
source "$HOME/.config/eww/secrets.conf" 2>/dev/null
CACHE_DIR="$HOME/.cache/eww-music"
mkdir -p "$CACHE_DIR"

title=$(playerctl metadata title 2>/dev/null)
[ -z "$title" ] && title="Not playing"
artist=$(playerctl metadata artist 2>/dev/null)
[ -z "$artist" ] && artist="—"
album=$(playerctl metadata album 2>/dev/null)
[ -z "$album" ] && album="—"
state=$(playerctl status 2>/dev/null)
[ -z "$state" ] && state="Stopped"

player=$(playerctl metadata --format '{{playerName}}' 2>/dev/null | head -1)
player="${player%%.instance*}"
[ -z "$player" ] && player="Unknown"
player_icon=""
case "${player,,}" in
  musicfox) player_icon="$HOME/.local/share/icons/hicolor/512x512/apps/musicfox.png" ;;
  mpd) player_icon="/usr/share/icons/hicolor/scalable/apps/mpd.svg" ;;
  spotify*) player_icon="/usr/share/icons/hicolor/256x256/apps/spotify-launcher.png" ;;
  folia*|folia-major*) player_icon="/usr/share/pixmaps/folia-major.png" ;;
  fooyin*) player_icon="/usr/share/icons/hicolor/512x512/apps/org.fooyin.fooyin.png" ;;
  sonora*) player_icon="/usr/share/icons/hicolor/512x512/apps/sonora.png" ;;
  firefox) player_icon="/usr/share/icons/hicolor/256x256/apps/firefox.png" ;;
  chromium*|chrome*|google-chrome*) player_icon="/usr/share/icons/hicolor/256x256/apps/google-chrome.png" ;;
esac
[ -n "$player_icon" ] && [ ! -f "$player_icon" ] && player_icon=""

position=$(playerctl position 2>/dev/null || echo 0)
length=$(playerctl metadata mpris:length 2>/dev/null || echo 0)
progress=$(awk -v p="$position" -v l="$length" 'BEGIN { if (l+0 > 0) { v=(p+0)*1000000/(l+0)*100; if (v<0) v=0; if (v>100) v=100; printf "%.2f", v } else print "0" }')

device=""
sink=$(pactl get-default-sink 2>/dev/null || true)
if [ -n "$sink" ]; then
  device=$(pactl list sinks 2>/dev/null | awk -v s="Name: $sink" 'index($0,s){f=1;next} f && /Description:/ {sub(/^.*Description:[[:space:]]*/,""); print; exit}')
fi
[ -z "$device" ] && device="Audio"

art_url=$(playerctl metadata mpris:artUrl 2>/dev/null)
art_src=""
case "$art_url" in
  file://*)
    path="${art_url#file://}"
    path=$(printf '%b' "${path//%/\\x}")
    [ -f "$path" ] && art_src="$path"
    ;;
  http://*|https://*)
    remote_key=$(printf '%s' "$art_url" | md5sum | cut -d' ' -f1)
    art_src="$CACHE_DIR/remote-$remote_key.img"
    if [ ! -s "$art_src" ]; then
      curl -sL --max-time 15 -o "$art_src" "$art_url" 2>/dev/null || true
    fi
    [ -s "$art_src" ] || art_src=""
    ;;
esac

art_time=""
[ -n "$art_src" ] && art_time=$(stat -c '%Y' "$art_src" 2>/dev/null)
key=$(printf '%s|%s' "$art_url" "$art_time" | md5sum | cut -d' ' -f1)
art_cache="$CACHE_DIR/art-$key.jpg"
palette_cache="$CACHE_DIR/palette-$key.json"

if [ -n "$art_src" ] && [ -f "$art_src" ] && command -v magick >/dev/null 2>&1; then
  if [ ! -s "$art_cache" ]; then
    magick "${art_src}[0]" -thumbnail '256x256^' -gravity center -extent 256x256 -quality 88 "$art_cache" 2>/dev/null || true
  fi
  [ -s "$art_cache" ] || art_cache=""
else
  art_cache=""
fi

art_bg=""
if [ -n "$art_cache" ] && [ -s "$art_cache" ]; then
  if [ ! -s "$palette_cache" ]; then
    python3 "$HOME/.config/eww/scripts/music_palette.py" "$art_cache" > "$palette_cache.tmp" 2>/dev/null \
      && mv "$palette_cache.tmp" "$palette_cache"
  fi
  art_bg="$CACHE_DIR/bg2-$key.jpg"
  if [ ! -s "$art_bg" ] && command -v magick >/dev/null 2>&1; then
    magick "$art_cache" -resize '840x420^' -gravity center -extent 840x420 -modulate 45,75,100 -quality 88 "$art_bg" 2>/dev/null || true
  fi
  [ -s "$art_bg" ] || art_bg=""
fi

if [ -s "$palette_cache" ]; then
  colors=$(cat "$palette_cache")
else
  colors='{"c1":"#f5a97f","c2":"#cba6f7","c1d":"#3b302c","c2d":"#332d3c","on_gradient":"#17181c"}'
fi

jq -cn --arg t "$title" --arg a "$artist" --arg al "$album" --arg s "$state" \
  --arg art "$art_cache" --arg bg "$art_bg" --arg device "$device" \
  --arg player "$player" --arg player_icon "$player_icon" \
  --arg progress "$progress" --argjson colors "$colors" \
  '{title:$t, artist:$a, album:$al, state:$s, art:$art, art_bg:$bg, device:$device,
    player:$player, player_icon:$player_icon, progress:($progress|tonumber)}
   + $colors'
