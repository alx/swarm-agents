#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export HOME=$(mktemp -d)
trap 'rm -rf "$HOME"' EXIT
export PATH="$HOME:$PATH" SWARM_PROVIDER=gpu-host GIT_CONFIG_NOSYSTEM=1
mkdir -p "$HOME/.pi/agent"
echo '{"providers":{"gpu-host":{"baseUrl":"http://gpu-host:8081/v1"}}}' > "$HOME/.pi/agent/models.json"
printf '#!/bin/sh\nexit 1\n' > "$HOME/pi"
chmod +x "$HOME/pi"
./install.sh --install
s=$HOME/.local/share/lamai-swarm/swarm
r=$HOME/repo
git init -q "$r"
echo old > "$r/a.txt"
git -C "$r" add .
git -C "$r" -c user.email=test@example.com -c user.name=test commit -qm init
"$s" add "$r" change a.txt
./install.sh --upgrade
"$s" list | grep '1 queued'
if "$s" approve 1; then exit 1; fi
# Replace only the inference boundary inside the disposable installation.
python3 - "$s" <<'PY'
from pathlib import Path
import sys
p=Path(sys.argv[1])
s=p.read_text()
p.write_text(s[:s.index('def ask(')]+'def ask(prompt): return os.environ["ANSWER"]\n'+s[s.index('def save('):])
PY
if ANSWER='Tool result: fake' "$s" run; then exit 1; fi
"$s" list | grep paused-queued
"$s" replan 1
ANSWER='{"path":"a.txt","evidence":"old","diagnosis":"Old value present","changes":["Replace old with new"],"tests":["Check file contains new"]}' "$s" run
"$s" approve 1
if ANSWER='[{"path":"../outside","old":"old","new":"new"}]' "$s" run; then exit 1; fi
"$s" retry 1
ANSWER='[{"path":"a.txt","old":"old","new":"new"}]' "$s" run
grep -qx old "$r/a.txt"
grep -qx new "$HOME"/repo-*/a.txt
"$s" list | grep '1 review'
