#!/usr/bin/env bash
# Swarm agents. Install in a new private directory. No sudo or package downloads.
set -euo pipefail
umask 077
D="$HOME/.local/share/lamai-swarm"
U="$HOME/.config/systemd/user"
N=lamai-swarm
case ${1:---dry-run} in
--rollback)
  [[ -f "$D/.owned-v1" ]] || { echo "No managed installation"; exit 1; }
  if [[ -e "$U/$N.timer" || -e "$U/$N.service" ]]; then
    for f in "$U/$N.timer" "$U/$N.service"; do
      [[ ! -e "$f" ]] || grep -qx '# lamai-swarm managed v1' "$f" || exit 1
    done
    systemctl --user disable --now "$N.timer"
    systemctl --user stop "$N.service"
    rm -f "$U/$N.timer" "$U/$N.service"
    systemctl --user daemon-reload
  fi
  exec 9>"$D/worker.lock"
  flock -n 9 || { echo "Worker busy; retry after it finishes"; exit 1; }
  if [[ -f "$U/lamai-swarm-update.timer" ]] && grep -qx '# managed by swarm-agents update.py' "$U/lamai-swarm-update.timer"; then
    systemctl --user disable --now lamai-swarm-update.timer
    systemctl --user stop lamai-swarm-update.service
  fi
  dest="$D.saved-$(date +%s)"
  [[ ! -e "$dest" ]]
  mv "$D" "$dest"
  echo "Archived state in $dest. Git worktrees and branches remain in place."
  exit;;
--dry-run|--install|--upgrade|--enable-timer) ;;
*) echo 'Use --dry-run (default), --install, --enable-timer or --rollback'; exit 2;;
esac
for x in pi git python3; do command -v "$x"; done
python3 -I -c 'import sqlite3,sys; assert sys.version_info >= (3,9)'
[[ -r "$HOME/.pi/agent/models.json" ]]
echo "Private worker: $D/swarm. Local routing with optional routes.json. No changes to Pi or Herdr."
if [[ ${1:-} == --enable-timer ]]; then
  [[ -f "$D/.owned-v1" && -f "$D/probe-qwen4-ok" ]] || { echo "Install and run swarm probe first"; exit 1; }
  mkdir -p "$U"
  for f in "$U/$N.timer" "$U/$N.service"; do
    [[ ! -e "$f" && ! -L "$f" ]] || { echo "Unit exists. Check systemctl --user status $N.timer"; exit 1; }
  done
  pi_dir=$(dirname "$(type -P pi)")
  node_dir=$(dirname "$(type -P node || echo /usr/bin/node)")
  [[ $pi_dir =~ ^/[a-zA-Z0-9._/-]+$ && $node_dir =~ ^/[a-zA-Z0-9._/-]+$ ]]
  set -C
  cat > "$U/$N.service" <<EOF
# lamai-swarm managed v1
[Unit]
Description=Process one approved or research step
[Service]
Type=oneshot
Environment=PATH=$pi_dir:$node_dir:/usr/local/bin:/usr/bin:/bin
ExecStart=%h/.local/share/lamai-swarm/swarm run
UMask=0077
Nice=10
MemoryMax=1G
TimeoutStartSec=15min
NoNewPrivileges=yes
EOF
  cat > "$U/$N.timer" <<EOF
# lamai-swarm managed v1
[Unit]
Description=Poll lamai swarm queue
[Timer]
OnActiveSec=1min
OnUnitInactiveSec=2min
[Install]
WantedBy=timers.target
EOF
  systemctl --user daemon-reload
  systemctl --user enable --now "$N.timer"
  exit
fi
[[ ${1:-} == --install || ${1:-} == --upgrade ]] || exit 0
provider=${SWARM_PROVIDER:-}
if [[ -f "$D/provider" ]]; then
  provider=$(cat "$D/provider")
fi
[[ "$provider" =~ ^[a-zA-Z0-9._-]+$ ]] || { echo "Set SWARM_PROVIDER to your Pi provider alias (same as worker host)"; exit 1; }
if [[ ! -f "$D/.owned-v1" ]]; then
  [[ ! -e "$D" && ! -L "$D" ]] || { echo "Refusing to overwrite $D"; exit 1; }
  mkdir -p "$D"
  touch "$D/.owned-v1"
fi
exec 9>"$D/worker.lock"
flock -n 9 || { echo "Worker busy; retry when idle"; exit 1; }
candidate=$(mktemp "$D/.upgrade.XXXXXXXX")
trap 'rm -f "$candidate"' EXIT
cat "$(dirname "$0")/swarm.py" > "$candidate"
if [[ ! -e "$D/provider" ]]; then printf '%s\n' "$provider" > "$D/provider"; fi
chmod 700 "$candidate"
"$candidate" help
helper="$(dirname "$0")/update.py"
if [[ -f "$helper" ]]; then
  install -m 700 "$helper" "$D/update.py.new"
  mv -f "$D/update.py.new" "$D/update.py"
fi
if [[ -f "$D/swarm" ]]; then
  if cmp -s "$candidate" "$D/swarm"; then echo 'Already up to date'; exit 0; fi
  backup=$(mktemp "$D/swarm.backup.XXXXXXXX")
  cp -p "$D/swarm" "$backup"
  echo "Previous executable saved as $backup"
fi
rm -f "$D/probe-qwen4-ok" "$D/installed.sha"
mv -f "$candidate" "$D/swarm"
echo "Installed. Next: $D/swarm probe"
