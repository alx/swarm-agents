#!/usr/bin/env bash
# Run on lamai270. Use a user service for an SSH forward to fami's loopback API.
set -euo pipefail
cd "$(dirname "$0")"
unit=lamai-inkling-tunnel.service
if [[ ${1:-} == --ornith ]]; then
    swarm nodes replace fami http://100.116.97.99:8082/v1 ornith-9b
    swarm service inkling disable
    exit
fi
swarm service inkling enable
systemctl --user restart "$unit"
for i in {1..15}; do
    if systemctl --user is-active --quiet "$unit" && model=$(python3 -I inkling-id.py 18082); then
        exec swarm nodes replace fami http://127.0.0.1:18082/v1 "$model"
    fi
    sleep 2
done
echo "Check SSH key login to alx@100.116.97.99 and journalctl --user -u $unit" >&2
exit 1
