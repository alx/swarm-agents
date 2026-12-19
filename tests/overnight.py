"""Offline checks for the overnight briefing (audit T012-T016).

Fixtures only: a temporary HOME, no scheduler, no live delivery, no network.
"""
import datetime as dt
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

UTC = dt.timezone.utc


def at(value):
    return dt.datetime.strptime(value, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=UTC)


with tempfile.TemporaryDirectory() as home:
    os.environ['HOME'] = home
    (Path(home) / '.local/share/lamai-swarm').mkdir(parents=True)
    import swarm as s

    con = s.db  # fixture queue in the temporary HOME

    # --- 1. window boundaries: [start, end) in UTC, DST-aware
    # Summer night (CEST): 2026-07-15 20:00 Paris = 18:00Z, 07-16 08:00 = 06:00Z.
    start, end = s.overnight_window(at('2026-07-16T09:00:00Z'))
    assert (start.isoformat(), end.isoformat()) == ('2026-07-15T18:00:00+00:00',
                                                    '2026-07-16T06:00:00+00:00'), (start, end)
    # Winter night (CET): 19:00Z .. 07:00Z.
    start, end = s.overnight_window(at('2026-01-16T09:00:00Z'))
    assert (start.isoformat(), end.isoformat()) == ('2026-01-15T19:00:00+00:00',
                                                    '2026-01-16T07:00:00+00:00'), (start, end)
    # Clock-change night (2026-10-24 -> 25): start stays CEST, end is CET => 13 hours.
    start, end = s.overnight_window(at('2026-10-25T09:00:00Z'))
    assert (start.isoformat(), end.isoformat()) == ('2026-10-24T18:00:00+00:00',
                                                    '2026-10-25T07:00:00+00:00'), (start, end)
    assert (end - start) == dt.timedelta(hours=13)
    # During the night, the latest COMPLETED night is the previous one.
    start, end = s.overnight_window(at('2026-07-16T05:00:00Z'))
    assert (start.isoformat(), end.isoformat()) == ('2026-07-14T18:00:00+00:00',
                                                    '2026-07-15T06:00:00+00:00'), (start, end)

    # --- 2. events: exactly at start included, exactly at end excluded
    now = at('2026-07-16T09:00:00Z')
    con.execute("insert into events(job,role,backend,outcome,at) values"
                " (1,'verdict','','accept','2026-07-15 18:00:00')")          # start: in
    con.execute("insert into events(job,role,backend,outcome,at) values"
                " (1,'verdict','','accept','2026-07-15 20:00:00')")          # in
    con.execute("insert into events(job,role,backend,outcome,at) values"
                " (2,'verdict','','accept','2026-07-16 06:00:00')")          # end: out
    con.execute("insert into events(job,role,backend,outcome,at) values"
                " (2,'verdict','','accept','2026-07-15 17:59:59')")          # before: out
    summary: dict = s.overnight_summary(con, now=now)
    assert summary['window_utc'] == dict(start='2026-07-15 18:00:00', end='2026-07-16 06:00:00')
    assert summary['window_local']['start'] == '2026-07-15 20:00:00 CEST'
    assert summary['window_local']['end'] == '2026-07-16 08:00:00 CEST'
    assert len(summary['accepted']) == 2, summary['accepted']
    assert all(item['at'] for item in summary['accepted'])  # source timestamps shown

    # --- 3. categories distinguish outcomes, with source timestamps
    rows = [
        (3, 'verdict', 'revise'),                # rework
        (4, 'verdict', 'human_review'),          # unresolved scoped approval
        (5, 'availability', 'retry-in-60s'),     # retrying job
        (6, 'state', 'cancelled'),               # terminal failure
        (7, 'qa', 'TestFailure'),                # validation failure
        (8, 'research-validation', 'rejected'),  # validation failure
        (9, 'audit', 'snapshot-failed-stale'),   # unavailable/stale input
        (10, 'conflict-scan', 'invalid'),        # unavailable/stale input
        (11, 'qa', 'pass'),                      # not a failure
    ]
    for job, role, outcome in rows:
        con.execute("insert into events(job,role,backend,outcome,at) values (?,?,?,?,'2026-07-15 22:00:00')",
                    (job, role, '', outcome))
    summary: dict = s.overnight_summary(con, now=now)
    assert [i['job'] for i in summary['rework']] == [3]
    assert [i['job'] for i in summary['scoped_approvals']] == [4]
    assert [i['job'] for i in summary['retrying']] == [5]
    assert [i['job'] for i in summary['terminal_failures']] == [6]
    assert sorted(i['job'] for i in summary['validation_failures']) == [7, 8]
    assert sorted(i['job'] for i in summary['unavailable_inputs']) == [9, 10]
    assert summary['health']['events'] == 11  # 2 from step 2 + 9 here
    assert summary['health']['jobs'] == 10    # jobs 1, 3..11
    assert 'no live probe' in summary['health']['note']

    # --- 4. paused jobs appear as paused, never as failures or acceptances
    con.execute("insert into jobs(id,repo,base,state,context) values (12,'/x/repo-paused','sha','paused-queued','{}')")
    con.execute("insert into events(job,role,backend,outcome,at) values (12,'state','','paused','2026-07-15 23:00:00')")
    summary: dict = s.overnight_summary(con, now=now)
    assert [p['id'] for p in summary['paused']] == [12]
    assert summary['paused'][0]['repo'] == 'repo-paused'
    assert summary['paused'][0]['state'] == 'paused-queued'

    # --- 5. dedupe by stable event id: reruns never double-count
    first = json.dumps(summary, sort_keys=True)
    again = json.dumps(s.overnight_summary(con, now=now), sort_keys=True)
    assert first == again, 'rerun changed the briefing (not deterministic)'

    # --- 6. cost: reservations, model estimates and reconciled charges stay separate
    con.execute("insert into spend(day,backend,cents,reported_usd) values ('2026-07-15','gpu/x',150,NULL)")
    con.execute("insert into spend(day,backend,cents,reported_usd) values ('2026-07-15','gpu/y',200,0.42)")
    summary: dict = s.overnight_summary(con, now=now)
    cost: dict = summary['cost']
    assert cost['reservations']['count'] == 2 and cost['reservations']['cents'] == 350
    assert cost['model_estimates']['usd'] == 0.42 and cost['model_estimates']['usd_unknown'] == 1
    assert cost['model_estimates']['tokens_unknown'] == 2  # tokens unknown stays unknown
    assert cost['reconciled_charges'] == dict(amount=None, unknown=True,
                                              note='no reconciled charge source in the queue; unknown, not zero')

    # --- 7. /daily integration: manager_summary carries the overnight section
    daily: dict = s.manager_summary()
    assert 'overnight' in daily
    expected_start, expected_end = s.overnight_window(dt.datetime.now(UTC))
    assert daily['overnight']['window_utc'] == dict(
        start=expected_start.strftime('%Y-%m-%d %H:%M:%S'),
        end=expected_end.strftime('%Y-%m-%d %H:%M:%S'))
    assert json.dumps(daily, sort_keys=True)  # JSON-serializable for jsonify

    # --- 8. missing sources: a fresh empty queue renders zeros and unknowns, never crashes
    with tempfile.TemporaryDirectory() as empty_home:
        os.environ['HOME'] = empty_home
        (Path(empty_home) / '.local/share/lamai-swarm').mkdir(parents=True)
        import importlib
        fresh = importlib.reload(s)
        empty: dict = fresh.overnight_summary(fresh.db, now=now)
        assert empty['health']['events'] == 0 and empty['health']['jobs'] == 0
        assert empty['cost']['reservations']['count'] == 0
        assert empty['cost']['model_estimates']['usd_unknown'] == 0
        assert empty['cost']['reconciled_charges']['amount'] is None
        assert empty['accepted'] == [] and empty['paused'] == []
        os.chdir(home)
        os.environ['HOME'] = home

print('overnight briefing checks passed')