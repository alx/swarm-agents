#!/usr/bin/env bash
# Run as alx on fami-1. Reuse the generated PolyStrata launcher and user unit.
set -euo pipefail
cd "$(dirname "$0")"
action=${1:---check}
unit=polystrata.service
base="$HOME/PolyStrata"
rel=PolyStrata/terminal/run-inkling-ud-q2_k_xl.sh
ctl() { systemctl --user "$@"; }
if [[ "$action" == --ornith ]]; then
    ctl disable --now "$unit"
    exec bash ./fami-ornith.sh --start
fi
case "$action" in
    --prepare|--check|--start|--enable) ;;
    *) echo 'Use --prepare, --check, --start, --enable or --ornith'; exit 2 ;;
esac
ctl show "$unit" -p ExecStart --value | grep -F "$base/$rel" >/dev/null || {
    echo 'Unexpected user service command. Check systemctl --user cat polystrata.service'; exit 1; }
if ctl is-active --quiet "$unit"; then
    python3 -I inkling-id.py 8083
    if [[ "$action" == --enable ]]; then ctl enable "$unit"; fi
    exit 0
fi
python3 - <<'PORT'
import socket
with socket.socket() as sock:
    try: sock.bind(('127.0.0.1',8083))
    except OSError: raise SystemExit('Loopback port 8083 unavailable. No changes made.')
PORT
root="$base/PolyStrata"
marker="$root/.swarm-inkling-8083"
if [[ "$action" == --prepare ]]; then
    [[ ! -L "$base" && ! -L "$root" ]] || { echo 'Refusing to alter a linked installation'; exit 1; }
    if [[ ! -e "$root" ]]; then
        mkdir -p "$base"
        git clone --depth 1 https://github.com/simplexai-labs/PolyStrata.git "$root"
    fi
    [[ -x "$root/setup.sh" ]] || { echo "Missing $root/setup.sh"; exit 1; }
    models="${INKLING_MODELS_DIR:-$HOME/Models/PolyStrata}"
    [[ "$models" == /* ]] || { echo 'INKLING_MODELS_DIR must be absolute'; exit 1; }
    mkdir -p -- "$models"
    echo "Persistent model storage: $models"
    df -h -- "$models"
    (cd "$root" && ./setup.sh --setup --family inkling --model UD-Q2_K_XL --models-dir "$models" --port 8083 --no-start)
    [[ -x "$base/$rel" ]] || { echo "Missing expected launcher $base/$rel"; exit 1; }
    touch "$marker"
    echo 'Prepared Inkling on 127.0.0.1:8083. Run bash fami-start.sh --enable'
    exit 0
fi
if [[ ! -x "$base/$rel" || ! -f "$marker" ]]; then
    echo 'Run bash fami-start.sh --prepare first. The retired installation is left untouched.'
    exit 1
fi
echo "Launcher: $base/$rel"
[[ "$action" != --check ]] || exit 0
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
    if python3 -I inkling-id.py 8083 2>/dev/null; then
        if [[ "$action" == --enable ]]; then ctl enable "$unit"; fi
        echo 'Ready for lamai270 probe.'
        exit 0
    fi
    ctl is-failed --quiet "$unit" && break
    sleep 5
done
restore
