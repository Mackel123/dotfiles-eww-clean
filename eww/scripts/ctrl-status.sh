#!/bin/bash
wifi=$(nmcli -t -f WIFI g 2>/dev/null | head -1); [ "$wifi" = "enabled" ] || wifi="disabled"
dnd=$(makoctl mode 2>/dev/null | grep -q do-not-disturb && echo "on" || echo "off")
mihomo=$(systemctl is-active mihomo 2>/dev/null | head -1)
[ -n "$mihomo" ] || mihomo="inactive"
net_enabled=$(nmcli networking 2>/dev/null); [ -n "$net_enabled" ] || net_enabled="disabled"
net_active="no"; net_type=""; net_conn=""
line=$(nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status 2>/dev/null | awk -F: '$2!="loopback" && $3 ~ /^connected/ {print; exit}')
if [ -n "$line" ]; then
  net_active="yes"
  net_type=$(printf '%s' "$line" | cut -d: -f2)
  net_conn=$(printf '%s' "$line" | cut -d: -f4-)
fi
mic_muted=$(wpctl get-volume @DEFAULT_AUDIO_SOURCE@ 2>/dev/null | grep -q '\[MUTED\]' && echo on || echo off)
sink_muted=$(wpctl get-volume @DEFAULT_AUDIO_SINK@ 2>/dev/null | grep -q '\[MUTED\]' && echo on || echo off)
if [ -r /sys/firmware/acpi/platform_profile ]; then
  power_profile=$(cat /sys/firmware/acpi/platform_profile 2>/dev/null)
  [ "$power_profile" = "low-power" ] && power_profile="power-saver"
else
  power_profile=$(timeout 1 powerprofilesctl get 2>/dev/null)
fi
[ -n "$power_profile" ] || power_profile="balanced"
keep_awake=$(pgrep -f '^systemd-inhibit --what=idle:sleep --who=eww' >/dev/null 2>&1 && echo on || echo off)
matugen_mode=$(cat "$HOME/.cache/eww-matugen-mode" 2>/dev/null)
case "$matugen_mode" in light|dark|smart|default) ;; *) matugen_mode="default" ;; esac
localsend=$(pgrep -f 'localsend_app' >/dev/null 2>&1 && echo active || echo inactive)
dnd_night=$(systemctl --user is-enabled eww-dnd-night-on.timer 2>/dev/null | head -1)
[ "$dnd_night" = "enabled" ] && dnd_night="on" || dnd_night="off"
dnd_timer=""
if [ -f "$HOME/.cache/eww-dnd-timer.json" ]; then
  until=$(jq -r '.until // 0' "$HOME/.cache/eww-dnd-timer.json" 2>/dev/null)
  remaining=$(( ${until:-0} - $(date +%s) ))
  [ "$remaining" -gt 0 ] && dnd_timer=$(( (remaining + 59) / 60 ))
fi
jq -cn --arg wifi "$wifi" --arg dnd "$dnd" --arg mihomo "$mihomo" \
  --arg net_enabled "$net_enabled" --arg net_active "$net_active" \
  --arg net_type "$net_type" --arg net_conn "$net_conn" \
  --arg mic_muted "$mic_muted" --arg sink_muted "$sink_muted" \
  --arg power_profile "$power_profile" --arg keep_awake "$keep_awake" \
  --arg matugen_mode "$matugen_mode" --arg localsend "$localsend" \
  --arg dnd_night "$dnd_night" --arg dnd_timer "$dnd_timer" \
  '{wifi:$wifi,dnd:$dnd,mihomo:$mihomo,net_enabled:$net_enabled,net_active:$net_active,net_type:$net_type,net_conn:$net_conn,mic_muted:$mic_muted,sink_muted:$sink_muted,power_profile:$power_profile,keep_awake:$keep_awake,matugen_mode:$matugen_mode,localsend:$localsend,dnd_night:$dnd_night,dnd_timer:$dnd_timer}'
