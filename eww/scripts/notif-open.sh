#!/bin/bash
# Resolve a notification from mako history and focus the application window.
# mako history often still has the stored action, but invoking it after expiry
# doesn't reliably reach apps such as Materialgram.  Focus the window through
# Niri as a fallback so clicking a notification always lands in its app.
id="${1:-}"
[ -n "$id" ] || exit 0

# Eww may not inherit NIRI_SOCKET (it is not in the daemon environment), so
# discover the compositor socket ourselves before querying/focusing windows.
if [ -z "${NIRI_SOCKET:-}" ]; then
  NIRI_SOCKET=$(ls "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"/niri.wayland-*.sock 2>/dev/null | head -n1)
fi
[ -n "${NIRI_SOCKET:-}" ] && export NIRI_SOCKET

LOG=/tmp/notif-open.log
data=$(~/.config/eww/scripts/mako-notifications.sh --flat --no-icons 2>/dev/null) || exit 0
item=$(jq -c --argjson id "$id" '[.today[]?, .yesterday[]?, .older[]?] | map(select(.id == $id))[0] // empty' <<<"$data" 2>/dev/null)
[ -n "$item" ] || { printf '%s %s no-item\n' "$(date +%T)" "$id" >>"$LOG"; exit 0; }

action=$(jq -r '.primary_action // ""' <<<"$item")
entry=$(jq -r '.desktop_entry // ""' <<<"$item")
entry_base=${entry%.desktop}
summary=$(jq -r '.summary // ""' <<<"$item")
app=$(jq -r '.app // ""' <<<"$item")
open_path=$(jq -r '.open_path // ""' <<<"$item")

# Thunderbird notifications are produced by the mbox watcher; open the GUI
# wrapper (it pauses the headless service while the GUI owns the profile).
if [ "$entry_base" = "thunderbird" ] || [ "$app" = "THUNDERBIRD" ]; then
  setsid -f "$HOME/.local/bin/thunderbird-gui" >/dev/null 2>&1 &
  printf '%s id=%s thunderbird-gui\n' "$(date +%T)" "$id" >>"$LOG"
  exit 0
fi
# News notifications open the article's left-side preview instead of an app.
if [[ "$app" == NEWS* ]]; then
  cache="$HOME/.cache/eww-news.json"
  if [ -s "$cache" ] && [ -n "$summary" ]; then
    news_id=$(jq -r --arg title "$summary" '
      def norm: gsub("\\s+"; " ") | gsub("^\\s+|\\s+$"; "");
      ([.items[]? | select((.title | norm) == ($title | norm))][0].id)
      // ([.items[]? | select((.title | length) > 8 and (((.title | norm) | contains($title | norm)) or (($title | norm) | contains(.title | norm))))][0].id)
      // empty' "$cache" 2>/dev/null)
    if [ -n "$news_id" ]; then
      y=$(python3 ~/.config/eww/scripts/news-notif-position.py "$id" "$app" 2>/dev/null || true)
      ~/.config/eww/scripts/news-open.sh "$news_id" "$y"
      printf '%s id=%s news-preview=%s y=%s\n' "$(date +%T)" "$id" "$news_id" "$y" >>"$LOG"
    else
      printf '%s id=%s news-miss title=%s\n' "$(date +%T)" "$id" "$summary" >>"$LOG"
    fi
  fi
  exit 0
fi
printf '%s id=%s app=%s entry=%s action=%s\n' "$(date +%T)" "$id" "$app" "$entry" "$action" >>"$LOG"

if [ -n "$open_path" ] && [ -e "$open_path" ]; then
  nohup xdg-open "$open_path" >/dev/null 2>&1 &
  printf '%s id=%s xdg-open=%s\n' "$(date +%T)" "$id" "$open_path" >>"$LOG"
  exit 0
fi

# History actions can hang indefinitely (makoctl invoke on expired history).
# Fire the action in the background, never block the click/focus path.
if [ -n "$action" ]; then
  (timeout 0.25 makoctl invoke -n "$id" "$action" >/dev/null 2>&1 || true) &
fi

windows=$(niri msg -j windows 2>/dev/null || true)
find_window() {
  jq -r --arg entry "$entry" --arg base "$entry_base" --arg app "$app" --arg summary "$summary" '
    def lc: ascii_downcase;
    def appmatch:
      ((.app_id // "") | lc) == ($entry | lc)
      or ((.app_id // "") | lc) == ($base | lc)
      or ((.app_id // "") | lc) == ($app | lc);
    ([.[] | select(appmatch)] | .[0].id)
    // ([.[] | select(($summary != "") and ((.title // "") | contains($summary)))] | .[0].id)
    // empty' <<<"$windows" 2>/dev/null
}
wid=$(find_window)

if [ -z "$wid" ] && [ -n "$entry" ]; then
  gtk-launch "$entry" >/dev/null 2>&1 &
  sleep 0.4
  windows=$(niri msg -j windows 2>/dev/null || true)
  wid=$(find_window)
fi

if [ -n "$wid" ]; then
  niri msg action focus-window --id "$wid" >/dev/null 2>&1 || true
  printf '%s id=%s focused-window=%s\n' "$(date +%T)" "$id" "$wid" >>"$LOG"
fi
exit 0
