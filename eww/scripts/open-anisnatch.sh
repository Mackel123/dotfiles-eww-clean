#!/usr/bin/env bash
# Resolve a Bangumi subject to its AniSnatch detail page via the AniList ID.
# AniSnatch's /anime/<id> IDs match AniList IDs.
set -u
source "$HOME/.config/eww/secrets.conf" 2>/dev/null
print=0
if [ "${1:-}" = "--print" ]; then print=1; shift; fi
bgm_id="${1:-}"
case "$bgm_id" in ''|*[!0-9]*) exit 1 ;; esac

proxy="${https_proxy:-${http_proxy:-}}"
curl_args=()
[ -n "$proxy" ] && curl_args=(-x "$proxy")
UA="eww-anisnatch/1.0"
cache="$HOME/.cache/eww-anisnatch-map.json"
[ -f "$cache" ] || echo '{}' > "$cache"

subject=$(curl -s --max-time 15 "${curl_args[@]}" -A "$UA" "https://api.bgm.tv/v0/subjects/$bgm_id")
name=$(printf '%s' "$subject" | jq -r '.name // empty')
name_cn=$(printf '%s' "$subject" | jq -r '.name_cn // empty')
url=""
# Try the original title, localized title, and versions without a trailing
# season suffix such as "(1)" or "(2024)".
titles=()
for t in "$name" "$name_cn"; do
  [ -n "$t" ] || continue
  titles+=("$t")
  base=$(printf '%s' "$t" | sed -E 's/[[:space:]]*[（(][0-9]+[）)]$//')
  [ -n "$base" ] && titles+=("$base")
done
for title in $(printf '%s\n' "${titles[@]}" | awk '!seen[$0]++'); do
  body=$(jq -cn --arg s "$title" '{query:"query($s:String){Page(perPage:1){media(search:$s,type:ANIME){id title{romaji english native}}}}",variables:{s:$s}}')
  aid=$(curl -s --max-time 15 "${curl_args[@]}" -H 'Content-Type: application/json' -A "$UA" \
    'https://graphql.anilist.co' -d "$body" | jq -r '.data.Page.media[0].id // empty')
  if [ -n "$aid" ]; then url="https://anisnatch.to/anime/$aid"; break; fi
done

if [ -z "$url" ]; then
  encoded=$(printf '%s' "${name_cn:-$name}" | jq -sRr @uri)
  url="https://anisnatch.to/search?query=$encoded"
fi

jq --arg k "$bgm_id" --arg v "$url" '.[$k]=$v' "$cache" > "$cache.tmp" && mv "$cache.tmp" "$cache"
if [ "$print" = 1 ]; then printf '%s\n' "$url"; else xdg-open "$url" >/dev/null 2>&1 & fi
