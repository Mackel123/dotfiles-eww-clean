#!/bin/bash
source "$HOME/.config/eww/secrets.conf" 2>/dev/null
API_KEY="${DEEPSEEK_API_KEY:-}"
[ -z "$API_KEY" ] && { echo '{"ok":false,"error":"DEEPSEEK_API_KEY is not set"}'; exit 0; }
resp=$(curl -s --noproxy '*' --max-time 8 -H "Authorization: Bearer $API_KEY" "https://api.deepseek.com/user/balance")
echo "$resp" | jq --argjson ts "$(date +%s)" 'if .balance_infos and (.balance_infos | length > 0) then .balance_infos[0] as $b | {ok: true, currency: $b.currency, total: ($b.total_balance | tonumber), granted: ($b.granted_balance | tonumber), topped_up: ($b.topped_up_balance | tonumber), available: .is_available, updated: $ts} else {ok: false, error: (.error.message // "query failed")} end' 2>/dev/null || echo '{"ok":false,"error":"parse failed"}'
