#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "$0")" && pwd)
repo=$(realpath -e -- "$1")
batch=$(swarm missions start "$repo" "$root/airbus-missions.json")
[[ $batch =~ ^[0-9]+$ ]] || { echo "Expected a batch ID, got $batch" >&2; exit 1; }
echo "Batch $batch"
echo "Resume with swarm missions run $batch"
echo "Read with swarm missions show $batch"
if ! swarm missions run "$batch"; then
    swarm missions show "$batch"
    exit 1
fi
swarm missions show "$batch"
echo "Optional synthesis: swarm synthesize $batch"
