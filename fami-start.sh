#!/usr/bin/env bash
# Run as alx on fami-1. Reuse the generated PolyStrata launcher and user unit.
set -euo pipefail
cd "$(dirname "$0")"
action=${1:---check}
unit=polystrata.service
base="$HOME/PolyStrata"
rel=PolyStrata/terminal/run-inkling-ud-q2_k_xl.sh
retired="$HOME/.PolyStrata.retired"
ctl() { systemctl --user "$@"; }
if [[ "$action" == --ornith ]]; then
    ctl stop "$unit"
    exec bash ./fami-ornith.sh --start
fi
[[ "$action" == --check || "$action" == --start || "$action" == --enable ]] || { echo 'Use --check, --start, --enable or --ornith'; exit 2; }
src="$base"
if [[ ! -e "$base" && ! -L "$base" && -x "$retired/$rel" ]]; then src="$retired"; fi
if [[ ! -x "$src/$rel" ]]; then
    echo "Missing executable $base/$rel. Ornith has not been stopped."
    echo 'Generate the Inkling UD-Q2_K_XL launcher with PolyStrata setup first.'
    exit 1
fi
echo "Launcher: $src/$rel"
ctl show "$unit" -p ExecStart --value | grep -F "$base/$rel" >/dev/null || {
    echo 'Unexpected user service command. Check systemctl --user cat polystrata.service'; exit 1; }
weights=$(find -L "$src" "$HOME/Models" "$HOME/Documents/models" "$HOME/.cache/huggingface"     "$HOME/.local/share/polystrata" -iname '*inkling*q2*k*xl*.gguf' -type f -size +1G -print -quit 2>/dev/null || :)
if [[ -z "$weights" && -n "${INKLING_GGUF:-}" && -f "$INKLING_GGUF" && $(stat -Lc %s "$INKLING_GGUF") -gt 1073741824 ]]; then
    weights="$INKLING_GGUF"
fi
[[ -n "$weights" ]] || { echo 'No Inkling Q2_K_XL weights found. Set INKLING_GGUF to the installed file. Ornith untouched.'; exit 1; }
echo "Weights candidate: $weights"
if [[ "$src" != "$base" ]]; then echo "Start will link $base to $src for the original service paths."; fi
[[ "$action" == --start || "$action" == --enable ]] || exit 0
if [[ "$src" != "$base" ]]; then ln -sT "$src" "$base"; fi
# Stop only the exact foreground Ornith server, never other llama-server processes.
stopped=$(python3 - <<'PY'
import os, signal, pathlib, select
home=pathlib.Path.home()
for path in pathlib.Path('/proc').glob('[0-9]*'):
    try:
        if path.stat().st_uid!=os.getuid(): continue
        fd=os.pidfd_open(int(path.name))
        if (path/'exe').resolve()!=(home/'bin/llama-server').resolve(): continue
        a=(path/'cmdline').read_bytes().decode().strip(chr(0)).split(chr(0))
        opts={'--model':str(home/'Documents/models/llm/Ornith-1.5-9B-q4_k_m.gguf'),
              '--alias':'ornith-9b','--port':'8082','--host':'100.116.97.99'}
        if not all([k,v] in [a[i:i+2] for i in range(len(a))] for k,v in opts.items()): continue
        signal.pidfd_send_signal(fd,signal.SIGTERM)
        if not select.select([fd],[],[],60)[0]: raise SystemExit('Ornith still stopping')
        print('yes')
        break
    except (FileNotFoundError,PermissionError,ProcessLookupError): continue
    finally:
        if 'fd' in locals(): os.close(fd); del fd
PY
)
restore() {
    echo 'Inkling failed. Inspect journalctl --user -u polystrata.service -n 60'
    if [[ "$stopped" == yes ]]; then
        ctl stop "$unit"
        echo 'Restoring Ornith on 8082 in the foreground.'
        exec bash ./fami-ornith.sh --start
    fi
    exit 1
}
ctl start "$unit" || restore
for i in {1..120}; do
    if curl -fsS --max-time 3 http://127.0.0.1:8080/v1/models 2>/dev/null |
        python3 -c 'import json,sys; ids=[x["id"] for x in json.load(sys.stdin)["data"] if "inkling" in x["id"].lower()]; assert ids; print("Listed:",*ids)' 2>/dev/null; then
        if [[ "$action" == --enable ]]; then ctl enable "$unit"; fi
        echo 'Ready for lamai270 probe.'
        exit 0
    fi
    ctl is-failed --quiet "$unit" && break
    sleep 5
done
restore
