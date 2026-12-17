#!/usr/bin/env python3
import os
import re
import glob
import json
import time
import shutil
import subprocess

HW_CACHE_FILE = "/tmp/eww_hw_specs.json"

def get_static_hw_info():
    # 优先读取缓存，避免每 2 秒重复调用 lspci
    if os.path.exists(HW_CACHE_FILE):
        try:
            with open(HW_CACHE_FILE) as f:
                return json.load(f)
        except Exception:
            pass

    # 1. 获取系统名称 (例如 Arch Linux)
    os_name = "Linux"
    if os.path.exists("/etc/os-release"):
        with open("/etc/os-release") as f:
            for line in f:
                if line.startswith("PRETTY_NAME="):
                    os_name = line.split("=", 1)[1].strip().strip('"')
                    break

    # 2. 获取并精简 CPU 型号
    cpu_model = "Unknown CPU"
    with open("/proc/cpuinfo") as f:
        for line in f:
            if line.startswith("model name"):
                raw_cpu = line.split(":", 1)[1].strip()
                # 去掉冗长后缀使其适合卡片宽度
                for junk in ["AMD ", "Intel(R) Core(TM) ", "Processor", "with Radeon Graphics", "6-Core ", "8-Core ", "12-Core ", "16-Core "]:
                    raw_cpu = raw_cpu.replace(junk, "")
                cpu_model = raw_cpu.strip()
                break

    # 3. 获取并精简显卡型号
    gpu_model = "Unknown GPU"
    try:
        lspci_out = subprocess.check_output(["lspci"], text=True)
        for line in lspci_out.splitlines():
            if any(k in line for k in ["VGA compatible controller", "3D controller", "Display controller"]):
                brackets = re.findall(r"\[(.*?)\]", line)
                brand_hits = [b for b in brackets if any(g in b for g in ["Radeon", "GeForce", "RTX", "GTX", "Arc"])]
                raw_gpu = brand_hits[-1] if brand_hits else (brackets[-1] if brackets else line.split(":")[-1].strip())
                
                # 针对 RX 6750 GRE 10GB 在 lspci 中显示为 RX 6600/6600 XT 的精确映射
                if "6600" in raw_gpu or "6750" in raw_gpu:
                    gpu_model = "Radeon RX 6750 GRE 10GB"
                else:
                    gpu_model = raw_gpu.split("/")[0].strip()
                break
    except Exception:
        pass

    # 4. 获取内存总容量（对齐标准物理内存规格）
    ram_spec = "Unknown RAM"
    with open("/proc/meminfo") as f:
        for line in f:
            if line.startswith("MemTotal:"):
                kb = int(line.split()[1])
                # 核显/系统保留会占用几百MB，向上对齐到标准内存条容量（如 24GB）
                gb = round((kb / 1024 / 1024) / 8) * 8
                if gb == 0:
                    gb = round(kb / 1024 / 1024)
                ram_spec = f"{gb} GB System Memory"
                break

    specs = {
        "os_name": os_name,
        "cpu_model": cpu_model,
        "gpu_model": gpu_model,
        "ram_spec": ram_spec
    }
    try:
        with open(HW_CACHE_FILE, "w") as f:
            json.dump(specs, f, ensure_ascii=False)
    except Exception:
        pass
    return specs

def get_net_bytes():
    rx, tx = 0, 0
    with open("/proc/net/dev") as f:
        for line in f.readlines()[2:]:
            parts = line.split()
            iface = parts[0].rstrip(":")
            if iface != "lo" and not iface.startswith(("docker", "veth", "br-")):
                rx += int(parts[1])
                tx += int(parts[9])
    return rx, tx

def format_speed(bytes_per_sec):
    if bytes_per_sec >= 1024 * 1024:
        return f"{bytes_per_sec / (1024 * 1024):.1f}M/s"
    return f"{bytes_per_sec / 1024:.0f}K/s"

def get_cpu_and_net():
    def read_cpu():
        with open("/proc/stat") as f:
            parts = [int(x) for x in f.readline().split()[1:8]]
        return parts[3] + parts[4], sum(parts)

    idle1, total1 = read_cpu()
    rx1, tx1 = get_net_bytes()
    t1 = time.time()
    time.sleep(0.2)
    idle2, total2 = read_cpu()
    rx2, tx2 = get_net_bytes()
    dt = max(time.time() - t1, 0.01)

    diff_total = total2 - total1
    cpu_pct = round((1.0 - (idle2 - idle1) / diff_total) * 100) if diff_total > 0 else 0
    return cpu_pct, format_speed((rx2 - rx1) / dt), format_speed((tx2 - tx1) / dt)

def get_cpu_temp():
    for hwmon in glob.glob("/sys/class/hwmon/hwmon*"):
        try:
            with open(os.path.join(hwmon, "name")) as f:
                name = f.read().strip()
            if name in ("k10temp", "coretemp", "zenpower"):
                temp_file = os.path.join(hwmon, "temp1_input")
                if os.path.exists(temp_file):
                    with open(temp_file) as tf:
                        return round(int(tf.read().strip()) / 1000)
        except Exception:
            continue
    return 0

def get_mem_info():
    mem = {}
    with open("/proc/meminfo") as f:
        for line in f:
            parts = line.split()
            mem[parts[0].rstrip(":")] = int(parts[1])
    total_gb = mem["MemTotal"] / 1024 / 1024
    avail_gb = mem["MemAvailable"] / 1024 / 1024
    used_gb = total_gb - avail_gb
    pct = round((used_gb / total_gb) * 100)
    return pct, round(used_gb, 1), round(total_gb, 1)

def get_amd_gpu_info():
    gpu_pct, vram_used, vram_total, gpu_temp, gpu_watt = 0, 0.0, 0.0, 0, 0
    for card in sorted(glob.glob("/sys/class/drm/card[0-9]/device")):
        busy_file = os.path.join(card, "gpu_busy_percent")
        if os.path.exists(busy_file):
            try:
                with open(busy_file) as f:
                    gpu_pct = int(f.read().strip())
                with open(os.path.join(card, "mem_info_vram_used")) as f:
                    vram_used = round(int(f.read().strip()) / (1024**3), 1)
                with open(os.path.join(card, "mem_info_vram_total")) as f:
                    vram_total = round(int(f.read().strip()) / (1024**3), 1)
                hwmons = glob.glob(os.path.join(card, "hwmon/hwmon*"))
                if hwmons:
                    t_file = os.path.join(hwmons[0], "temp1_input")
                    if os.path.exists(t_file):
                        with open(t_file) as f:
                            gpu_temp = round(int(f.read().strip()) / 1000)
                    p_file = os.path.join(hwmons[0], "power1_average")
                    if not os.path.exists(p_file):
                        p_file = os.path.join(hwmons[0], "power1_input")
                    if os.path.exists(p_file):
                        with open(p_file) as f:
                            gpu_watt = round(int(f.read().strip()) / 1000000)
                break
            except Exception:
                continue
    vram_pct = round((vram_used / vram_total) * 100) if vram_total > 0 else 0
    return gpu_pct, vram_pct, vram_used, vram_total, gpu_temp, gpu_watt

def get_disk_info():
    total, used, free = shutil.disk_usage("/")
    pct = round((used / total) * 100)
    free_gb = round(free / (1024**3))
    return pct, f"{pct}% ({free_gb}G Free)"

if __name__ == "__main__":
    specs = get_static_hw_info()
    cpu_pct, down_str, up_str = get_cpu_and_net()
    cpu_temp = get_cpu_temp()
    mem_pct, mem_used, mem_total = get_mem_info()
    gpu_pct, vram_pct, vram_used, vram_total, gpu_temp, gpu_watt = get_amd_gpu_info()
    disk_pct, disk_str = get_disk_info()

    alerts = []
    if cpu_pct > 80:
        alerts.append(f"CPU({cpu_pct}%)")
    if mem_pct > 80:
        alerts.append(f"MEM({mem_pct}%)")
    if gpu_pct > 80:
        alerts.append(f"GPU({gpu_pct}%)")
    if vram_pct > 80:
        alerts.append(f"VRAM({vram_pct}%)")
    if disk_pct > 80:
        alerts.append(f"DISK({disk_pct}%)")

    has_warning = len(alerts) > 0
    warning_text = f"HIGH LOAD ALERT: {', '.join(alerts)} > 80%" if has_warning else ""

    data = {
        **specs,
        "cpu_pct": cpu_pct,
        "cpu_bar": round(cpu_pct * 112 / 100),
        "cpu_temp": cpu_temp,
        "mem_pct": mem_pct,
        "mem_bar": round(mem_pct * 112 / 100),
        "mem_str": f"{mem_used}/{mem_total}G ({mem_pct}%)",
        "gpu_pct": gpu_pct,
        "gpu_bar": round(gpu_pct * 112 / 100),
        "gpu_watt": gpu_watt,
        "vram_str": f"{vram_used}/{vram_total}G",
        "gpu_temp": gpu_temp,
        "disk_pct": disk_pct,
        "disk_str": disk_str,
        "down_str": down_str,
        "up_str": up_str,
        "has_warning": has_warning,
        "warning_text": warning_text
    }
    print(json.dumps(data, ensure_ascii=False))

