"""Offline behavior checks for the installed worker."""
import os, tempfile, subprocess, sys
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
with tempfile.TemporaryDirectory() as home:
    os.environ['HOME']=home
    (Path(home)/'.local/share/lamai-swarm').mkdir(parents=True)
    import swarm as s
    def reject(f):
        try: f()
        except ValueError: return
        raise AssertionError('Expected rejection')
    with patch.object(s.socket,'getaddrinfo',return_value=[(0,0,0,0,('127.0.0.1',443))]):
        reject(lambda:s.source_text('https://localhost/a'))
        reject(lambda:s.source_text('http://example.org/a'))
    result=subprocess.CompletedProcess([],0,b'<script>omit()</script>example facts\n200 text/html')
    with patch.object(s.socket,'getaddrinfo',return_value=[(0,0,0,0,('1.1.1.1',443))]), patch.object(s.sp,'run',return_value=result):
        s.research(['Investigate','https://example.org/a'])
        assert 'example facts' in s.db.execute('select context from jobs').fetchone()[0]
        assert s.source_text('https://example.org/a')=='example facts'
        result.stdout=b'other\n302 text/html'
        reject(lambda:s.source_text('https://example.org/a'))
    s.db.execute('delete from jobs')
    s.db.commit()
    import json
    ctx=json.dumps(dict(task='parent goal',files={'a.py':'foo','b.py':'bar'}))
    s.db.execute("insert into jobs values(1,'repo','sha','awaiting-approval',?,'proposal','','')",(ctx,))
    s.db.commit()
    job=s.db.execute('select * from jobs').fetchone()
    sub=dict(role='developer',task='test the output',files=['a.py'])
    with patch.object(s,'ask',return_value=json.dumps([sub,sub])):
        reject(lambda:s.split_job(job))
    assert s.db.execute('select count(*) from jobs').fetchone()[0]==1
    with patch.object(s,'ask',return_value=json.dumps([sub,dict(sub,role='explorer')])):
        s.split_job(job)
    assert [r[0] for r in s.db.execute('select state from jobs order by id')]==['delegated','queued','exploring']
