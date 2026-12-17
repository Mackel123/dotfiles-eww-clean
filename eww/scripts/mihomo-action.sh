#!/bin/bash
# Privileged Mihomo actions.  pkexec must execute root-owned programs, not this
# user-owned script (pkexec refuses user-writable helpers and exits immediately).
set -u
action="${1:-}"
arg="${2:-}"

fail() { notify-send "Mihomo" "Operation cancelled or failed" >/dev/null 2>&1 || true; exit 1; }

case "$action" in
  update)
    if pkexec /usr/bin/mihomo-webui-setup update --strict; then
      systemctl reload mihomo || true
      notify-send "Mihomo" "Subscription updated" >/dev/null 2>&1 || true
    else
      fail
    fi
    ;;
  tun)
    case "$arg" in enable|disable) ;; *) fail ;; esac
    if [ "$arg" = enable ]; then msg="TUN enabled"; else msg="TUN disabled"; fi
    if pkexec /usr/bin/mihomo-webui-setup tun "$arg" --yes; then
      systemctl reload mihomo || true
      notify-send "Mihomo" "$msg" >/dev/null 2>&1 || true
    else
      fail
    fi
    ;;
  mode)
    case "$arg" in global|rule|direct) ;; *) fail ;; esac
    PYMODE=$(cat <<'PY'
import json, sys, urllib.request, yaml
cfg = yaml.safe_load(open("/etc/mihomo/config.yaml", encoding="utf-8")) or {}
secret = cfg.get("secret", "")
controller = cfg.get("external-controller", "127.0.0.1:9090")
if controller.startswith("0.0.0.0:"):
    controller = "127.0.0.1:" + controller.split(":")[-1]
elif controller.startswith("[::]:"):
    controller = "127.0.0.1:" + controller.split(":")[-1]
if not secret:
    raise SystemExit(3)
data = json.dumps({"mode": sys.argv[1]}).encode("utf-8")
req = urllib.request.Request(
    f"http://{controller}/configs",
    data=data,
    method="PATCH",
    headers={"Authorization": f"Bearer {secret}", "Content-Type": "application/json"},
)
urllib.request.urlopen(req, timeout=10).read()
PY
)
    if pkexec /usr/bin/python3 -c "$PYMODE" "$arg"; then
      case "$arg" in global) msg="Switched to Global";; rule) msg="Switched to Rule";; direct) msg="Switched to Direct";; esac
      notify-send "Mihomo" "$msg" >/dev/null 2>&1 || true
    else
      fail
    fi
    ;;
  *) fail ;;
esac
