#!/usr/bin/env bash
# Foreground only, no service changes or downloads.
set -euo pipefail
server="$HOME/bin/llama-server"
model="$HOME/Documents/models/llm/Ornith-1.5-9B-q4_k_m.gguf"
[[ -x "$server" && -r "$model" ]] || { echo "Check llama-server and Ornith paths" >&2; exit 1; }
ip=$(tailscale ip -4)
[[ "$ip" == 100.116.97.99 ]] || { echo "Unexpected Tailscale address" >&2; exit 1; }
echo "Only continue if tailnet policy restricts port 8082 to trusted clients."
[[ ${1:-} == --start ]] || { echo 'Preview only. Use bash fami-start.sh --start'; exit 0; }
exec "$server" --host "$ip" --port 8082 --model "$model" --alias ornith-9b --ctx-size 8192 --n-gpu-layers 99 --parallel 1
