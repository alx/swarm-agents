#!/usr/bin/env python3
"""Offline outcome-measurement pilot (audit T006, T041-T046).

Records each independently reviewed agent attempt exactly once, in a local
ledger that is separate from the Swarm queue. No service, no worker change,
no schema migration: a single owner-only JSON file.

Privacy and honesty rules enforced here:
- Only the fields below are stored. Extra keys are rejected so prompts,
  raw outputs or secrets cannot land in the ledger by accident.
- Missing time and cost stay unknown (absent). They are never zero-filled.
- Provider estimates and reconciled charges are separate fields; neither is
  inferred from the other and neither is inferred from timestamps.
- Delivery events (merges, CI green, inference success) form their own
  cohort. None of them is an acceptance by itself.
- Summaries report coverage and missing-data rates; they never claim savings.

Usage:
  outcome_pilot.py record --attempt-id ID --job N --revision SHA --route R
      --category C --verdict accepted|rework|rejected
      [--evidence-id E] [--minutes-steering N] [--minutes-reviewing N]
      [--minutes-fixing N] [--estimate-eur X] [--charge-eur X]
      [--recorded-at YYYY-MM-DDTHH:MM:SSZ] [--ledger PATH]
  outcome_pilot.py record-delivery --event-id ID --kind merge|ci-green|deploy|inference-success
      [--job N] [--recorded-at ...] [--ledger PATH]
  outcome_pilot.py summarize [--days N | --from D --to D] [--ledger PATH]

Default ledger: $HOME/.local/share/swarm-outcome-pilot/ledger.json (0700/0600).
"""
import argparse
import datetime as dt
from typing import NoReturn
import json
import os
import re
import sys
import tempfile
from pathlib import Path

ATTEMPT_COHORT = 'agent-attempt'
DELIVERY_COHORT = 'delivery'
VERDICTS = ('accepted', 'rework', 'rejected')
DELIVERY_KINDS = ('merge', 'ci-green', 'deploy', 'inference-success')
TS_FMT = '%Y-%m-%dT%H:%M:%SZ'
MAX_TEXT = 200

def reject(message) -> NoReturn:
    print(message, file=sys.stderr)
    sys.exit(2)


def default_ledger():
    return Path(os.environ.get('OUTCOME_PILOT_LEDGER',
                               str(Path.home() / '.local/share/swarm-outcome-pilot/ledger.json')))


def _owner_only(path, mode):
    os.chmod(path, mode)


def load_ledger(path):
    if not path.exists():
        return {'records': []}
    try:
        data = json.loads(path.read_text())
    except (ValueError, OSError) as exc:
        reject('ledger unreadable at %s: %s' % (path, exc))
    if not isinstance(data, dict) or not isinstance(data.get('records'), list):
        reject('ledger at %s is corrupt; refusing to overwrite it' % path)
    return data


def save_ledger(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    _owner_only(path.parent, 0o700)
    fd, tmp = tempfile.mkstemp(prefix='.ledger-', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w') as out:
            json.dump(data, out, indent=2, sort_keys=True)
            out.write('\n')
        _owner_only(tmp, 0o600)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _clean_text(value, field):
    value = str(value).strip()
    if not value or len(value) > MAX_TEXT or any(ord(c) < 32 for c in value):
        reject('invalid %s' % field)
    return value


def _nonneg_int(value, field, maximum=1000000):
    try:
        number = int(value)
    except (TypeError, ValueError):
        reject('invalid %s' % field)
    if not 0 <= number <= maximum:
        reject('invalid %s' % field)
    return number


def _nonneg_money(value, field):
    try:
        number = round(float(value), 2)
    except (TypeError, ValueError):
        reject('invalid %s' % field)
    if not 0 <= number <= 1000000:
        reject('invalid %s' % field)
    return number


def _timestamp(value):
    if value is None:
        return dt.datetime.now(dt.timezone.utc).strftime(TS_FMT)
    try:
        return dt.datetime.strptime(value, TS_FMT).strftime(TS_FMT)
    except ValueError:
        reject('invalid recorded-at (use YYYY-MM-DDTHH:MM:SSZ)')


def _day(value):
    return value[:10]


def _unique(records, record_id, field):
    for existing in records:
        if existing.get('id') == record_id:
            reject('%s %s already recorded once; duplicates are refused' % (field, record_id))


def cmd_record(args, ledger_path):
    data = load_ledger(ledger_path)
    attempt_id = _clean_text(args.attempt_id, 'attempt-id')
    _unique(data['records'], attempt_id, 'attempt-id')
    if args.verdict not in VERDICTS:
        reject('verdict must be one of %s' % ', '.join(VERDICTS))
    record = {
        'id': attempt_id,
        'cohort': ATTEMPT_COHORT,
        'attempt_id': attempt_id,
        'job': _nonneg_int(args.job, 'job'),
        'revision': _clean_text(args.revision, 'revision'),
        'route': _clean_text(args.route, 'route'),
        'category': _clean_text(args.category, 'category').lower(),
        'verdict': args.verdict,
        'recorded_at': _timestamp(args.recorded_at),
    }
    optional = [('evidence_id', args.evidence_id, str),
                ('minutes_steering', args.minutes_steering, int),
                ('minutes_reviewing', args.minutes_reviewing, int),
                ('minutes_fixing', args.minutes_fixing, int),
                ('estimate_eur', args.estimate_eur, float),
                ('charge_eur', args.charge_eur, float)]
    for field, value, kind in optional:
        if value is None:
            continue  # unknown stays unknown; never defaulted to zero
        if kind is int:
            record[field] = _nonneg_int(value, field)
        elif kind is float:
            record[field] = _nonneg_money(value, field)
        else:
            record[field] = _clean_text(value, field)
    data['records'].append(record)
    save_ledger(ledger_path, data)
    print('recorded attempt %s (%s)' % (attempt_id, args.verdict))


def cmd_record_delivery(args, ledger_path):
    data = load_ledger(ledger_path)
    event_id = _clean_text(args.event_id, 'event-id')
    _unique(data['records'], event_id, 'event-id')
    if args.kind not in DELIVERY_KINDS:
        reject('kind must be one of %s' % ', '.join(DELIVERY_KINDS))
    record: dict = {
        'id': event_id,
        'cohort': DELIVERY_COHORT,
        'event_id': event_id,
        'kind': args.kind,
        'recorded_at': _timestamp(args.recorded_at),
    }
    if args.job is not None:
        # An explicit operator mapping only; the tool never infers one from time.
        record['job'] = _nonneg_int(args.job, 'job')
    data['records'].append(record)
    save_ledger(ledger_path, data)
    print('recorded delivery event %s (%s); not an acceptance' % (event_id, args.kind))


def _rate(known, total):
    if total == 0:
        return '0/0 (n/a)'
    return '%d/%d (%.1f%%)' % (known, total, 100.0 * known / total)


def _known_sum(records, field):
    values = [r[field] for r in records if field in r]
    return sum(values), len(values)


def cmd_summarize(args, ledger_path):
    if args.days is not None and (args.date_from or args.date_to):
        reject('use either --days or --from/--to, not both')
    if (args.date_from is None) != (args.date_to is None):
        reject('--from and --to must be given together')
    if args.date_from:
        start, end = args.date_from, args.date_to
        try:
            dt.date.fromisoformat(start)
            dt.date.fromisoformat(end)
        except ValueError:
            reject('dates must be YYYY-MM-DD')
        if end <= start:
            reject('empty window: --to must be after --from')
    else:
        days = args.days if args.days is not None else 7
        if not 1 <= days <= 366:
            reject('--days must be between 1 and 366')
        today = dt.datetime.now(dt.timezone.utc).date()
        end = today.isoformat()
        start = (today - dt.timedelta(days=days)).isoformat()
    data = load_ledger(ledger_path)
    attempts = [r for r in data['records']
                if r['cohort'] == ATTEMPT_COHORT and start <= _day(r['recorded_at']) < end]
    deliveries = [r for r in data['records']
                  if r['cohort'] == DELIVERY_COHORT and start <= _day(r['recorded_at']) < end]
    attempts.sort(key=lambda r: r['recorded_at'] + r['id'])
    deliveries.sort(key=lambda r: r['recorded_at'] + r['id'])

    out = []
    out.append('Window: [%s, %s) UTC' % (start, end))
    total = len(attempts)
    out.append('Agent-attempt cohort: %d reviewed attempt(s)' % total)
    if total:
        for verdict in VERDICTS:
            out.append('  verdict %s: %d' % (verdict, sum(1 for r in attempts if r['verdict'] == verdict)))
        out.append('  reviewed-attempt coverage (evidence id present): %s'
                   % _rate(sum(1 for r in attempts if 'evidence_id' in r), total))
        missing = []
        for field in ('evidence_id', 'minutes_steering', 'minutes_reviewing', 'minutes_fixing',
                      'estimate_eur', 'charge_eur'):
            known = sum(1 for r in attempts if field in r)
            missing.append('%s %s' % (field, _rate(known, total)))
        out.append('  missing data (never zero-filled): ' + ', '.join(missing))
        for field, label in (('minutes_steering', 'steering'), ('minutes_reviewing', 'reviewing'),
                             ('minutes_fixing', 'fixing')):
            total_minutes, known = _known_sum(attempts, field)
            out.append('  minutes %s (known-only): %d (%s)' % (label, total_minutes, _rate(known, total)))
        estimate, est_known = _known_sum(attempts, 'estimate_eur')
        charge, charge_known = _known_sum(attempts, 'charge_eur')
        out.append('  provider estimates (known-only, reported separately): %.2f EUR (%s)'
                   % (estimate, _rate(est_known, total)))
        out.append('  reconciled charges (known-only, reported separately): %.2f EUR (%s)'
                   % (charge, _rate(charge_known, total)))
        out.append('  estimates and charges stay separate; no savings are computed here.')
    out.append('Delivery cohort: %d event(s), kept separate from attempts' % len(deliveries))
    for r in deliveries:
        job = ' job=%d' % r['job'] if 'job' in r else ''
        out.append('  %s %s%s' % (r['recorded_at'], r['kind'], job))
    out.append('A merge, CI green or inference success is not an acceptance; only a recorded')
    out.append('verdict on an agent attempt counts. No job or project is inferred from timestamps.')
    print('\n'.join(out))


def main(argv=None):
    parser = argparse.ArgumentParser(description='Offline outcome-measurement pilot ledger.')
    sub = parser.add_subparsers(dest='command', required=True)

    rec = sub.add_parser('record', help='record one independently reviewed attempt')
    rec.add_argument('--attempt-id', required=True)
    rec.add_argument('--job', required=True)
    rec.add_argument('--revision', required=True)
    rec.add_argument('--route', required=True)
    rec.add_argument('--category', required=True)
    rec.add_argument('--verdict', required=True)
    rec.add_argument('--evidence-id')
    rec.add_argument('--minutes-steering', dest='minutes_steering')
    rec.add_argument('--minutes-reviewing', dest='minutes_reviewing')
    rec.add_argument('--minutes-fixing', dest='minutes_fixing')
    rec.add_argument('--estimate-eur', dest='estimate_eur')
    rec.add_argument('--charge-eur', dest='charge_eur')
    rec.add_argument('--recorded-at', dest='recorded_at')
    rec.add_argument('--ledger')
    rec.set_defaults(func=cmd_record)

    dlv = sub.add_parser('record-delivery', help='record a delivery event (separate cohort)')
    dlv.add_argument('--event-id', required=True)
    dlv.add_argument('--kind', required=True)
    dlv.add_argument('--job')
    dlv.add_argument('--recorded-at', dest='recorded_at')
    dlv.add_argument('--ledger')
    dlv.set_defaults(func=cmd_record_delivery)

    summ = sub.add_parser('summarize', help='report coverage and missing-data rates')
    summ.add_argument('--days', type=int)
    summ.add_argument('--from', dest='date_from')
    summ.add_argument('--to', dest='date_to')
    summ.add_argument('--ledger')
    summ.set_defaults(func=cmd_summarize)

    args = parser.parse_args(argv)
    ledger_path = Path(args.ledger) if args.ledger else default_ledger()
    args.func(args, ledger_path)


if __name__ == '__main__':
    main()
