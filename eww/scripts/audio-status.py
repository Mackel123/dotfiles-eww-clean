#!/usr/bin/env python3
"""Return PipeWire output sinks, default sink and volume for the control center."""
import json
import re
import subprocess


def run(*args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=2).stdout
    except Exception:
        return ""


def main():
    status = run("wpctl", "status")
    sinks = []
    default_id = None
    in_audio = False
    in_sinks = False
    for raw in status.splitlines():
        # wpctl draws a tree with Unicode box characters; remove the tree
        # prefix before matching section names and sink rows.
        line = re.sub(r"[│├└─┬]", " ", raw).strip()
        if line == "Audio":
            in_audio = True
            continue
        if in_audio and line == "Video":
            break
        if not in_audio:
            continue
        if line == "Sinks:":
            in_sinks = True
            continue
        if in_sinks and line in {"Sources:", "Filters:", "Streams:"}:
            break
        if not in_sinks:
            continue
        match = re.match(r"^(\*)?\s*(\d+)\.\s+(.*?)\s+\[vol:\s*([0-9.]+)\]\s*$", line)
        if not match:
            continue
        marked, sid_text, description, _sink_volume = match.groups()
        sid = int(sid_text)
        if marked:
            default_id = sid
        name, detail = description, ""
        for marker in (" Analog Stereo", " Digital Stereo"):
            if marker in description:
                name, detail = description.split(marker, 1)
                detail = (marker.strip() + detail).strip()
                break
        sinks.append({
            "id": sid,
            "name": name or description,
            "detail": detail,
            "description": description,
            "default": bool(marked),
        })

    volume = 0
    muted = False
    getvol = run("wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@")
    vol_match = re.search(r"Volume:\s*([0-9.]+)", getvol)
    if vol_match:
        try:
            volume = max(0, min(100, round(float(vol_match.group(1)) * 100)))
        except Exception:
            volume = 0
    muted = "[MUTED]" in getvol

    # Per-app volume lives on PulseAudio/PipeWire sink-input streams, not on
    # the output sink. Read the playback streams so the control center can
    # show one row per application currently producing audio.
    streams = []
    try:
        raw_streams = subprocess.run(
            ["pactl", "-f", "json", "list", "sink-inputs"],
            capture_output=True, text=True, timeout=2,
        ).stdout
        for item in json.loads(raw_streams or "[]"):
            props = item.get("properties") or {}
            app_id = props.get("object.id") or item.get("index")
            try:
                app_id = int(app_id)
            except (TypeError, ValueError):
                continue
            percents = []
            for channel in (item.get("volume") or {}).values():
                if isinstance(channel, dict):
                    percent = channel.get("value_percent", "")
                    match = re.match(r"([0-9.]+)%", str(percent))
                    if match:
                        percents.append(float(match.group(1)))
            stream_volume = round(sum(percents) / len(percents)) if percents else 0
            stream_volume = max(0, min(100, stream_volume))
            app_name = (props.get("application.name") or props.get("media.name")
                        or props.get("node.name") or "Unknown application")
            media_name = (props.get("media.name") or props.get("media.title") or "")
            if media_name == app_name:
                media_name = ""
            streams.append({
                "id": app_id,
                "name": app_name,
                "media": media_name,
                "volume": stream_volume,
                "muted": bool(item.get("mute", False)),
            })
    except Exception:
        pass
    streams.sort(key=lambda item: (item["name"].lower(), item["id"]))

    print(json.dumps({
        "sinks": sinks,
        "streams": streams,
        "default": default_id,
        "volume": volume,
        "muted": muted,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
