#!/bin/bash
# Mako mode 'panel-open': keep notifications in history (Eww panel can show
# them) but suppress the popup while the Eww notification/control panel is open.
export PATH="$HOME/.local/bin:$PATH"
CONFIG="$HOME/.config/eww"
requested="${1:-auto}"

# makoctl reload resets all active modes. Remember the modes other than the
# panel-open mode so reloading the theme/config does not silently turn DND off.
modes=$(makoctl mode 2>/dev/null | grep -vx 'default' | grep -vx 'panel-open' || true)
makoctl reload >/dev/null 2>&1 || true

while IFS= read -r mode; do
  [ -n "$mode" ] || continue
  makoctl mode -a "$mode" >/dev/null 2>&1 || true
done <<< "$modes"

case "$requested" in
  open) panel_open=1 ;;
  close) panel_open=0 ;;
  auto)
    if eww --no-daemonize --config "$CONFIG" active-windows 2>/dev/null | grep -q '^panel:'; then
      panel_open=1
    else
      panel_open=0
    fi
    ;;
  *) panel_open=0 ;;
esac

if [ "$panel_open" = 1 ]; then
  makoctl mode -a panel-open >/dev/null 2>&1 || true
else
  makoctl mode -r panel-open >/dev/null 2>&1 || true
fi
