#!/usr/bin/env python3
import os, json, time, psutil, datetime, urllib.parse, urllib.request

WEATHER_CACHE = "/tmp/eww_conky_weather.json"

def get_weather_line():
    need_fetch = not os.path.exists(WEATHER_CACHE) or (time.time() - os.path.getmtime(WEATHER_CACHE) > 1200)
    if need_fetch:
        try:
            url = "https://wttr.in/?format=j1"
            req = urllib.request.Request(url, headers={"User-Agent": "curl/8.0"})
            raw = json.loads(urllib.request.urlopen(req, timeout=6).read().decode("utf-8"))
            cur = raw["current_condition"][0]
            data = {
                "temp": cur["temp_C"],
                "desc": cur["weatherDesc"][0]["value"],
            }
            with open(WEATHER_CACHE, "w", encoding="utf-8") as f:
                json.dump(data, f)
        except Exception:
            pass

    if os.path.exists(WEATHER_CACHE):
        try:
            with open(WEATHER_CACHE, "r", encoding="utf-8") as f:
                d = json.load(f)
                return f"Current temperature is {d.get('temp', '--')}°C, {d.get('desc', '--')} outside"
        except Exception:
            pass
    return "Current temperature is --°C, -- outside"

now = datetime.datetime.now()
hr = now.hour
if 5 <= hr < 12:
    greet = "HOPE YOUR MORNING\nGOING WELL."
elif 12 <= hr < 18:
    greet = "HOPE YOUR AFTERNOON\nGOING WELL."
else:
    greet = "HOPE YOUR EVENING\nGOING WELL."

cpu = int(psutil.cpu_percent(interval=0.1))
mem = int(psutil.virtual_memory().percent)
sys_disk = int(psutil.disk_usage("/").percent)
archdisk_disk = int(psutil.disk_usage(os.path.expanduser("~/ArchDisk/")).percent)

out = {
    "day_num": now.strftime("%d."),
    "month": now.strftime("%B").upper(),
    "year": now.strftime("%Y"),
    "weekday": now.strftime("%A"),
    "greet": greet,
    "user": os.getenv("USER", "USER").upper() + "!",
    "weather": get_weather_line(),
    "time_12h": now.strftime("%I:%M %p"),
    "cpu": cpu,
    "mem": mem,
    "sys_disk": sys_disk,
    "archdisk_disk": archdisk_disk,
}

print(json.dumps(out, ensure_ascii=False))
