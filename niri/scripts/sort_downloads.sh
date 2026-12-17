#!/bin/bash

WATCH_DIR="$HOME/Downloads"

# 1. 整理已有文件的函数
organize_file() {
    local file="$1"
    local filename=$(basename "$file")
    
    # 忽略目录、隐藏文件以及 Firefox 未下载完成的 .part 临时文件
    [[ -d "$file" || "$filename" == .* || "$filename" == *.part ]] && return

    # 提取小写后缀名
    local ext="${filename##*.}"
    ext=$(echo "$ext" | tr '[:upper:]' '[:lower:]')
    [[ "$filename" == "$ext" ]] && return

    local target_dir=""
    case "$ext" in
        pdf|doc|docx|xls|xlsx|ppt|pptx|txt|md|csv|epub)
            target_dir="Documents" ;;
        jpg|jpeg|png|gif|webp|svg|bmp|ico|psd)
            target_dir="Pictures" ;;
        zip|rar|7z|tar|gz|bz2|xz|zst|iso)
            target_dir="Archives" ;;
        deb|rpm|appimage|sh|bin|run|flatpakref)
            target_dir="Softwares" ;;
        mp4|mkv|avi|mov|webm|flv|wmv|m4v|ts)
            target_dir="Videos" ;;
				mp3|wav|flac|aac|ogg|m4a|wma|ape|opus)
					  target_dir="Audios" ;;
        json|xml|sql|py|js|html|css|yaml|yml|log)
            target_dir="Code_Data" ;;
				bt|torrent)
					  target_dir="Torrents";;

        *)
					target_dir="Others" ;; # 未匹配后缀留在 Downloads 根目录
    esac

    mkdir -p "$WATCH_DIR/$target_dir"

    local dest=""
    local today=$(date +%Y-%m-%d)

    if [[ "$target_dir" == "Others" ]]; then
        # Others 文件夹：统一加上日期前缀 (例如 2026-11-29_filename)
        dest="$WATCH_DIR/$target_dir/${today}_${filename}"
        if [[ -e "$dest" ]]; then
            # 如果同一天已有同名文件，追加时分秒防覆盖
            dest="$WATCH_DIR/$target_dir/${today}_$(date +%H%M%S)_${filename}"
        fi
    else
        # 其他分类文件夹保持原文件名，仅在重名时追加时间戳
        dest="$WATCH_DIR/$target_dir/$filename"
        if [[ -e "$dest" ]]; then
            local name="${filename%.*}"
            local ext="${filename##*.}"
            dest="$WATCH_DIR/$target_dir/${name}_$(date +%H%M%S).$ext"
        fi
    fi

    mv -n "$file" "$dest"
}

# 启动时先清理一次现有文件
for f in "$WATCH_DIR"/*; do
    [ -e "$f" ] && organize_file "$f"
done

# 实时监听：仅在文件写入关闭(close_write)或移入(moved_to)时触发
inotifywait -m -e close_write -e moved_to --format '%w%f' "$WATCH_DIR" | while read -r newfile; do
    organize_file "$newfile"
done
EOF

