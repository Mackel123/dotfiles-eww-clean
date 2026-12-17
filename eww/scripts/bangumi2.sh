#!/bin/bash
# Fetch Bangumi lists for the widget: season, top, annual, weekly.
set -u
source "$HOME/.config/eww/secrets.conf" 2>/dev/null
category="${1:-season}"
case "$category" in season|top|annual|weekly) ;; *) exit 2 ;; esac

CACHE="$HOME/.cache/eww-bangumi-$category-v1.json"
COVER_DIR="$HOME/.cache/eww-bangumi-covers"
mkdir -p "$COVER_DIR"
case "$category" in top|annual) TTL=21600 ;; *) TTL=3600 ;; esac
if [ -f "$CACHE" ] && [ $(( $(date +%s) - $(stat -c %Y "$CACHE") )) -lt $TTL ]; then cat "$CACHE"; exit 0; fi

UA="eww-notif/1.0"
PROXY_URL="${https_proxy:-}"
PROXY_ARGS=()
[ -n "$PROXY_URL" ] && PROXY_ARGS=(-x "$PROXY_URL")
TMPD=$(mktemp -d)
trap 'rm -rf "$TMPD"' EXIT
curl_get() {
  curl -s --retry 2 --retry-delay 1 --retry-connrefused --max-time 20 -A "$UA" "${PROXY_ARGS[@]}" "$1"
}

fetch_cover() {
  id="$1"; cover="$2"
  [ -z "$cover" ] && return 0
  local -a pa=()
  [ -n "${PROXY_URL:-}" ] && pa=(-x "$PROXY_URL")
  hash=$(printf '%s' "$cover" | md5sum | cut -d' ' -f1)
  dest="$COVER_DIR/$hash.jpg"
  if [ ! -s "$dest" ]; then
    tmp="$COVER_DIR/$hash.tmp"
    if curl -sL --max-time 20 -A "$UA" "${pa[@]}" "$cover" -o "$tmp" \
       && magick "$tmp" -thumbnail '560x280^' -gravity center -extent 560x280 -quality 88 "$dest" 2>/dev/null; then
      :
    else
      rm -f "$dest"
    fi
    rm -f "$tmp"
  fi
  if [ -s "$dest" ]; then
    printf '%s\t%s\n' "$id" "$dest" >> "$TMPD/cover-map.tsv"
  fi
}
fetch_covers() {
  : > "$TMPD/cover-map.tsv"
  jq -r '.[] | [.id, .cover] | @tsv' "$1" > "$TMPD/covers.tsv"
  while IFS=$'\t' read -r id cover; do
    fetch_cover "$id" "$cover" &
    while [ "$(jobs -rp | wc -l)" -ge 6 ]; do wait -n; done
  done < "$TMPD/covers.tsv"
  wait
  jq -Rn '[inputs | split("\t") | {key: .[0], value: .[1]}] | from_entries' \
    < "$TMPD/cover-map.tsv" > "$TMPD/cover-map.json"
  jq --slurpfile cmap "$TMPD/cover-map.json" \
    'map(.cover = ($cmap[0][(.id | tostring)] // ""))' "$1" > "$TMPD/with-covers.json"
}

# Shared subject detail call.
fetch_detail() {
  id="$1"
  local -a pa=()
  [ -n "${PROXY_URL:-}" ] && pa=(-x "$PROXY_URL")
  curl -s --retry 2 --retry-delay 1 --retry-connrefused --max-time 20 -A "$UA" "${pa[@]}" "https://api.bgm.tv/v0/subjects/$id" \
    | jq -c --arg id "$id" '{
        id: ($id | tonumber),
        eps_total: (.eps // 0),
        tags: (
          [.tags[]? | select(.count > 5) | .name] as $all
          | ([
              "百合","奇幻","恋爱","搞笑","战斗","冒险","后宫","科幻","悬疑",
              "魔法少女","致郁","热血","日常","校园","异世界","穿越","运动",
              "推理","治愈","喜剧","剧情","机战","历史","音乐","偶像","群像",
              "美食","萌","卖肉","肉番","BL","GL","竞技","轻百合","重百合",
              "空气系","电波","赛博朋克","末日","生存","旅行"
            ]) as $genres
          | ([ $all[] | select(. as $n | ($genres | index($n)) != null) ] | .[0:3])
        ),
        is_yuri: ([.tags[]? | .name] | index("百合") != null),
        summary: ((.summary // "") | gsub("\\[.*?\\]"; "") | gsub("\n"; " ") | .[0:60] + "…")
      }' > "$TMPD/detail-$id.json"
}
export -f fetch_detail
export UA TMPD PROXY_URL

# Shared detail fetch for an ID list.
fetch_details() {
  : > "$TMPD/detail.json"
  jq -r '.[].id' "$1" | xargs -P 6 -I{} bash -c 'fetch_detail "$1"' _ {}
  find "$TMPD" -maxdepth 1 -name 'detail-*.json' -type f -size +0c -print0 | xargs -0 -r jq -s '.' > "$TMPD/detail.json"
  [ -s "$TMPD/detail.json" ] || echo '[]' > "$TMPD/detail.json"
}

case "$category" in
  season)
    curl_get "https://api.bgm.tv/calendar" \
      | jq '[ .[] | .items[] ] | unique_by(.id) | map({
          id: .id,
          title: (.name_cn // .name),
          cover: (.images.large // .images.common // ""),
          score: (.rating.score // 0),
          air_date: (.air_date // "")
        }) | .[0:15]' > "$TMPD/base.json"
    [ -s "$TMPD/base.json" ] || echo '[]' > "$TMPD/base.json"
    fetch_details "$TMPD/base.json"
    jq -n --slurpfile base "$TMPD/base.json" --slurpfile det "$TMPD/detail.json" '
      [ $base[0][] | . as $c | (($det[0] | map(select(.id == $c.id)) | .[0]) // {}) as $d |
        {
          id: $c.id, title: $c.title, cover: $c.cover, score: $c.score,
          air_date: $c.air_date, eps_total: ($d.eps_total // 0), eps_current: 0,
          tags: ($d.tags // []), is_yuri: ($d.is_yuri // false), summary: ($d.summary // ""),
          meta: (
            if (($d.eps_total // 0) > 0) then "\($d.eps_total) eps · \($c.air_date)"
            elif ($c.air_date // "") != "" then "Aired \($c.air_date)" else "" end
          )
        }
      ] | .[0:15]' > "$TMPD/list.json"
    ;;

  top|annual)
    url="https://api.bgm.tv/v0/subjects?type=2&sort=rank&limit=15"
    if [ "$category" = "annual" ]; then
      year=$(date -d 'last year' +%Y)
      url="$url&year=$year"
    fi
    curl_get "$url" | jq --arg category "$category" '
      [ .data[]? | {
        id: .id,
        title: ((.name_cn // "") | if . == "" then . else . end),
        cover: (.images.large // .images.common // ""),
        score: (.rating.score // 0),
        air_date: (.date // ""),
        eps_total: (.eps // 0),
        tags: ([.tags[]?.name] | .[0:3]),
        is_yuri: ([.tags[]?.name] | index("百合") != null),
        summary: (((.summary // "") | gsub("\\[.*?\\]"; "") | gsub("\\n"; " ") | .[0:60]) + "…")
      } ] | map(.title = (if .title == "" then "Untitled" else .title end))
    ' > "$TMPD/base.json"
    [ -s "$TMPD/base.json" ] || echo '[]' > "$TMPD/base.json"
    jq '
      map(.meta = (
        if (.eps_total // 0) > 0 then "\(.eps_total) eps · \(.air_date)"
        elif (.air_date // "") != "" then "Aired \(.air_date)" else "" end
      ))
    ' "$TMPD/base.json" > "$TMPD/list.json"
    ;;

  weekly)
    curl_get "https://api.bgm.tv/calendar" \
      | jq '[ .[] | .items[] ] | unique_by(.id) | map({
          id: .id, title: (.name_cn // .name),
          cover: (.images.large // .images.common // ""),
          score: (.rating.score // 0), air_date: (.air_date // "")
        })' > "$TMPD/base.json"
    [ -s "$TMPD/base.json" ] || echo '[]' > "$TMPD/base.json"
    week_start=$(date -d "-$(( $(date +%u) - 1 )) days" +%F)
    today=$(date +%F)
    fetch_episode() {
      id="$1"
      local -a pa=()
      [ -n "${PROXY_URL:-}" ] && pa=(-x "$PROXY_URL")
      curl -s --retry 1 --retry-delay 1 --max-time 20 -A "$UA" "${pa[@]}" \
        "https://api.bgm.tv/v0/episodes?subject_id=$id&limit=100" \
        | jq -c --arg id "$id" --arg start "$week_start" --arg today "$today" '{
            id: ($id | tonumber),
            recent: ([.data[]? | select(.type == 0 and (.airdate // "") != "" and (.airdate // "") >= $start and (.airdate // "") <= $today)]
                     | sort_by(.airdate, .ep) | if length > 0 then .[-1] | {airdate, ep, sort, name, name_cn} else null end)
          }' > "$TMPD/ep-$id.json"
    }
    export -f fetch_episode
    export week_start today
    jq -r '.[].id' "$TMPD/base.json" | xargs -P 8 -I{} bash -c 'fetch_episode "$1"' _ {}
    find "$TMPD" -maxdepth 1 -name 'ep-*.json' -type f -size +0c -print0 | xargs -0 -r jq -s '.' > "$TMPD/ep.json"
    [ -s "$TMPD/ep.json" ] || echo '[]' > "$TMPD/ep.json"
    jq -n --slurpfile base "$TMPD/base.json" --slurpfile eps "$TMPD/ep.json" '
      [ $base[0][] as $b | ($eps[0] | map(select(.id == $b.id)) | .[0]) as $e |
        select($e.recent != null) |
        $b + {recent: $e.recent}
      ] | sort_by(.recent.airdate) | reverse | .[0:15]' > "$TMPD/sel.json"
    [ -s "$TMPD/sel.json" ] || echo '[]' > "$TMPD/sel.json"
    fetch_details "$TMPD/sel.json"
    jq -n --slurpfile sel "$TMPD/sel.json" --slurpfile det "$TMPD/detail.json" '
      [ $sel[0][] | . as $s | (($det[0] | map(select(.id == $s.id)) | .[0]) // {}) as $d |
        {
          id: $s.id, title: $s.title, cover: $s.cover, score: $s.score,
          air_date: $s.air_date, eps_total: ($d.eps_total // 0), eps_current: 0,
          tags: ($d.tags // []), is_yuri: ($d.is_yuri // false), summary: ($d.summary // ""),
          recent: $s.recent,
          meta: "EP \(($s.recent.ep // $s.recent.sort // 0)) · \($s.recent.airdate)"
        }
      ]' > "$TMPD/list.json"
    ;;
esac

fetch_covers "$TMPD/list.json"
if jq -e 'length > 0' "$TMPD/with-covers.json" >/dev/null 2>&1; then
  cp "$TMPD/with-covers.json" "$CACHE"
elif [ -f "$CACHE" ]; then
  cat "$CACHE"; exit 0
else
  echo '[]' > "$CACHE"
fi
cat "$CACHE"
