# Eww / Niri / Matugen 配置备份

这是一份桌面配置的清理版，用于备份、分享和上传 GitHub。

本目录是**清理后的副本**，不要直接在仓库目录里运行；请安装到对应的 `~/.config` 路径。

## 目录结构

```text
.
├── eww/                  # Eww 主配置、页面、样式和脚本
├── niri/                 # Niri、Waybar、天气/日历模块和脚本
├── matugen/              # Matugen 配置、模板和生成主题
├── assistant/            # 截图中的独立 Assistant 窗口
├── systemd/user/         # DSH Web 用户服务单元
├── .gitignore
└── README.md
```

安装位置：

```text
eww/     → ~/.config/eww/
niri/    → ~/.config/niri/
matugen/ → ~/.config/matugen/
assistant/ → ~/.config/assistant/
systemd/user/dsh-web.service → ~/.config/systemd/user/dsh-web.service
```

## 功能概览

### Eww 面板

- 通知面板和 Control 面板
- 面板按钮通过 `panel-control.sh` 管理
- 通知卡片宽度与顶部控制按钮行对齐
- 通知项左边框颜色按应用图标提取 Matugen 颜色
- 面板打开、关闭和切换统一经过单实例控制器

### Bangumi 模块

- 卡片、筛选栏、评分和网站按钮
- 当前流媒体按钮：
  - AniSnatch
  - Girigiri愛動漫
  - 稀饭动漫
- 当前 BT 按钮：
  - 蜜柑计划
  - Bangumi Moe
  - Nyaa
  - Animes Garden
- AniSnatch 按钮按 Bangumi 番剧 ID 解析 AniList ID，并打开对应详情页
- AnimePahe 域名已经不可用，已从配置中移除
- 柒番原域名已停放，已替换为稀饭动漫

### 通知

- 通知列表宽度与顶部按钮行一致
- 应用颜色从 Matugen 提取并缓存
- 打开、关闭面板时同步处理 AI Chat 和通知显示模式
- 点击通知会用 Niri 聚焦 Telegram/Materialgram 或 Vesktop 的已有窗口
- `notif-open.sh` 会自动发现 NIRI socket；Eww 进程本身不继承 NIRI_SOCKET

### 独立 Assistant（截图中的界面）

截图里的 “Type /start for commands / Ask anything...” 是独立窗口助手，不在 Eww 配置里，实际位置是：

```text
~/.config/assistant/
```

包含：

- `assistant.py`：GTK4 窗口和 DeepSeek 对话逻辑
- `assistant.css`
- `config.json`
- `toggle.sh`
- `dafeiyu.png` / `dafeiyu.svg`

Niri 的 `Mod+Z` 通过 `toggle.sh` 启动它。它直接调用 DeepSeek API，DeepSeek Key 从：

```text
~/.config/eww/secrets.conf
```

读取，因此源码本身不包含 Key。

它的运行数据在：

- `~/.cache/assistant.log`
- `~/.cache/assistant.pid`
- `~/.cache/assistant-dsh.json*`
- `~/.cache/assistant/`

这些数据可能包含对话、命令和截图/图片缓存，不在清理版中。

### Eww 内的 AI Chat / DSH Web

Eww 内的 AI 助手源码在：

- `eww/widgets/ai-chat.yuck`
- `eww/styles/ai.scss`
- `eww/scripts/ai-*.sh`
- `eww/scripts/dsh_*.py`
- `eww/scripts/dsh_bridge.py`
- `eww/ai.conf`、`eww/ai-current`

DSH Web 后端：

- 安装包：`/usr/lib/node_modules/@deepseek-ai/dsh/`（系统包，不需要打包，重新安装即可）
- 用户服务：`systemd/user/dsh-web.service`
- 默认监听：`127.0.0.1:3080`

助手相关运行状态不在本仓库中，包括：

- `~/.dsh/`：DSH 会话、附件、日志、凭据、模型状态
- `~/.cache/eww-ai*`
- `~/.cache/eww-dsh-*`
- `~/.cache/assistant.log`、`~/.cache/assistant-dsh.json*`、`~/.cache/assistant/`

`~/.dsh/.credentials.yaml` 含真实提供商凭据；会话目录含完整聊天记录、附件和命令日志，体积可能很大。不要把这些内容提交到 GitHub。

### 面板单实例保护

`eww/scripts/panel-control.sh` 负责所有面板状态变更：

- 使用 `flock` 串行处理并发点击
- 面板已打开时再次执行 `open` 不会创建第二个面板
- 以 Niri 实际 `eww-panel` layer 数量检查可见状态
- 检测到重复 Eww daemon 或多面板时自动清理并重建
- 使用 `--no-daemonize`，避免 Eww CLI 自动启动第二个 daemon
- 打开或关闭失败时会自动验证并重试一次
- 保留当前页面，并继续执行 AI Chat 和通知模式的生命周期

建议通过 Waybar 按钮或 `panel-control.sh` 操作面板。直接执行普通的 `eww open panel` 仍可能绕过控制器，触发 Eww 自己的自动启动行为。

## 安全与隐私处理

### 不包含的真实密钥

以下文件不会出现在本备份中：

- `eww/secrets.conf`
  - DeepSeek API Key
  - Gemini API Key
  - 代理环境变量
- `eww/wallhaven.key`
  - Wallhaven API Key

需要自行创建：

```bash
cp eww/secrets.conf.example ~/.config/eww/secrets.conf
cp eww/wallhaven.key.example ~/.config/eww/wallhaven.key
```

然后填入自己的真实值。`.gitignore` 已排除这些文件。

### 路径清理

配置里的本机用户路径已经替换成可移植形式：

- Eww 图片和 Yuck 路径使用 `~`
- Shell 脚本使用 `$HOME` 或 `${XDG_CONFIG_HOME:-$HOME/.config}`
- Python 使用 `os.path.expanduser()` 或 `Path.home()`
- Niri 启动命令使用 `spawn-sh-at-startup`
- Matugen 输入/输出和 post-hook 使用 `~`

这样仓库不会包含具体用户名和本机家目录路径。

### 代理清理

- 没有硬编码的本地代理地址
- `open-anisnatch.sh` 只在环境存在 `https_proxy` / `http_proxy` 时使用代理
- `secrets.conf.example` 只提供占位符
- 真实代理配置保存在被忽略的 `secrets.conf` 中

### 天气和位置

固定天气地址已经从三处删除：

1. Eww 编辑区天气模块
   - 不再包含固定城市
   - 不再在输出中显示城市
   - 改为 IP 查询温度
2. Niri 环境变量中的天气坐标和城市
3. Niri Waybar 天气/日历模块
   - 不再包含固定坐标和城市标签
   - 无环境变量时通过 IP 定位
   - 城市标签统一为通用的 `Weather`

Waybar 天气模块仍可通过以下环境变量手动指定位置：

```text
WAYBAR_WEATHER_LAT
WAYBAR_WEATHER_LON
WAYBAR_WEATHER_CITY
```

默认配置不再包含这些值。

注意：当前正在运行的 Waybar/Niri 会话可能仍保留旧环境变量。重新启动 Waybar 或重新登录 Niri 会话后，文件修改才会完全生效。

### Niri 私人文件

以下文件已从公开备份排除：

- `niri/waybar/HOME`
  - 实际是 Viminfo 文件，包含私人编辑历史和搜索记录
- `niri/waybar/todo.md`
  - 个人任务列表
  - 已提供 `niri/waybar/todo.md.example` 作为模板

### 动画仓库

`niri/niri-animation-collection` 是第三方 Git 仓库，完整大小约 684MB，主要体积来自：

- `.git/objects`
- `demos/*.gif`

公开备份只保留配置实际引用的 `animations/*.kdl`，并排除 `demos/` 和 `.git/`。上游地址：

```text
https://github.com/jgarza9788/niri-animation-collection.git
```

### Niri / Matugen 审计结果

没有发现真实 API Key 或密码。

检查到的非敏感项目：

- Niri 配置里的 `Secret` / `Password` 只是 KeePassXC、World.Secrets 和密码提示窗口的窗口规则
- `waybar-download.py` 的 `ARIA2_SECRET` 为空
- `waybar-download.py` 的 aria2 和 qBittorrent 地址是 localhost 服务端点
- `song.sh` 使用本机音乐服务端口
- Matugen 模板中没有 API Key 或代理密码

### 仍建议人工检查

以下内容不影响运行，但在公开前建议确认：

- `eww/assets/user-avatar.png`
- `eww/assets/system-avatar.png`
- 显示器分辨率、缩放比例和面板坐标
- 外部站点链接和 API 可用性
- 个人壁纸或截图文件

## 备份

### 清理版备份

本目录就是清理版备份，可以直接用于 Git 仓库。

它包含：

- Eww 配置和脚本
- Niri 配置、Waybar 模块和脚本
- Matugen 配置、模板和主题
- `secrets.conf.example`
- `wallhaven.key.example`
- `.gitignore`

不包含真实密钥、私人 todo、Viminfo 或动画 demos。

### 私人完整备份

本次另外创建了本地私人备份：

```text
~/backup/niri-matugen-private-*.tar.gz
```

该压缩包：

- 权限为 `600`
- 保留 Niri 和 Matugen 的配置、模板和动画定义
- 包含私人 `waybar/HOME` 和 `waybar/todo.md`
- 不包含 `niri-animation-collection/demos`、`.git` 和 `__pycache__`
- 不包含 `secrets.conf` 或 `wallhaven.key`

不要把这份私人压缩包上传到公开仓库。

### 还需要单独保管的密钥

以下真实文件不在本仓库中，也不在私人 Niri/Matugen 备份中：

- `~/.config/eww/secrets.conf`
- `~/.config/eww/wallhaven.key`

建议把它们放入加密备份、密码管理器或加密压缩包。

## 安装与恢复

1. 复制目录：

```bash
mkdir -p ~/.config/eww ~/.config/niri ~/.config/matugen
cp -a eww/. ~/.config/eww/
cp -a niri/. ~/.config/niri/
cp -a matugen/. ~/.config/matugen/
```

2. 创建密钥文件：

```bash
cp ~/.config/eww/secrets.conf.example ~/.config/eww/secrets.conf
cp ~/.config/eww/wallhaven.key.example ~/.config/eww/wallhaven.key
```

3. 填入真实 API Key、代理和 Wallhaven Key。

4. 恢复个人待办：

```bash
cp ~/.config/niri/waybar/todo.md.example ~/.config/niri/waybar/todo.md
```

5. 确认脚本有执行权限：

```bash
chmod +x ~/.config/eww/scripts/*.sh
chmod +x ~/.config/niri/scripts/*.sh
chmod +x ~/.config/niri/waybar/modules/*.sh
```

6. 验证 Niri 配置：

```bash
niri validate -c ~/.config/niri/config.kdl
```

7. 检查 Eww：

```bash
eww --no-daemonize ping
```

8. 重新启动 Niri/Waybar 会话，或运行：

```bash
~/.config/niri/scripts/start_desktop.sh
```

### 依赖与涉及的软件

本节按**可执行命令**列出软件；GTK/Cairo 等库单独检查。

#### 核心命令

| 命令 | 用途 |
|---|---|
| `niri` | Wayland 合成器，窗口和 layer-shell |
| `waybar` | 顶部状态栏和面板按钮 |
| `eww` | Eww 面板、通知和 Bangumi 控件 |
| `matugen` | 从壁纸生成颜色 |
| `mako` / `makoctl` | 系统通知服务及控制 |
| `awww` / `awww-daemon` | 壁纸守护进程和切换 |
| `jq` | 处理 JSON 数据 |
| `curl` | 请求天气、Bangumi、AniList 和本地接口 |
| `python3` | 运行 Eww 脚本、天气、Assistant 和桥接 |
| `bash` | 启动和辅助脚本 |
| `systemctl` | 管理 `dsh-web.service` 等用户服务 |
| `flock` | `panel-control.sh` 并发锁 |
| `ss` | 检查 Eww 监听端口 |
| `pkexec` | Assistant 执行需要权限的命令 |

检查核心命令：

```bash
for c in niri waybar eww matugen mako makoctl awww awww-daemon \
  jq curl python3 bash systemctl flock ss pkexec; do
  command -v "$c" >/dev/null || echo "missing: $c"
done
```

#### 可选桌面命令

这些命令由配置中的部分功能引用，不是 Eww/Niri 核心运行所必需：

```text
rofi mpv yazi vsfetch qutebrowser vimma kitty wezterm vim
pcmanfm-qt helium playerctl cava swayidle swaylock-fancy swaybg
gpu-screen-recorder fcitx5 waycorner slurp cliphist wl-copy
localsend ncaptura aria2c qbittorrent dsh node ollama
mpd feeluown yesplaymusic musicfox Qcm NeteaseCloudMusicGtk4
```

说明：

- `vimma` 是本机浏览器；`mpv` 的 shader、脚本和字体也包含在清理版中
- `mpv` 配置中引用的 `mpv/scripts/` 目前未包含在清理版提交中
- `dsh` 是 DeepSeek Harness；`node` 用于 `dsh web`
- `ollama` 是可选本地模型后端
- 上述音乐播放器是 `niri/waybar/song.sh` 的可选来源；部分可能未安装

#### GTK、Wayland 和 Python 库

检查库：

```bash
pkg-config --exists gtk+-3.0       || echo "missing: gtk+-3.0"
pkg-config --exists gtk4           || echo "missing: gtk4"
pkg-config --exists gtk-layer-shell-0 || echo "missing: gtk-layer-shell-0"
pkg-config --exists gtk4-layer-shell-0 || echo "missing: gtk4-layer-shell-0"
python3 -c 'import gi, cairo, psutil, requests, websockets' || echo "missing Python module"
```

对应模块：

- `gi`：PyGObject，提供 GTK/Gdk/Pango 绑定
- `cairo`：pycairo，供 Assistant 绘图
- `psutil`：系统监控
- `requests`：Assistant API 请求
- `websockets`：DSH 审批和事件桥接

#### 本地服务

可选本地端口：

```text
127.0.0.1:3080   dsh web
127.0.0.1:9090   mihomo external-controller
127.0.0.1:3929   ncaptura 的 mozhi 兼容代理
localhost:6800  aria2 JSON-RPC
localhost:8080  qBittorrent WebUI
127.0.0.1:27232 YesPlayMusic 接口
```

#### 外部站点和 API

Bangumi 面板使用：

- Bangumi API
- AniList GraphQL
- AniSnatch
- 蜜柑计划
- Girigiri愛動漫
- 稀饭动漫
- Bangumi Moe
- Nyaa
- Animes Garden

天气和通知相关：

- `wttr.in`
- `api.open-meteo.com`
- `air-quality-api.open-meteo.com`
- `ipinfo.io`

AI 相关 API：

- DeepSeek API
- Gemini API

## 验证

已对清理版和运行时配置做过以下检查：

```bash
niri validate -c ~/.config/niri/config.kdl
niri validate -c ./niri/config.kdl
bash -n eww/scripts/*.sh
bash -n niri/scripts/*.sh
python3 -m py_compile eww/scripts/*.py
```

另外确认：

- 清理版不包含真实 API Key
- 清理版不包含硬编码家目录
- 清理版不包含固定天气地址
- 清理版不包含私人 `waybar/HOME` 或 `todo.md`
- Niri 配置可通过校验
- Matugen TOML 配置可解析
- 清理版排除了动画 demos 和 `.git`

## 已知限制

- 面板坐标和宽度是当前显示器配置，换显示器后需要调整
- 某些站点需要代理；不同网络环境的可访问性可能不同
- AniSnatch 详情解析依赖 Bangumi 和 AniList 的标题匹配，找不到时回退到搜索页
- 天气使用外部 IP 定位，结果可能不准确
- 没有 `secrets.conf` 时，AI、Wallhaven 和相关 API 功能不可用
- 当前正在运行的 Waybar 可能仍持有旧的天气环境变量
- `niri-animation-collection` 的 demos 没有包含在备份中
- 直接执行普通的 `eww open panel` 可能绕过面板控制器，造成第二个 Eww daemon
- 助手源码可公开，但 `~/.dsh` 中的会话、附件、凭据和缓存属于高敏感数据
- DSH Web 只监听本机 `127.0.0.1:3080`，不要把它暴露到公网

## 上传 GitHub 前检查清单

- [ ] 不提交 `secrets.conf`
- [ ] 不提交 `wallhaven.key`
- [ ] 不提交 `.env`、`.key`、缓存和日志
- [ ] 不提交私人备份压缩包
- [ ] 不提交 `waybar/HOME`
- [ ] 不提交 `waybar/todo.md`
- [ ] 不提交动画 demos 和 `.git`
- [ ] 删除或替换个人头像和私人图片
- [ ] 检查 Git 历史中是否有旧密钥
- [ ] 如果密钥曾进入历史，立即轮换并清理历史

## 本次处理摘要

| 问题 | 处理 |
|---|---|
| API Key 可能泄露 | `secrets.conf`、`wallhaven.key` 排除，提供示例文件 |
| 代理地址硬编码 | 移除本地代理 fallback，改为环境变量/密钥文件 |
| 家目录路径 | 清理版改为 `~`、`$HOME`、`expanduser` |
| 固定天气地址 | Eww、Niri 环境、Waybar 日历/天气模块三处移除 |
| 私人 Viminfo | `waybar/HOME` 从公开备份排除 |
| 个人待办 | `todo.md` 排除，提供示例 |
| 动画仓库过大 | 只保留 `animations`，排除 demos 和 `.git` |
| `draw-term.sh` 语法错误 | 移除误入的代码围栏，修复语法 |
| AnimePahe 域名失效 | 从网站按钮移除 |
| 柒番域名停放 | 替换为稀饭动漫 |
| 面板多开 | `panel-control.sh` 单实例控制，Waybar 统一调用 |
