#!/usr/bin/env python3
"""Return the screen Y of the selected notification's group card top."""

from __future__ import annotations

import json
import subprocess
import sys

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi


def main() -> int:
    app = sys.argv[1] if len(sys.argv) > 1 else ""
    if not app:
        return 1

    data = json.loads(
        subprocess.check_output(
            [
                "bash",
                "-lc",
                "~/.config/eww/scripts/mako-notifications.sh --no-icons 2>/dev/null",
            ],
            stderr=subprocess.DEVNULL,
        )
    )
    groups = []
    seen = set()
    for bucket in ("today", "yesterday", "older"):
        for item in data.get(bucket, []) or []:
            if not (item.get("group_control") or item.get("group_count", 1) == 1):
                continue
            key = item.get("group_key") or item.get("app")
            if key in seen:
                continue
            seen.add(key)
            groups.append(item)
    index = next((i for i, item in enumerate(groups) if item.get("app") == app), None)
    if index is None:
        return 1

    desktop = Atspi.get_desktop(0)
    eww = next(
        (
            desktop.get_child_at_index(i)
            for i in range(desktop.get_child_count())
            if desktop.get_child_at_index(i).get_name() == "eww"
        ),
        None,
    )
    if eww is None:
        return 1
    panel = next(
        (
            eww.get_child_at_index(i)
            for i in range(eww.get_child_count())
            if eww.get_child_at_index(i).get_name() == "Eww - panel"
        ),
        None,
    )
    if panel is None:
        return 1

    top_y = []

    def walk(node):
        try:
            role = node.get_role_name()
            ext = node.get_extents(Atspi.CoordType.SCREEN)
            count = node.get_child_count()
        except Exception:
            return
        if role == "button" and ext.width > 300 and ext.x >= 0:
            parent = node.get_parent()
            if parent is not None:
                pe = parent.get_extents(Atspi.CoordType.SCREEN)
                top_y.append(pe.y)
        for i in range(min(count, 50)):
            try:
                walk(node.get_child_at_index(i))
            except Exception:
                pass

    walk(panel)
    tops = sorted(set(y for y in top_y if y >= 0))
    if index >= len(tops):
        return 1
    print(tops[index])
    return 0


if __name__ == "__main__":
    sys.exit(main())
