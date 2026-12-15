#!/usr/bin/env bash
# Run on lamai270. Use a user service for an SSH forward to fami's loopback API.
set -euo pipefail
unit=lamai-inkling-tunnel.service
if [[ ${1:-} == --ornith ]]; then
    swarm nodes replace fami http://100.116.97.99:8082/v1 ornith-9b
    systemctl --user stop "$unit" || true
    exit
fi
if ! systemctl --user is-active --quiet "$unit"; then
    systemd-run --user --collect --unit="$unit" --property=Restart=on-failure --property=RestartSec=10         /usr/bin/ssh -NT -o BatchMode=yes -o ExitOnForwardFailure=yes -o ServerAliveInterval=20         -o ServerAliveCountMax=3 -L 127.0.0.1:18082:127.0.0.1:8080 alx@100.116.97.99
fi
url=http://127.0.0.1:18082/v1
for i in {1..15}; do
    if systemctl --user is-active --quiet "$unit" && data=$(curl --max-time 4 -fsS "$url/models" 2>/dev/null); then
        model=$(python3 -c 'import sys,json
ids=[m["id"] for m in json.load(sys.stdin)["data"] if "inkling" in m["id"].lower()]
if len(ids)!=1: raise SystemExit("Expected one Inkling model. Check the service catalog.")
print(ids[0])' <<<"$data")
        exec swarm nodes replace fami "$url" "$model"
    fi
    sleep 2
done
echo "Check SSH key login to alx@100.116.97.99 and journalctl --user -u $unit" >&2
exit 1
