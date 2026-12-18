#!/bin/bash
CACHE="$HOME/.cache/eww-notif-ts.json"
DISMISSED="$HOME/.cache/eww-notif-dismissed.json"
EXPANDED="$HOME/.cache/eww-notif-expanded.json"
FILTER_STATE="$HOME/.cache/eww-notif-filter.json"
FLAT=0
NO_ICONS=0
for arg in "$@"; do
  case "$arg" in
    --flat) FLAT=1 ;;
    --no-icons) NO_ICONS=1 ;;
  esac
done
SEARCH=""
FILTER="all"
if [ -f "$FILTER_STATE" ]; then
  SEARCH=$(jq -r '.search // ""' "$FILTER_STATE" 2>/dev/null)
  FILTER=$(jq -r '.filter // "all"' "$FILTER_STATE" 2>/dev/null)
fi
[ "$FILTER" = "urgent" ] || [ "$FILTER" = "shots" ] || [ "$FILTER" = "all" ] || FILTER="all"
# --flat is used by Clear and must not be limited by the current search/filter.
# Open/Clear only need metadata, so avoid spawning GTK for icon resolution there.
if [ "$FLAT" = 1 ]; then SEARCH=""; FILTER="all"; NO_ICONS=1; fi
NOW=$(date +%s)
mkdir -p "$HOME/.cache"
[ -f "$CACHE" ] || echo '{}' > "$CACHE"
[ -f "$DISMISSED" ] || echo '{}' > "$DISMISSED"
[ -f "$EXPANDED" ] || echo '{}' > "$EXPANDED"
jq -e 'type == "object"' "$CACHE" >/dev/null 2>&1 || echo '{}' > "$CACHE"
jq -e 'type == "object"' "$DISMISSED" >/dev/null 2>&1 || echo '{}' > "$DISMISSED"
jq -e 'type == "object"' "$EXPANDED" >/dev/null 2>&1 || echo '{}' > "$EXPANDED"

current=$(makoctl list -j 2>/dev/null || echo "[]")
history=$(makoctl history -j 2>/dev/null || echo "[]")
shot_files=$(find "$HOME/Pictures/Screenshots" -maxdepth 1 -type f \( -iname '*.png' -o -iname '*.jpg' -o -iname '*.jpeg' \) -printf '%T@\t%p\n' 2>/dev/null | sort -nr | cut -f2- | jq -R -s 'split("\n") | map(select(. != ""))' || echo '[]')
jq -e 'type == "array"' >/dev/null 2>&1 <<<"$current" || current="[]"
jq -e 'type == "array"' >/dev/null 2>&1 <<<"$history" || history="[]"

icon_map='{}'
if [ "$NO_ICONS" = 0 ]; then
  icon_keys=$(jq -cn --argjson c "$current" --argjson h "$history" '
    ($c + $h)
    | map(.desktop_entry, .app_icon, .icon, .["app-name"], .app_name, .app)
    | map(select(type == "string" and . != ""))
    | unique' 2>/dev/null || echo '[]')
  icon_map=$(printf '%s' "$icon_keys" | python3 "$HOME/.config/eww/scripts/notif-icon-resolver.py" 2>/dev/null || echo '{}')
  jq -e 'type == "object"' >/dev/null 2>&1 <<<"$icon_map" || icon_map='{}'
fi

# mako notification ids are numbers; JSON object keys must be strings.
all=$(jq -cn --argjson c "$current" --argjson h "$history" \
  '$c + $h | map(.id) | unique | map(tostring)')

# Remember first-seen times, and drop ids that left mako's buffer entirely.
jq --argjson now "$NOW" --argjson ids "$all" --slurpfile old "$CACHE" \
  '($old[0] // {}) as $o
   | $o
   | with_entries(select(.key as $k | ($ids | index($k)) != null))
   | reduce $ids[] as $id (.;
       if .[$id] then . else .[$id] = $now end)' \
  -n > "$CACHE.tmp" && mv "$CACHE.tmp" "$CACHE"

# Drop dismissals for notifications that no longer exist.
jq --argjson ids "$all" --slurpfile old "$DISMISSED" \
  '($old[0] // {}) | with_entries(select(.key as $k | ($ids | index($k)) != null))' \
  -n > "$DISMISSED.tmp" && mv "$DISMISSED.tmp" "$DISMISSED"

jq -cn --slurpfile tsc "$CACHE" --slurpfile dsc "$DISMISSED" --slurpfile expsc "$EXPANDED" \
  --argjson c "$current" --argjson h "$history" --argjson now "$NOW" --argjson flat "$FLAT" \
  --argjson shot_files "$shot_files" --arg home "$HOME" --argjson icons "$icon_map" \
  --arg search "$SEARCH" --arg filter "$FILTER" '
  ($tsc[0] // {}) as $t |
  ($dsc[0] // {}) as $x |
  ($expsc[0] // {}) as $exp |
  ($c | map(.id | tostring)) as $liveids |
  (($c + $h) | unique_by(.id) | map(
    . as $n |
    {
      id: .id,
      ts: ($t[(.id|tostring)] // $now),
      app: (((.["app-name"] // .app_name // .desktop_entry // "")) | ascii_upcase),
      desktop_entry: (.["desktop_entry"] // ""),
      icon: (
        (.["app-name"] // .app_name // .desktop_entry // "") as $a |
        if ($a | ascii_upcase | test("NIRI")) then "󰄀"
        elif ($a | test("localsend"; "i")) then "󰜽"
        elif ($a | test("telegram|materialgram"; "i")) then "󰊻"
        else "󰂚" end
      ),
      icon_path: (
        $icons[(.["desktop_entry"] // "")] //
        $icons[(.["app_icon"] // .icon // "")] //
        $icons[(.["app-name"] // .app_name // "")] //
        $icons[(.["app"] // "")] //
        ""
      ),
      screenshot: (
        (((.["app-name"] // .app_name // .desktop_entry // "") | ascii_upcase) == "NIRI")
        and ((.summary // "") | test("screenshot"; "i"))
      ),
      summary: ((.summary // "") | gsub("<[^>]*>"; "")),
      body: ((.body // "") | gsub("<[^>]*>"; "") | gsub("[\\r\\n\\t]+"; " ") | gsub("  +"; " ") | ltrimstr(" ") | rtrimstr(" ")),
      urgency: (.urgency // "normal"),
      actions: (.actions // {}),
      actions_parsed: (
        if ((.actions // null) | type) == "object" then
          (.actions | to_entries | map({
            key: .key,
            label: ((.value // "Open") | gsub("<[^>]*>"; ""))
          }))
        else []
        end
      ),
      primary_action: (
        if ((.actions // null) | type) == "object" and ((.actions // {}) | length) > 0 then
          (if .actions.default != null then "default" else (.actions | keys_unsorted | .[0]) end)
        else ""
        end
      ),
      live: ((.id | tostring) as $nid | ($liveids | index($nid)) != null)
    }
  ) | map(select(
        (($x[(.id|tostring)] // null) == null)
        and (.live == true or (($now - .ts) <= 604800))
      )) | sort_by(-.ts)) as $all |
  ($all | map(select(.app == "NIRI" and (.summary | test("screenshot"; "i")))) | sort_by(.id)) as $shots |
  (($shot_files[0:($shots | length)]) | reverse) as $shot_paths |
  ($all | map(
    . as $n |
    (if ($n.app == "NIRI" and ($n.summary | test("screenshot"; "i"))) then
       ($shots | map(.id) | index($n.id)) as $idx |
       ($shot_paths[$idx] // "")
     else
       ([$n.body // "", $n.summary // ""] | join(" ") |
        [scan("file://[^\\s<>]+|(?:~|/)[^\\s<>]+")] |
        map(sub("^file://"; "")) |
        map(if startswith("~") then ($home + .[1:]) else . end) |
        map(select(. != "")) | .[0] // "")
     end) as $open_path |
    $n + {open_path: $open_path}
  )) as $with_open |
  ($with_open | map(select(
    (($search == "") or
      ((((.app // "") + " " + (.summary // "") + " " + (.body // "")) | ascii_downcase)
       | contains($search | ascii_downcase)))
    and (
      ($filter == "all") or
      ($filter == "urgent" and (.urgency // "normal") == "critical") or
      ($filter == "shots" and (.screenshot == true))
    )
  ))) as $visible |
  ($visible | to_entries | map(.value + {is_latest: (.key == 0)})) as $marked |
  def app_key: (.app // .desktop_entry // .icon // "unknown");
  def collapse($items; $bucket):
    ($items | group_by(.app)
      | map(
          . as $grp
          | ($grp | sort_by(-.ts)) as $ordered
          | ($ordered[0]) as $first
          | ($bucket + "|" + ($first.app // $first.desktop_entry // $first.icon // "unknown")) as $key
          | (($exp[$key] // null) != null) as $open
          | if ($grp | length) <= 1 then
              [$first + {group_key:$key, group_count:1, group_control:false,
                         group_expanded:false, group_label:""}]
            elif $open then
              ($ordered | to_entries | map(.value + {
                group_key:$key,
                group_count:($ordered | length),
                group_control:(.key == 0),
                group_expanded:true,
                group_label:(if .key == 0 then "Show less" else "" end)
              }))
            else
              [$first + {
                group_key:$key,
                group_count:($grp | length),
                group_control:true,
                group_expanded:false,
                group_label:("Show " + (($grp | length - 1) | tostring) + " more")
              }]
            end
        )
      | sort_by(-(.[0].ts))
      | add) // [];
  def bucket($items; $name):
    if $flat == 1 then $items else collapse($items; $name) end;
  {
    has_any: (($marked | length) > 0),
    filtered: (($search != "") or ($filter != "all")),
    today:     bucket($marked | map(select(.ts > ($now - 86400))); "today"),
    yesterday: bucket($marked | map(select(.ts <= ($now - 86400) and .ts > ($now - 172800))); "yesterday"),
    older:     bucket($marked | map(select(.ts <= ($now - 172800))); "older")
  }
' | python3 "$HOME/.config/eww/scripts/notif-app-colors.py"
