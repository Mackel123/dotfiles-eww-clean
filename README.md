# Eww / Niri / Matugen 配置

## 依赖与涉及的软件

### 命令

```text
bash
niri
waybar
eww
matugen
mako
makoctl
awww
awww-daemon
jq
curl
python3
systemctl
systemd-run
flock
ss
pkexec
pactl
wpctl
nmcli
notify-send
gsettings
dconf
gdbus
magick
convert
rofi
mpv
yazi
vsfetch
qutebrowser
vimma
kitty
wezterm
vim
pcmanfm-qt
helium
playerctl
cava
swayidle
swaylock-fancy
swaybg
gpu-screen-recorder
fcitx5
waycorner
slurp
cliphist
wl-copy
localsend
ncaptura
aria2c
qbittorrent
mpd
feeluown
yesplaymusic
musicfox
Qcm
NeteaseCloudMusicGtk4
dsh
node
ollama
```

### Python

```text
gi
cairo
psutil
requests
websockets
```

### 系统库

```text
gtk+-3.0
gtk4
gtk-layer-shell-0
gtk4-layer-shell-0
PyGObject
pycairo
libnotify
polkit
systemd
iproute2
util-linux
ImageMagick
```

### 服务

```text
DeepSeek API
Gemini API
Bangumi API
AniList
AniSnatch
蜜柑计划
Girigiri愛動漫
稀饭动漫
Bangumi Moe
Nyaa
Animes Garden
wttr.in
Open-Meteo
ipinfo.io
music.163.com
Wallhaven
Mihomo
mozhi
dsh web
YesPlayMusic
```

## 功能概览

- Eww 通知面板、Control 面板和单实例面板控制
- Bangumi 卡片、筛选、评分、详情和流媒体/BT 快捷按钮
- Niri 窗口管理、Waybar 状态栏和 Matugen 配色
- 独立 Assistant、Eww AI Chat 和 DSH Web
- 通知跳转、天气、日历、待办、音乐、下载和桌面工具
- 壁纸、截图、文件属性、右键菜单、翻译和文件预览

## 目录结构

```text
.
├── assistant/
├── eww/
├── matugen/
├── niri/
├── screenshots/
├── systemd/
│   └── user/
├── .gitignore
└── README.md
```

## 截图

|  |  |
|---|---|
| ![桌面待办](screenshots/01-desktop-todo.webp) | ![通知面板](screenshots/02-notifications.webp) |
| ![桌面](screenshots/03-desktop.webp) | ![日历](screenshots/04-calendar.webp) |
| ![GPU](screenshots/05-gpu.webp) | ![天气](screenshots/06-weather.webp) |
| ![翻译](screenshots/07-translate.webp) | ![文件属性](screenshots/08-file-properties.webp) |
| ![右键菜单](screenshots/09-context-menu.webp) | ![AI 面板](screenshots/10-panel-ai.png) |
| ![AI 面板长截图](screenshots/11-panel-ai-tall.png) | ![壁纸面板](screenshots/12-panel-wallpaper.png) |
| ![桌面](screenshots/13-desktop.jpg) |  |
