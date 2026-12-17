#!/usr/bin/env python3
"""Wrap AI-chat text for Eww without relying on Eww's Wayland label wrap."""
import json
import sys
import unicodedata

LIMIT = 46

def columns(ch: str) -> int:
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in "WF" else 1

def wrap(text: str) -> str:
    out = []
    for para in text.split("\n"):
        if not para:
            out.append("")
            continue
        line = ""
        width = 0
        for ch in para:
            cw = columns(ch)
            if width + cw > LIMIT and line:
                out.append(line)
                line = ""
                width = 0
            line += ch
            width += cw
        out.append(line)
    return "\n".join(out)

data = json.load(sys.stdin)
for item in data:
    item["display"] = wrap(item.get("text") or "")
json.dump(data, sys.stdout, ensure_ascii=False)
