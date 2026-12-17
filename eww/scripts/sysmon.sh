#!/bin/bash
read -r _ u n s i w irq sirq _ < /proc/stat; t1=$((u+n+s+i+w+irq+sirq)); id1=$((i+w)); sleep 0.3
read -r _ u n s i w irq sirq _ < /proc/stat; t2=$((u+n+s+i+w+irq+sirq)); id2=$((i+w))
cpu=$(( (100*(t2-t1 - (id2-id1))) / (t2-t1) ))
gpu=$(nvidia-smi --query-gpu=utilization.gpu --format=csv,noheader,nounits 2>/dev/null || echo 0)
mem=$(free | awk '/Mem:/{printf "%.0f", $3/$2*100}')

top3=$(ps -eo comm=,pcpu= --sort=-pcpu --no-headers 2>/dev/null | head -3 \
  | awk '{pct=$NF; $NF=""; name=$0; sub(/^[ \t]+/,"",name); sub(/[ \t]+$/,"",name); printf "%s\t%s\n", name, pct}' \
  | jq -R -s 'split("\n") | map(select(. != "") | (split("\t") | {name: .[0], cpu: .[1]}))')

jq -cn --argjson cpu "$cpu" --argjson gpu "$gpu" --argjson mem "$mem" --argjson top3 "$top3" \
  '{cpu:$cpu, gpu:$gpu, mem:$mem, top3:$top3, segments:[range(0;20)]}'
