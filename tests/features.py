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
