#!/bin/bash
# Bangumi widget data: {items: [up to 30], yuri: [all Yuri for the view]}.
set -u
source "$HOME/.config/eww/secrets.conf" 2>/dev/null
category="${1:-season}"
case "$category" in season|top|annual|weekly) ;; *) exit 2 ;; esac
CACHE="$HOME/.cache/eww-bangumi-$category-v2.json"
COVER_DIR="$HOME/.cache/eww-bangumi-covers"
mkdir -p "$COVER_DIR"
case "$category" in top|annual) TTL=21600 ;; *) TTL=3600 ;; esac
if [ -f "$CACHE" ] && jq -e '(.items|length) > 0' "$CACHE" >/dev/null 2>&1 && [ $(( $(date +%s) - $(stat -c %Y "$CACHE") )) -lt $TTL ]; then cat "$CACHE"; exit 0; fi

UA="eww-notif/1.0"
PROXY_URL="${https_proxy:-}"
PROXY_ARGS=(); [ -n "$PROXY_URL" ] && PROXY_ARGS=(-x "$PROXY_URL")
TMPD=$(mktemp -d); trap 'rm -rf "$TMPD"' EXIT
curl_get() { curl -s --retry 2 --retry-delay 1 --retry-connrefused --max-time 20 -A "$UA" "${PROXY_ARGS[@]}" "$1"; }
curl_post() {
  curl -s --retry 2 --retry-delay 1 --retry-connrefused --max-time 20 -A "$UA" \
    "${PROXY_ARGS[@]}" -H 'Content-Type: application/json' -X POST "$1" -d "$2"
}

normalize_results='[ .[]? | {
  id: .id,
  title: (if ((.name_cn // "") == "") then (.name // "Untitled") else .name_cn end),
  cover: (.images.large // .images.common // ""),
  score: (.rating.score // 0),
  air_date: (.date // ""),
  eps_total: (.eps // 0),
  tags: ([.tags[]?.name] | .[0:3]),
  is_yuri: ([.tags[]?.name] | index("百合") != null),
  summary: (((.summary // "") | gsub("\\[.*?\\]"; "") | gsub("\\n"; " ") | .[0:60]) + "…")
} ] | map(.meta = (
  if (.eps_total // 0) > 0 then "\(.eps_total) eps · \(.air_date)"
  elif (.air_date // "") != "" then "Aired \(.air_date)" else "" end
))'

# Search API returns at most 20 per page; collect two pages (up to 30).
search_subjects() {
  filter="$1"
  body=$(jq -cn --argjson f "$filter" '{keyword:"",sort:"rank",filter:$f}')
  for off in 0 20; do
    curl_post "https://api.bgm.tv/v0/search/subjects?limit=20&offset=$off" "$body" \
      | jq -c '.data // []' > "$TMPD/search-$off.json"
  done
  jq -s 'add // []' "$TMPD/search-0.json" "$TMPD/search-20.json" \
    | jq "$normalize_results" | jq '.[0:30]'
}

fetch_cover() {
  id="$1"; cover="$2"; [ -z "$cover" ] && return 0
  local -a pa=(); [ -n "${PROXY_URL:-}" ] && pa=(-x "$PROXY_URL")
  hash=$(printf '%s' "$cover" | md5sum | cut -d' ' -f1)
  dest="$COVER_DIR/$hash.jpg"
  if [ ! -s "$dest" ]; then
    tmp="$COVER_DIR/$hash.tmp"
    if curl -sL --max-time 20 -A "$UA" "${pa[@]}" "$cover" -o "$tmp" \
       && magick "$tmp" -thumbnail '560x280^' -gravity center -extent 560x280 -quality 88 "$dest" 2>/dev/null; then :; else rm -f "$dest"; fi
    rm -f "$tmp"
  fi
  if [ -s "$dest" ]; then printf '%s\t%s\n' "$id" "$dest" >> "$TMPD/cover-map.tsv"; fi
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
    'map(.cover = ($cmap[0][(.id | tostring)] // ""))' "$1" > "$2"
}

fetch_detail() {
  id="$1"; local -a pa=(); [ -n "${PROXY_URL:-}" ] && pa=(-x "$PROXY_URL")
  curl -s --retry 2 --retry-delay 1 --retry-connrefused --max-time 20 -A "$UA" "${pa[@]}" "https://api.bgm.tv/v0/subjects/$id" \
    | jq -c --arg id "$id" '{
        id: ($id | tonumber),
        eps_total: (.eps // 0),
        tags: (
          [.tags[]? | select(.count > 5) | .name] as $all
          | (["百合","奇幻","恋爱","搞笑","战斗","冒险","后宫","科幻","悬疑","魔法少女","致郁","热血","日常","校园","异世界","穿越","运动","推理","治愈","喜剧","剧情","机战","历史","音乐","偶像","群像","美食","萌","卖肉","肉番","BL","GL","竞技","轻百合","重百合","空气系","电波","赛博朋克","末日","生存","旅行"]) as $genres
          | ([ $all[] | select(. as $n | ($genres | index($n)) != null) ] | .[0:3])
        ),
        is_yuri: ([.tags[]? | .name] | index("百合") != null),
        summary: ((.summary // "") | gsub("\\[.*?\\]"; "") | gsub("\n"; " ") | .[0:60] + "…")
      }' > "$TMPD/detail-$id.json"
}
export -f fetch_detail
export UA TMPD PROXY_URL
fetch_details() {
  : > "$TMPD/detail.json"
  jq -r '.[].id' "$1" | xargs -P 6 -I{} bash -c 'fetch_detail "$1"' _ {}
  find "$TMPD" -maxdepth 1 -name 'detail-*.json' -type f -size +0c -print0 | xargs -0 -r jq -s '.' > "$TMPD/detail.json"
  [ -s "$TMPD/detail.json" ] || echo '[]' > "$TMPD/detail.json"
}

# Split details into the normal 30 and all-Yuri arrays.
build_from_details() {
  base="$1"; limit="$2"
  fetch_details "$base"
  jq -n --slurpfile base "$base" --slurpfile det "$TMPD/detail.json" --argjson limit "$limit" '
    ($base[0] | map(. as $b | (($det[0] | map(select(.id == $b.id)) | .[0]) // {}) as $d |
      $b + {eps_total: ($d.eps_total // $b.eps_total // 0), tags: ($d.tags // $b.tags // []),
            is_yuri: ($d.is_yuri // $b.is_yuri // false), summary: ($d.summary // $b.summary // ""),
            meta: (if (($d.eps_total // $b.eps_total // 0) > 0) then "\((($d.eps_total // $b.eps_total // 0))) eps · \($b.air_date)" else ($b.meta // "") end)})) as $all |
    {items: ($all | .[0:$limit]), yuri: ($all | map(select(.is_yuri == true)))}
  ' > "$TMPD/result.json"
}

case "$category" in
  season)
    curl_get "https://api.bgm.tv/calendar" \
      | jq '[.[]|.items[]]|unique_by(.id)|map({id:.id,title:(if ((.name_cn//"")=="") then .name else .name_cn end),cover:(.images.large//.images.common//""),score:(.rating.score//0),air_date:(.air_date//"")})' > "$TMPD/full.json"
    [ -s "$TMPD/full.json" ] || echo '[]' > "$TMPD/full.json"
    jq '.[0:30]|map(. + {meta:(if (.air_date//"")!="" then "Aired \(.air_date)" else "" end)})' "$TMPD/full.json" > "$TMPD/base.json"
    build_from_details "$TMPD/base.json" 30
    # All Yuri works starting in the current season, including ones not in the weekly calendar.
    y=$(date +%Y); m=$(date +%-m); sm=$(( (m-1)/3*3+1 ))
    start="$y-$(printf %02d "$sm")-01"
    if [ "$sm" -eq 10 ]; then end="$((y+1))-01-01"; else end="$y-$(printf %02d $((sm+3)))-01"; fi
    search_subjects "$(jq -cn --arg s "$start" --arg e "$end" '{type:[2],tag:["百合"],air_date:[">=\($s)","<\($e)"],nsfw:false}')" > "$TMPD/yuri.json"
    jq --slurpfile y "$TMPD/yuri.json" '.yuri = $y[0]' "$TMPD/result.json" > "$TMPD/result2.json"
    mv "$TMPD/result2.json" "$TMPD/result.json"
    ;;

  top|annual)
    url="https://api.bgm.tv/v0/subjects?type=2&sort=rank&limit=30"
    basefilter='{"type":[2],"nsfw":false}'
    yfilter='{"type":[2],"tag":["百合"],"nsfw":false}'
    if [ "$category" = annual ]; then
      year=$(date -d 'last year' +%Y)
      yend=$((year + 1))
      url="$url&year=$year"
      basefilter=$(jq -cn --arg y "$year" --arg e "$yend" '{type:[2],nsfw:false,air_date:[">=\($y)-01-01","<\($e)-01-01"]}')
      yfilter=$(jq -cn --arg y "$year" --arg e "$yend" '{type:[2],tag:["百合"],air_date:[">=\($y)-01-01","<\($e)-01-01"],nsfw:false}')
    fi
    curl_get "$url" | jq '.data // []' | jq "$normalize_results" > "$TMPD/base.json"
    if ! jq -e 'length > 0' "$TMPD/base.json" >/dev/null 2>&1; then
      search_subjects "$basefilter" > "$TMPD/base.json"
    fi
    [ -s "$TMPD/base.json" ] || echo '[]' > "$TMPD/base.json"
    search_subjects "$yfilter" > "$TMPD/yuri.json"
    jq -n --slurpfile items "$TMPD/base.json" --slurpfile y "$TMPD/yuri.json" '{items:$items[0],yuri:$y[0]}' > "$TMPD/result.json"
    ;;

  weekly)
    curl_get "https://api.bgm.tv/calendar" \
      | jq '[.[]|.items[]]|unique_by(.id)|map({id:.id,title:(if ((.name_cn//"")=="") then .name else .name_cn end),cover:(.images.large//.images.common//""),score:(.rating.score//0),air_date:(.air_date//"")})' > "$TMPD/full.json"
    [ -s "$TMPD/full.json" ] || echo '[]' > "$TMPD/full.json"
    week_start=$(date -d "-$(( $(date +%u) - 1 )) days" +%F); today=$(date +%F)
    fetch_episode() {
      id="$1"; local -a pa=(); [ -n "${PROXY_URL:-}" ] && pa=(-x "$PROXY_URL")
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
    jq -r '.[].id' "$TMPD/full.json" | xargs -P 8 -I{} bash -c 'fetch_episode "$1"' _ {}
    find "$TMPD" -maxdepth 1 -name 'ep-*.json' -type f -size +0c -print0 | xargs -0 -r jq -s '.' > "$TMPD/ep.json"
    [ -s "$TMPD/ep.json" ] || echo '[]' > "$TMPD/ep.json"
    jq -n --slurpfile base "$TMPD/full.json" --slurpfile eps "$TMPD/ep.json" '
      [ $base[0][] as $b | ($eps[0] | map(select(.id == $b.id)) | .[0]) as $e |
        select($e.recent != null) | $b + {recent:$e.recent}
      ] | sort_by(.recent.airdate) | reverse' > "$TMPD/sel.json"
    [ -s "$TMPD/sel.json" ] || echo '[]' > "$TMPD/sel.json"
    # Details for all recent candidates so Yuri can be filtered across the whole weekly set.
    fetch_details "$TMPD/sel.json"
    jq -n --slurpfile sel "$TMPD/sel.json" --slurpfile det "$TMPD/detail.json" '
      [ $sel[0][] | . as $s | (($det[0] | map(select(.id == $s.id)) | .[0]) // {}) as $d |
        {
          id:$s.id,title:$s.title,cover:$s.cover,score:$s.score,air_date:$s.air_date,
          eps_total:($d.eps_total//0),tags:($d.tags//[]),is_yuri:($d.is_yuri//false),
          summary:($d.summary//""),recent:$s.recent,
          meta:"EP \((($s.recent.ep // $s.recent.sort // 0))) · \($s.recent.airdate)"
        }
      ] as $all | {items:($all|.[0:30]),yuri:($all|map(select(.is_yuri==true)))}
    ' > "$TMPD/result.json"
    ;;
esac

# Covers for both the normal list and the Yuri list.
jq '.items' "$TMPD/result.json" > "$TMPD/items.json"
jq '.yuri' "$TMPD/result.json" > "$TMPD/yuri-list.json"
fetch_covers "$TMPD/items.json" "$TMPD/items-covers.json"
fetch_covers "$TMPD/yuri-list.json" "$TMPD/yuri-covers.json"
jq -n --slurpfile i "$TMPD/items-covers.json" --slurpfile y "$TMPD/yuri-covers.json" \
  '{items:$i[0],yuri:$y[0]}' > "$TMPD/final.json"
jq '(.items, .yuri) |= map(
  .mikan = ("https://mikanani.me/Home/Search?searchstr=" + (.title | @uri))
  | .girigiri = ("https://ani.girigirilove.com/search?q=" + (.title | @uri))
  | .xifan = ("https://next.xifanacg.com/search?q=" + (.title | @uri))
)' \
  "$TMPD/final.json" > "$TMPD/final-mikan.json"
mv "$TMPD/final-mikan.json" "$TMPD/final.json"

if jq -e '(.items|length) > 0' "$TMPD/final.json" >/dev/null 2>&1; then
  cache_tmp="$CACHE.tmp.$$"
  cp "$TMPD/final.json" "$cache_tmp"
  mv -f "$cache_tmp" "$CACHE"
elif [ -f "$CACHE" ] && jq -e '(.items|length) > 0' "$CACHE" >/dev/null 2>&1; then
  cat "$CACHE"; exit 0
else
  echo '{"items":[],"yuri":[]}' > "$CACHE"
fi
cat "$CACHE"
