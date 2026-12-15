"""Loopback HTTP catalog and fake Pi. No real credentials or inference."""
import json, os, subprocess, tempfile, threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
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
  *"--model broken "*) exit 7;;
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
