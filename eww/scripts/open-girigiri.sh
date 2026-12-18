#!/bin/bash
export PATH="$HOME/.local/bin:$PATH"
source "$HOME/.config/eww/secrets.conf" 2>/dev/null

url="${1:-}"
[ -n "$url" ] || exit 0

# The Bangumi cache now stores a Girigiri search URL; support both q and wd.
title=$(python3 - "$url" <<'PY'
import sys, urllib.parse
q=urllib.parse.urlparse(sys.argv[1]).query
params=urllib.parse.parse_qs(q)
print((params.get("q") or params.get("wd") or [""])[0])
PY
)
search="https://ani.girigirilove.com/search?q=$(python3 -c 'import sys,urllib.parse;print(urllib.parse.quote_plus(sys.argv[1]))' "$title")"
[ -n "$title" ] || { xdg-open "$url" >/dev/null 2>&1 & exit 0; }

enc=$(python3 -c 'import sys,urllib.parse;print(urllib.parse.quote_plus(sys.argv[1]))' "$title")
proxy="${https_proxy:-}"; args=(); [ -n "$proxy" ] && args=(-x "$proxy")

# 1) New site API; exact title matches only.
new_json=$(mktemp)
if curl -sS --max-time 15 -A 'Mozilla/5.0' "${args[@]}" \
  "https://m3u8.girigirilove.com/api.php/Vod/get_list?vod_name=${enc}&offset=0&limit=30" -o "$new_json"; then
  detail=$(python3 - "$title" "$new_json" <<'PY'
import json, re, sys
title=sys.argv[1]
try:
    data=json.load(open(sys.argv[2], encoding="utf-8"))
except Exception:
    raise SystemExit
def norm(s):
    return re.sub(r"[\s:：·・\-—_]+", "", str(s or "")).casefold()
target=norm(title)
for item in (data.get("info", {}) or {}).get("rows", []) or []:
    if norm(item.get("vod_name")) == target:
        print(f"https://ani.girigirilove.com/detail/{item['vod_id']}")
        raise SystemExit
PY
)
  if [ -n "$detail" ]; then
    nohup xdg-open "$detail" >/dev/null 2>&1 &
    rm -f "$new_json"
    exit 0
  fi
fi
rm -f "$new_json"

# 2) Legacy site API for titles available only there.
old_json=$(mktemp)
if curl -sS --max-time 15 -A 'Mozilla/5.0' "${args[@]}" \
  "https://bg.girigirilove.com/index.php/ajax/suggest?mid=1&wd=${enc}&limit=30" -o "$old_json"; then
  detail=$(python3 - "$title" "$old_json" <<'PY'
import json, re, sys
title=sys.argv[1]
try:
    data=json.load(open(sys.argv[2], encoding="utf-8"))
except Exception:
    raise SystemExit
def norm(s):
    return re.sub(r"[\s:：·・\-—_]+", "", str(s or "")).casefold()
target=norm(title)
for item in data.get("list", []) or []:
    if norm(item.get("name")) == target:
        print(f"https://bg.girigirilove.com/GV{item['id']}/")
        raise SystemExit
PY
)
  if [ -n "$detail" ]; then
    nohup xdg-open "$detail" >/dev/null 2>&1 &
    rm -f "$old_json"
    exit 0
  fi
fi
rm -f "$old_json"

# No exact detail match: open the new site's search results for this title.
nohup xdg-open "$search" >/dev/null 2>&1 &
