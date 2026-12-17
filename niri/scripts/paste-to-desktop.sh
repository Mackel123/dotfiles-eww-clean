#!/usr/bin/env bash
export PATH="$HOME/.local/bin:$PATH"

MODE="copy"
DEST_DIR="$HOME/Desktop"

# 解析参数：支持 --cut（剪切）以及自定义目标目录
for arg in "$@"; do
    if [ "$arg" = "--cut" ]; then
        MODE="cut"
    elif [ -d "$arg" ]; then
        DEST_DIR="$arg"
    fi
done

URIS=$(wl-paste -t text/uri-list 2>/dev/null)
if [ -z "$URIS" ]; then
    notify-send -u low "File Transfer" "No files found in clipboard"
    exit 0
fi

# 解码剪贴板中的所有本地路径
mapfile -t FILES < <(printf "%s\n" "$URIS" | python3 -c '
import sys, urllib.parse, os
for line in sys.stdin:
    line = line.strip()
    if line.startswith("file://"):
        p = urllib.parse.unquote(line[7:])
        if os.path.exists(p):
            print(p)
')

TOTAL=${#FILES[@]}
if [ "$TOTAL" -eq 0 ]; then
    notify-send -u low "File Transfer" "No valid local file paths detected"
    exit 0
fi

mkdir -p "$DEST_DIR"
NOTIF_ID=991024
ACTION_TITLE=$([ "$MODE" = "cut" ] && echo "Moving Files" || echo "Copying Files")

# 初始进度通知（触发 Mako 原生进度条）
notify-send -r "$NOTIF_ID" -h int:value:0 "$ACTION_TITLE" "Preparing ${TOTAL} item(s)..."

# 使用 rsync 执行复制并实时解析百分比刷新 Mako 进度条
LAST_PCT=-1
rsync -a --info=progress2 "${FILES[@]}" "$DEST_DIR/" | tr '\r' '\n' | while read -r line; do
    if [[ "$line" =~ ([0-9]+)% ]]; then
        PCT="${BASH_REMATCH[1]}"
        if [ "$PCT" != "$LAST_PCT" ]; then
            notify-send -r "$NOTIF_ID" -h int:value:"$PCT" "$ACTION_TITLE (${PCT}%)" "Transferring to $(basename "$DEST_DIR")..."
            LAST_PCT="$PCT"
        fi
    fi
done

# 检查 rsync 退出状态
if [ "${PIPESTATUS[0]}" -eq 0 ]; then
    # 如果是剪切模式，传输成功后删除源文件
    if [ "$MODE" = "cut" ]; then
        rm -rf "${FILES[@]}"
    fi

    # 若目标为桌面且 Eww 正在运行，自动刷新 Eww 桌面图标
    if [ "$DEST_DIR" = "$HOME/Desktop" ] && pgrep -x eww >/dev/null; then
        eww --no-daemonize reload >/dev/null 2>&1
    fi

    # 完成后弹出英文提示（用相同 NOTIF_ID 替换掉进度条弹窗）
    notify-send -r "$NOTIF_ID" "Copy Complete" "Copy complete, you can open the file now."
else
    notify-send -r "$NOTIF_ID" -u critical "Transfer Failed" "An error occurred during file transfer."
fi
