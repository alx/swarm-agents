# Outcome-measurement pilot (offline)

Audit follow-ups T006, T041–T046. A single-file, offline ledger for recording
independently reviewed agent attempts, so later decisions have real outcome
data. It is **not** a service, **not** wired into the worker, and requires
**no** queue schema migration. Nothing here dispatches a job or computes
savings from fixtures.

## What it records

One record per independently reviewed attempt, stored exactly once:

| Field | Meaning | Rules |
| --- | --- | --- |
| `--attempt-id` | stable ID (e.g. `2026-12-19-job-14-r1`) | required; duplicates are refused |
| `--job` / `--revision` | queue job and the pinned base revision | required |
| `--route` | model or route that ran (e.g. `gpu/qwen4`) | required |
| `--category` | task category (`audit`, `research`, ...) | required |
| `--verdict` | `accepted`, `rework` or `rejected` from human review | required; never derived |
| `--evidence-id` | nonsecret reference to the review evidence | optional; missing counts as a data gap |
| `--minutes-steering/-reviewing/-fixing` | founder minutes | optional; unknown stays unknown, never 0 |
| `--estimate-eur` | provider estimate | optional; kept separate from charges |
| `--charge-eur` | reconciled charge | optional; kept separate from estimates |

`record-delivery` stores delivery events (merges, CI green, deploys,
inference success) in a separate cohort. A merge, CI green or inference
success is **not** an acceptance; only a recorded verdict on an agent attempt
counts. The tool never infers a job or project mapping from timestamps.

The ledger is a JSON file, owner-only (`0700` dir, `0600` file), default at
`$HOME/.local/share/swarm-outcome-pilot/ledger.json` (override with
`--ledger` or `OUTCOME_PILOT_LEDGER`). It is outside the installed Swarm
state directory. Only the fields above are stored; unknown options are
rejected so prompts, raw outputs or secrets cannot land in the ledger by
accident. Do not put secrets in free-text fields either.

## Copy-paste: record one ordinary job

```sh
python3 tools/outcome_pilot.py record \
  --attempt-id 2026-12-19-job-14-r1 \
  --job 14 --revision <base-sha> --route gpu/qwen4 \
  --category audit --verdict accepted \
  --evidence-id event-77 \
  --minutes-steering 10 --minutes-reviewing 20 --minutes-fixing 0 \
  --estimate-eur 1.50 --charge-eur 1.20
```

Leave out any value you do not actually know; the summary will report it as
missing instead of treating it as zero.

## Copy-paste: record the five replayed integration merges

Delivery events go in their own cohort, one line each (use the real merge
SHAs or replay IDs as `--event-id`; `--job` only if you know the mapping):

```sh
python3 tools/outcome_pilot.py record-delivery --event-id merge-1 --kind merge
python3 tools/outcome_pilot.py record-delivery --event-id merge-2 --kind merge
python3 tools/outcome_pilot.py record-delivery --event-id merge-3 --kind merge
python3 tools/outcome_pilot.py record-delivery --event-id merge-4 --kind merge
python3 tools/outcome_pilot.py record-delivery --event-id merge-5 --kind merge
```

## Copy-paste: summarize seven UTC days

```sh
python3 tools/outcome_pilot.py summarize --days 7
# or an explicit window [start, end) in UTC days:
python3 tools/outcome_pilot.py summarize --from 2026-12-13 --to 2026-12-20
```

The summary reports reviewed-attempt coverage and a missing-data rate per
field, known-only sums labelled with their known counts, provider estimates
and reconciled charges separately, and the delivery cohort listed apart from
attempts. It never computes savings.

## Test

```sh
python3 tests/outcome_pilot.py
```

Offline fixtures only: duplicate attempts, incomplete evidence, unknown
values, invalid inputs, cohort separation, owner-only permissions, `[start,
end)` window boundaries and deterministic reruns.