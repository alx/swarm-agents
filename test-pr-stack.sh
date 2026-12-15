#!/usr/bin/env bash
# Exercise the exact cumulative snapshots of alx/swarm-agents PRs 3 through 12.
set -euo pipefail
umask 077
usage() {
  cat <<'HELP'
Run inside the swarm-agents clone:
  bash test-pr-stack.sh                         # offline tests if commits are cached
  bash test-pr-stack.sh --through 6             # test #3 through #6
  bash test-pr-stack.sh --install               # install last revision after all pass
  bash test-pr-stack.sh --install --probe       # also call the configured live backend
No checkout, merge, push, timer changes or queued jobs are run on the real worker.
Use only these trusted snapshots. The temporary HOME is not a security sandbox.
HELP
}
through=12
install=0
probe=0
while (($#)); do
  case "$1" in
    --through) through=${2:?supply a PR number}; shift ;;
    --install) install=1 ;;
    --probe) probe=1 ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
  esac
  shift
done
[[ $through =~ ^([3-9]|1[012])$ ]] || { echo 'Choose #3 through #12' >&2; exit 2; }
(( !probe || install )) || { echo '--probe requires --install' >&2; exit 2; }
export GIT_NO_REPLACE_OBJECTS=1
root=$(git rev-parse --show-toplevel)
cd "$root"
for tool in git tar python3 flock timeout; do command -v "$tool" >/dev/null; done
runtime="$HOME/.local/share/lamai-swarm"
if ((install)); then
  command -v pi >/dev/null || { echo 'Pi is missing from PATH' >&2; exit 1; }
  [[ -f "$runtime/.owned-v1" && -s "$runtime/provider" ]] ||
    { echo 'Expected an existing managed installation with a provider' >&2; exit 1; }
  if systemctl --user is-active --quiet lamai-swarm.timer 2>/dev/null; then
    echo 'Pause the active timer before live upgrade: systemctl --user stop lamai-swarm.timer' >&2
    exit 1
  fi
fi
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
logs=$(mktemp -d "${TMPDIR:-/tmp}/swarm-pr-results.XXXXXXXX")
echo "Detailed logs: $logs"
stage="$tmp/home"
mkdir -p "$stage/.pi/agent" "$stage/bin"
echo '{"providers":{"gpu-host":{"baseUrl":"http://gpu-host:8081/v1"}}}' > "$stage/.pi/agent/models.json"
printf '#!/bin/sh\nexit 1\n' > "$stage/bin/pi"
chmod 700 "$stage/bin/pi"
worker="$stage/.local/share/lamai-swarm/swarm"
isolated() {
  env -i HOME="$stage" PATH="$stage/bin:$PATH" LANG=C.UTF-8 SWARM_PROVIDER=gpu-host \
    TMPDIR="$tmp" GIT_CONFIG_NOSYSTEM=1 timeout 180 "$@"
}
previous=''
while read -r number sha label; do
  ((number <= through)) || break
  printf '#%s  %.10s  %s ... ' "$number" "$sha" "$label"
  log="$logs/pr-$number.log"
  if ! git cat-file -e "$sha^{commit}" 2>/dev/null; then
    git fetch --no-tags origin "refs/pull/$number/head" >> "$log" 2>&1 ||
      { echo "FETCH FAILED ($log)" >&2; exit 1; }
  fi
  git cat-file -e "$sha^{commit}" || { echo "Missing pinned commit $sha" >&2; exit 1; }
  if [[ -n $previous ]]; then
    git merge-base --is-ancestor "$previous" "$sha" ||
      { echo 'Missing ancestry. Use a full clone.' >&2; exit 1; }
  fi
  previous=$sha
  src="$tmp/revision-$number"
  mkdir "$src"
  git archive "$sha" install.sh swarm.py tests | tar -xf - -C "$src"
  # A separate shell preserves errexit inside the test sequence.
  if ! (
    cd "$src"
    isolated bash -eu -o pipefail -c '
      bash -n install.sh
      python3 -m py_compile swarm.py
      ./install.sh --upgrade
      cmp swarm.py "$1"
      if [[ $2 == 3 ]]; then
        git init -q "$HOME/fixture"
        echo marker > "$HOME/fixture/example.txt"
        git -C "$HOME/fixture" add example.txt
        git -C "$HOME/fixture" -c user.name=Fixture -c user.email=test@example.com commit -qm fixture
        "$1" add "$HOME/fixture" marker example.txt
      fi
      "$1" list | grep -F "1 queued $HOME/fixture"
      bash tests/smoke.sh
      if [[ $2 -ge 4 ]]; then python3 tests/routes.py; fi
    ' test "$worker" "$number"
  ) >> "$log" 2>&1; then
    echo "FAILED ($log)" >&2
    tail -n 25 "$log" >&2
    exit 1
  fi
  echo PASS
  echo "$number $sha PASS" >> "$logs/summary.txt"
done <<'REVISIONS'
3 8582abb964c152e75d9c0607023576ef1b3cce06 swarm/review-policy
4 f2062ff12e1450919ff89a96f4712f7901329de4 swarm/backend-fallback
5 03cce87b3ccff1bc8102481e102244e3a934d40c swarm/metrics
6 59bf5027cef12fc689191421bff3a26a84ffe292 swarm/verify
7 ba679ada4306eaf526887bfaee125791a9e53657 swarm/project-memory
8 4f2d9e3091623997b446ebe478ed029a0f24a70d swarm/explore
9 332aba0cb64221488dabf43b31fe2c9aa59dcd1a swarm/dashboard
10 4c98fad55b2198974dc3305de4797fce9f77d274 swarm/route-cli
11 f45c76312060897736252d59deb4cac3afb5b0a7 swarm/outage-backoff
12 84f76fc709b9b47dd6558603714560d77b1f06b4 swarm/cloud-limit
REVISIONS
echo "Passed through #$through. Summary: $logs/summary.txt"
if ((install)); then
  bash "$src/install.sh" --upgrade
  cmp "$worker" "$runtime/swarm"
  echo "Installed cumulative #$through ($previous). Your Git checkout is unchanged."
  "$runtime/swarm" list
  if ((probe)); then "$runtime/swarm" probe; fi
else
  echo 'Test only. Your installed worker was left unchanged.'
fi
