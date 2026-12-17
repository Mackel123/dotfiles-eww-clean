#!/bin/bash
# NetworkManager actions for the wired control-center menu.
case "${1:-}" in
  disconnect)
    dev=$(nmcli -t -f DEVICE,TYPE,STATE device status 2>/dev/null | awk -F: '$2!="loopback" && $3 ~ /^connected/ {print $1; exit}')
    [ -n "$dev" ] && nmcli device disconnect "$dev"
    ;;
  toggle-net)
    if [ "$(nmcli networking 2>/dev/null)" = "enabled" ]; then
      nmcli networking off
    else
      nmcli networking on
    fi
    ;;
  info)
    (nmcli device show 2>/dev/null | zenity --text-info --title="Connection information" --width=680 --height=440 --font="Maple Mono 10") >/dev/null 2>&1 &
    ;;
  vpn)
    mapfile -t vpns < <(nmcli -t -f NAME connection show --type vpn 2>/dev/null | cut -d: -f1)
    if [ "${#vpns[@]}" -eq 0 ]; then
      (zenity --info --title="VPN connections" --text="没有配置的 VPN connections" --width=340) >/dev/null 2>&1 &
    else
      choice=$(printf '%s\n' "${vpns[@]}" | zenity --list --title="VPN connections" --column="VPN" --width=340 --height=300 2>/dev/null)
      [ -n "$choice" ] && nmcli connection up "$choice"
    fi
    ;;
  edit)
    nm-connection-editor
    ;;
esac
