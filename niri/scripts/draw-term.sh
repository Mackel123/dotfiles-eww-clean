#!/usr/bin/env bash

KDL_FILE="$HOME/.config/niri/colors.kdl"

# 1. 提取 Matugen 颜色
background=$(awk '
    /overview[[:space:]]*\{/ { in_block=1; next }
    in_block && /\}/           { in_block=0 }
    in_block && $1 == "backdrop-color" { gsub(/["#]/, "", $2); print $2; exit }
' "$KDL_FILE")

border=$(awk '
    /border[[:space:]]*\{/ { in_block=1; next }
    in_block && /\}/         { in_block=0 }
    in_block && $1 == "active-color" { gsub(/["#]/, "", $2); print $2; exit }
' "$KDL_FILE")

background="${background:0:6}"
border="${border:0:6}"

# 2. 拉框获取物理坐标与宽高（%X %Y 为当前显示器局部坐标）
GEOM=$(slurp -f "%X %Y %w %h" -b "00000000" -s "${background:-0e1514}30" -c "${border:-a3be8c}ff" -w 2)
[ -z "$GEOM" ] && exit 0

read -r X Y W H <<< "$GEOM"
if [ "$W" -lt 100 ] || [ "$H" -lt 80 ]; then
    exit 0
fi

# 3. 换算 1.1 缩放比例为逻辑像素
SCALE=$(niri msg -j focused-output | jq -r '.logical.scale // 1.1')
X=$(awk "BEGIN {printf \"%d\", $X / $SCALE}")
Y=$(awk "BEGIN {printf \"%d\", $Y / $SCALE}")
W=$(awk "BEGIN {printf \"%d\", $W / $SCALE}")
H=$(awk "BEGIN {printf \"%d\", $H / $SCALE}")

# 4. 记录旧窗口 ID 并启动 WezTerm
OLD_IDS=$(niri msg -j windows | jq -r '.[] | select(.app_id == "org.wezfurlong.wezterm") | .id')
wezterm &

# 5. 极速轮询（每 10ms 检测一次）抓出新窗口 ID
for _ in {1..100}; do
    NEW_ID=$(niri msg -j windows | jq -r '.[] | select(.app_id == "org.wezfurlong.wezterm") | .id' | grep -vxF "$OLD_IDS" | tail -n 1)
    [ -n "$NEW_ID" ] && break
    sleep 0.01
done

# 6. 聚焦新窗口并瞬间设好宽高与坐标
if [ -n "$NEW_ID" ]; then
    niri msg action focus-window --id "$NEW_ID"
    niri msg action set-window-width --id "$NEW_ID" "$W"
    niri msg action set-window-height --id "$NEW_ID" "$H"
    niri msg action move-floating-window --x "$X" --y "$Y"
fi
