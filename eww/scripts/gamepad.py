#!/usr/bin/env python3
import os
import subprocess
import glob
import json

# 常见手柄型号友好名称映射
MODEL_ALIASES = {
    "Sony Interactive Entertainment Wireless Controller": "PS4 DualShock 4",
    "Sony Interactive Entertainment DualSense Wireless Controller": "PS5 DualSense",
    "Microsoft X-Box 360 pad": "Xbox 360 Controller",
    "Microsoft X-Box One pad": "Xbox One Controller",
    "Xbox Wireless Controller": "Xbox Series Controller",
    "Nintendo Co., Ltd. Pro Controller": "Switch Pro Controller",
    "8BitDo": "8BitDo Gamepad",
}

def format_model_name(raw_name):
    for key, alias in MODEL_ALIASES.items():
        if key.lower() in raw_name.lower():
            return alias
    return raw_name[:22]

def get_gamepad_info():
    model, conn = None, None
    joysticks = glob.glob("/dev/input/by-id/*-event-joystick")
    if joysticks:
        raw = os.path.basename(joysticks[0])
        model = raw.replace("usb-", "").split("-event-")[0].replace("_", " ")
        conn = "USB / 2.4G"
    else:
        keywords = ["controller", "gamepad", "xbox", "dualsense", "dualshock", "pro controller", "8bitdo", "joystick"]
        for name_file in glob.glob("/sys/class/input/event*/device/name"):
            try:
                with open(name_file) as f:
                    name = f.read().strip()
                if any(k in name.lower() for k in keywords):
                    model, conn = name, "Bluetooth"
                    break
            except Exception:
                continue

    if not model:
        return None

    # 优先匹配手柄专属电池节点
    battery = "Wired / unknown"
    pad_bat_keys = ["sony", "playstation", "xbox", "nintendo", "8bitdo", "gamepad", "controller", "hid"]
    cap_files = glob.glob("/sys/class/power_supply/*/capacity")
    
    # 排序：带手柄关键词的目录排在前面
    cap_files.sort(key=lambda p: not any(k in p.lower() for k in pad_bat_keys))
    
    for cap_file in cap_files:
        if "BAT" not in cap_file and "AC" not in cap_file:
            try:
                with open(cap_file) as f:
                    battery = f"{f.read().strip()}%"
                break
            except Exception:
                pass

    return {
        "model": format_model_name(model),
        "battery": battery,
        "conn": conn
    }

def get_active_game():
    try:
        win_json = subprocess.check_output(["niri", "msg", "-j", "focused-window"], text=True)
        win = json.loads(win_json)
        app_id = win.get("app_id", "")
        title = win.get("title", "")
        
        # 1. 匹配 Steam / Gamescope / 常见 Wine 窗口
        if app_id.startswith("steam_app_") or "gamescope" in app_id.lower() or app_id.endswith(".exe"):
            return title[:20] if title else app_id
            
        # 2. 检查 GameMode 激活状态
        gm = subprocess.check_output(["gamemoded", "-s"], text=True).strip()
        if "active" in gm and "inactive" not in gm:
            return title[:20] if title else "GameMode running"
    except Exception:
        pass
    return "Desktop idle"

if __name__ == "__main__":
    pad = get_gamepad_info()
    # 获取当前已打开的 eww 窗口列表
    try:
        active = subprocess.check_output(["eww", "--no-daemonize", "active-windows"], text=True)
    except Exception:
        active = ""

    if not pad:
        if "gamepad_widget" in active:
            subprocess.Popen(["eww", "--no-daemonize", "close", "gamepad_widget"])
        print(json.dumps({"connected": False}))
    else:
        if "gamepad_widget" not in active:
            subprocess.Popen(["eww", "--no-daemonize", "open", "gamepad_widget"])

        eww_icon = os.path.expanduser("~/.config/eww/assets/gamepad.png")
        icon_path = eww_icon

        print(json.dumps({
            "connected": True,
            "model": pad["model"],
            "battery": pad["battery"],
            "conn": pad["conn"],
            "mode": "X-Input | Rumble ready",
            "game": get_active_game(),
            "icon": icon_path
        }, ensure_ascii=False))

