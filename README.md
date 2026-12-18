# Eww / Niri / Matugen 配置

## 依赖与涉及的软件

### 官方仓库

```bash
sudo pacman -Syu --needed \
  bash niri waybar eww matugen mako awww jq curl python \
  systemd util-linux iproute2 polkit libnotify glib2 dconf \
  imagemagick gtk3 gtk4 gtk-layer-shell gtk4-layer-shell \
  python-gobject python-cairo python-psutil python-requests python-websockets \
  nodejs libpulse wireplumber networkmanager mihomo \
  rofi mpv yazi qutebrowser kitty wezterm vim pcmanfm-qt \
  playerctl cava swayidle swaybg gpu-screen-recorder fcitx5 \
  slurp cliphist wl-clipboard localsend aria2 qbittorrent \
  mpd feeluown qcm ollama thunderbird
```

### AUR

```bash
paru -S --needed \
  vsfetch waycorner vimma-bin swaylock-fancy-git \
  deepseek-harness-bin helium-browser-bin yesplaymusic-bin \
  go-musicfox-git netease-cloud-music-gtk4
```

### 手动构建

```text
ncaptura
```

### 新闻抓取 Python 包

```bash
python3 -m pip install --user --break-system-packages beautifulsoup4 lxml googlenewsdecoder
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
- RSS 新闻抓取、定时分类通知和左侧全文预览
- Thunderbird 无托盘 headless 后台运行，mbox watcher 全文通知与验证码高亮
- Mako 弹出通知 5 秒自动收起，Mako 历史容量 50 条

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
