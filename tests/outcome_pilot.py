"""Offline checks for the outcome-measurement pilot (T006, T041-T046).

Fixtures only: a temporary ledger, no queue, no network, no real jobs.
"""
import contextlib
import datetime as dt
import importlib.util
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / 'tools' / 'outcome_pilot.py'
_spec = importlib.util.spec_from_file_location('outcome_pilot_tool', TOOL)
assert _spec is not None and _spec.loader is not None
op = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(op)

with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp)
    ledger = home / 'pilot' / 'ledger.json'
    env = dict(os.environ, HOME=str(home))

    def run(*args, expect=0):
        result = subprocess.run([sys.executable, str(TOOL), *args, '--ledger', str(ledger)],
                                capture_output=True, text=True, env=env)
        if expect is not None:
            assert result.returncode == expect, (args, result.returncode, result.stderr)
        return result

    def records():
        return json.loads(ledger.read_text())['records'] if ledger.exists() else []

    # --- 1. record one ordinary attempt with complete data
    run('record', '--attempt-id', 'att-1', '--job', '14', '--revision', 'abc1234',
        '--route', 'gpu/qwen4', '--category', 'audit', '--verdict', 'accepted',
        '--evidence-id', 'event-77', '--minutes-steering', '10',
        '--minutes-reviewing', '20', '--minutes-fixing', '0',
        '--estimate-eur', '1.50', '--charge-eur', '1.20',
        '--recorded-at', '2026-12-19T21:00:00Z')
    assert len(records()) == 1
    rec = records()[0]
    assert rec['verdict'] == 'accepted' and rec['job'] == 14 and rec['cohort'] == 'agent-attempt'
    assert rec['minutes_fixing'] == 0  # an explicit zero stays zero

    # --- 2. duplicate attempts are refused, first record untouched
    before = ledger.read_bytes()
    run('record', '--attempt-id', 'att-1', '--job', '14', '--revision', 'abc1234',
        '--route', 'gpu/qwen4', '--category', 'audit', '--verdict', 'rework', expect=2)
    assert ledger.read_bytes() == before, 'duplicate attempt modified the ledger'

    # --- 3. unknown time and cost stay unknown, never zero
    run('record', '--attempt-id', 'att-2', '--job', '15', '--revision', 'def5678',
        '--route', 'local/test', '--category', 'research', '--verdict', 'rejected',
        '--recorded-at', '2026-12-19T22:00:00Z')
    att2 = [r for r in records() if r['attempt_id'] == 'att-2'][0]
    for field in ('evidence_id', 'minutes_steering', 'minutes_reviewing', 'minutes_fixing',
                  'estimate_eur', 'charge_eur'):
        assert field not in att2, field + ' must stay unknown, not zero-filled'

    # --- 4. incomplete evidence is stored but reported as missing
    run('record', '--attempt-id', 'att-3', '--job', '16', '--revision', '999aaaa',
        '--route', 'gpu/deepinfra', '--category', 'implementation', '--verdict', 'rework',
        '--minutes-reviewing', '5', '--recorded-at', '2026-12-20T07:59:59Z')

    # --- 5. invalid verdict / negative minutes / junk money are refused
    run('record', '--attempt-id', 'att-4', '--job', '1', '--revision', 'x', '--route', 'r',
        '--category', 'audit', '--verdict', 'shipped', expect=2)
    run('record', '--attempt-id', 'att-4', '--job', '1', '--revision', 'x', '--route', 'r',
        '--category', 'audit', '--verdict', 'accepted', '--minutes-steering', '-5', expect=2)
    run('record', '--attempt-id', 'att-4', '--job', '1', '--revision', 'x', '--route', 'r',
        '--category', 'audit', '--verdict', 'accepted', '--estimate-eur', 'abc', expect=2)
    assert not any(r['attempt_id'] == 'att-4' for r in records())

    # --- 6. delivery events (the five replayed integration merges) form their own cohort
    for i in range(1, 6):
        run('record-delivery', '--event-id', 'merge-%d' % i, '--kind', 'merge',
            '--recorded-at', '2026-12-%02dT10:00:00Z' % (15 + i))
    run('record-delivery', '--event-id', 'ci-1', '--kind', 'ci-green',
        '--recorded-at', '2026-12-18T10:00:00Z')
    assert all(r['cohort'] == 'delivery' for r in records() if 'event_id' in r)

    # --- 7. owner-only permissions
    assert stat.S_IMODE(ledger.stat().st_mode) == 0o600
    assert stat.S_IMODE(ledger.parent.stat().st_mode) == 0o700

    # --- 8. window boundaries are [start, end) in UTC days
    out = run('summarize', '--from', '2026-12-19', '--to', '2026-12-20').stdout
    assert 'Agent-attempt cohort: 2 reviewed attempt(s)' in out  # att-1, att-2 on the 19th
    out = run('summarize', '--from', '2026-12-19', '--to', '2026-12-21').stdout
    assert 'Agent-attempt cohort: 3 reviewed attempt(s)' in out  # + att-3 (20th, < end)
    assert 'Delivery cohort: 2 event(s)' in out  # merges on the 19th and 20th only
    full = run('summarize', '--from', '2026-12-15', '--to', '2026-12-21').stdout
    assert 'Delivery cohort: 6 event(s)' in full  # 5 merges + 1 ci-green

    # --- 9. coverage and missing-data rates; estimates and charges stay separate
    assert 'reviewed-attempt coverage (evidence id present): 1/3 (33.3%)' in out
    assert 'minutes_steering 1/3 (33.3%)' in out
    assert 'charge_eur 1/3 (33.3%)' in out  # only att-1 has a reconciled charge
    assert 'provider estimates (known-only, reported separately): 1.50 EUR (1/3 (33.3%))' in out
    assert 'reconciled charges (known-only, reported separately): 1.20 EUR (1/3 (33.3%))' in out
    assert 'no savings are computed here' in out
    assert 'kept separate from attempts' in out
    assert 'not an acceptance' in out

    # --- 10. deterministic reruns: same window, byte-identical summary
    assert run('summarize', '--from', '2026-12-19', '--to', '2026-12-21').stdout == out

    # --- 11. cohort separation in the library API: no delivery ever counts as acceptance
    data = op.load_ledger(ledger)
    attempts = [r for r in data['records'] if r['cohort'] == op.ATTEMPT_COHORT]
    deliveries = [r for r in data['records'] if r['cohort'] == op.DELIVERY_COHORT]
    assert len(attempts) == 3 and len(deliveries) == 6
    accepted = [r for r in attempts if r['verdict'] == 'accepted']
    assert len(accepted) == 1 and all('event_id' not in r for r in accepted)

    # --- 12. default ledger path lives outside the installed Swarm state dir
    assert 'swarm-outcome-pilot' in str(op.default_ledger())
    assert 'lamai-swarm' not in str(op.default_ledger())

    # Rolling dates use the same half-open UTC window even with stored records.
    class FrozenDateTime(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 20, 12, tzinfo=tz)

    rolling = io.StringIO()
    with patch.object(op.dt, 'datetime', FrozenDateTime), contextlib.redirect_stdout(rolling):
        op.main(['summarize', '--days', '7', '--ledger', str(ledger)])
    assert rolling.getvalue() == run(
        'summarize', '--from', '2026-12-13', '--to', '2026-12-20').stdout
    assert 'Agent-attempt cohort: 2 reviewed attempt(s)' in rolling.getvalue()
    assert 'Delivery cohort: 5 event(s)' in rolling.getvalue()

print('outcome pilot checks passed')
