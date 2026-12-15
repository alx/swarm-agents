"""Loopback HTTP catalog and fake Pi. No real credentials or inference."""
import json, os, subprocess, tempfile, threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith('/down'):
            self.send_response(503)
            self.end_headers()
            return
        if self.path.startswith('/invalid'):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'private-response')
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"data":[{"id":"ok"},{"id":"broken"},{"id":"slow"}]}')
    def log_message(self,*args):
        pass

server = HTTPServer(('127.0.0.1',0),Handler)
threading.Thread(target=server.serve_forever,daemon=True).start()
with tempfile.TemporaryDirectory() as tmp:
    os.environ.update(HOME=tmp, PATH=tmp+':'+os.environ['PATH'])
    d=Path(tmp)/'.local/share/lamai-swarm'
    d.mkdir(parents=True)
    pi=Path(tmp)/'pi'
    pi.write_text("""#!/bin/sh
case "$*" in
  *"--model broken "*) echo private-stderr >&2; exit 7;;
  *"--model ok "*) echo "${MOCK_REPLY-READY}";;
  *"--model slow "*) exec sleep 4;;
  *) echo READY;;
esac
""")
    pi.chmod(0o700)
    def spec(model,port):
        return dict(provider='gpu', host='127.0.0.1', port=port, model=model,
                    url=f'http://127.0.0.1:{port}/v1',timeout=1)
    backends={m:spec(m,server.server_port) for m in ['ok','broken','missing','slow']}
    backends['offline']=spec('ok',1)
    def probe(names):
        (d/'routes.json').write_text(json.dumps(dict(default=names,backends=backends)))
        return subprocess.run(['python3','-I','swarm.py','probe'],capture_output=True,text=True,timeout=10)
    r=probe(['offline','missing','broken','slow','ok'])
    assert r.returncode==0 and r.stderr.count('unavailable')==4 and 'gpu/ok selected' in r.stderr,r
    assert 'advertised IDs: ok, broken, slow' in r.stderr and 'Pi exited with code 7' in r.stderr,r
    assert 'private-stderr' not in r.stderr
    for name,msg in [('down','HTTP 503'),('invalid','not valid JSON')]:
        backends[name]=dict(backends['ok'],url=backends['ok']['url'].replace('/v1','/'+name))
        result=probe([name])
        assert msg in result.stderr and 'private-response' not in result.stderr,result
    for value, msg in [('', 'empty stdout'),('private-model-output','did not return READY')]:
        os.environ['MOCK_REPLY']=value
        result=probe(['ok'])
        assert msg in result.stderr and 'private-model-output' not in result.stderr,result
    del os.environ['MOCK_REPLY']
    assert probe(['ok','broken']).stderr.count('unavailable')==0
    assert probe(['missing','broken']).returncode!=0
    assert not (d/'probe-qwen4-ok').exists()
    backends['remote']=dict(spec('ok',443),cloud=True,key_env='TEST_KEY')
    os.environ['TEST_KEY']='placeholder'
    assert probe(['remote']).returncode!=0  # plain HTTP blocked
    print('Route checks passed')
    metrics=subprocess.check_output(['python3','-I','swarm.py','metrics'],text=True)
    assert 'TimeoutExpired' in metrics and 'response' in metrics
    assert 'placeholder' not in metrics
    def cli(*args):
        return subprocess.run(['python3','-I','swarm.py',*args],capture_output=True,text=True)
    path=d/'routes.json'
    path.unlink()
    (d/'provider').write_text('gpu-host')
    assert cli('fallback','add','second',backends['ok']['url'],'ok').returncode==0
    assert json.loads(path.read_text())['default']==['primary','second']
    result=cli('probe')
    assert result.returncode==0 and 'second/ok selected' in result.stderr,result
    assert cli('fallback','order','reviewer','second','primary').returncode==0
    assert cli('workers','reviewer').stdout.startswith('second/ok available')
    assert cli('fallback','add','proxy','https://example.org/v1','remote','--key-env','TEST_KEY').returncode==0
    assert 'placeholder' not in path.read_text()
    assert cli('fallback','remove','second').returncode==0
    before=path.read_text()
    assert cli('fallback','add','bad','http://key@example.org','remote').returncode!=0
    assert cli('fallback','order','reviewer','unknown').returncode!=0
    assert before==path.read_text()
    import sqlite3
    repo=Path(tmp)/'repo'
    subprocess.run(['git','init','-q',repo],check=True)
    (repo/'a.txt').write_text('old')
    subprocess.run(['git','add','.'],cwd=repo,check=True)
    subprocess.run(['git','-c','user.name=Test','-c','user.email=test@example.com','commit','-qm','base'],cwd=repo,check=True)
    assert cli('fallback','order','default','primary').returncode==0
    for task in ('one','two'):
        assert cli('add',str(repo),task,'a.txt').returncode==0
    assert 'Job 1 deferred' in cli('run').stderr
    assert 'Job 2 deferred' in cli('run').stderr
    assert 'Queue idle' in cli('run').stdout
    assert 'retry 1/3' in cli('dashboard').stdout
    db=sqlite3.connect(d/'queue.sqlite')
    for count in range(3):
        with db:
            db.execute('update delays set due=0 where job=1')
        assert cli('run').returncode!=0
    assert '1 paused-queued' in cli('list').stdout
    assert cli('retry','2').returncode==0
    assert not db.execute('select * from delays').fetchall()
    # Fake Pi exits before any network call. The proxy uses a reserved example domain.
    assert cli('fallback','order','probe','proxy').returncode==0
    assert cli('cloud','1').returncode==0
    assert cli('probe').returncode==0
    assert cli('probe').returncode!=0
    assert 'disabled by cloud limit' in cli('workers','probe').stdout
    assert '1 limit: 1' in cli('cloud').stdout
    assert cli('cloud','unlimited').returncode==0
    assert cli('probe').returncode==0
    assert cli('cloud','0').returncode==0
    assert cli('fallback','add','local',backends['ok']['url'],'ok').returncode==0
    assert cli('fallback','order','probe','proxy','local').returncode==0
    assert 'local/ok selected' in cli('probe').stderr
    print('Outage and cloud allowance checks passed')
    assert cli('fallback','add','badgpu',backends['ok']['url'],'broken').returncode==0
    assert cli('fallback','order','developer','badgpu','local','proxy').returncode==0
    b=cli('benchmark')
    assert b.returncode==0 and 'cloud skipped' in b.stdout,b
    assert cli('adaptive','on').returncode==0
    assert cli('workers').stdout.startswith('local/ok')
    assert cli('adaptive','off').returncode==0
    assert cli('workers').stdout.startswith('badgpu/broken')
    assert 'disk free' in cli('health').stdout

    assert cli('nodes','register','lab',backends['ok']['url'],'absent').returncode!=0
    before=json.loads(path.read_text())['default']
    assert cli('nodes','register','lab',backends['ok']['url'],'ok').returncode==0
    assert json.loads(path.read_text())['default']==before
    assert '"alias": "lab"' in cli('nodes','status').stdout
    assert cli('parallel','2').returncode==0
    assert cli('fallback','order','planner','lab').returncode==0
    other=Path(tmp)/'another'
    subprocess.run(['git','clone','-q',repo,other],check=True)
    assert cli('add',str(other),'second repo','a.txt').returncode==0
    os.environ['MOCK_REPLY']=json.dumps(dict(path='a.txt',evidence='old',diagnosis='Missing docs',changes=['Add comments'],tests=['Check output']))
    result=cli('run')
    assert result.returncode==0,result
    assert db.execute("select count(*) from jobs where state='awaiting-approval'").fetchone()[0]==2

    before=path.read_text()
    assert cli('nodes','replace','lab',backends['ok']['url'],'broken').returncode!=0
    assert path.read_text()==before
    os.environ['MOCK_REPLY']='READY'
    assert cli('nodes','replace','lab',backends['ok']['url']+'/next','ok').returncode==0
    final=json.loads(path.read_text())
    assert final['backends']['lab']['url'].endswith('/next')
    for key in ('roles','default'): assert final[key]==json.loads(before)[key]
