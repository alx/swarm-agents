"""Actual Flask request and Waitress loopback smoke tests."""
import json, os, shutil, socket, subprocess, sys, tempfile, time
from pathlib import Path
from urllib.request import urlopen
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
with tempfile.TemporaryDirectory() as h:
    os.environ['HOME']=h
    work=Path(h)/'.local/share/lamai-swarm'
    work.mkdir(parents=True)
    shutil.copy(root/'swarm.py',work/'swarm')
    (work/'swarm').chmod(0o700)
    import swarm as s
    repo=Path(h)/'private-project'
    subprocess.run(['git','init','-q',repo],check=True)
    (repo/'file.py').write_text('private_source=1')
    subprocess.run(['git','add','.'],cwd=repo,check=True)
    subprocess.run(['git','-c','user.name=Test','-c','user.email=test@example.com','commit','-qm','base'],cwd=repo,check=True)
    s.web_command(['allow',str(repo)])
    app=s.web_app('token')
    client=app.test_client()
    assert client.get('/status').status_code==403
    assert client.post('/login',data={'token':'bad'}).status_code==403
    assert client.post('/login',data={'token':'token'}).status_code==302
    assert client.get('/').status_code==200
    assert client.get('/app.js').status_code==200
    assert client.get('/status',headers={'Host':'bad.example'}).status_code==400
    assert client.post('/tasks').status_code==403
    with client.session_transaction() as session:
        csrf=session['csrf']
    data=dict(csrf=csrf,task='Private task',files='file.py',mode='add',project=0)
    assert client.post('/tasks',data=dict(data,project=-1)).status_code==400
    assert client.post('/tasks',data=dict(data,mode='approve')).status_code==400
    assert client.post('/tasks',data=data).status_code==303
    assert client.get('/job/1').json['state']=='queued'
    (work/'installed.sha').write_text('a'*40)
    assert client.get('/status').json['info']['installed']=='a'*40
    (work/'provider').write_text('test')
    original=s.backend
    calls=[]
    s.backend=lambda spec:calls.append(spec)
    assert client.get('/backends').json[0]['state']=='model listed'
    assert len(client.get('/backends').json)==len(calls)==1
    s.backend=original
    assert client.post('/decision').status_code==403
    plan=json.dumps(dict(path='file.py',evidence='private_source',diagnosis='Missing docs',changes=['Add comments'],tests=['Check output']))
    with s.db:
        s.db.execute("update jobs set state='awaiting-approval',plan=? where id=1",(plan,))
    key=client.get('/job/1').json['key']
    decision=dict(csrf=csrf,job=1,key=key,action='feedback',note='Add tests')
    assert client.post('/decision',data=decision).status_code==303
    assert client.post('/decision',data=decision).status_code==409
    order=dict(csrf=csrf,role='planner',order='primary')
    assert client.post('/routing',data=dict(order,order='unknown')).status_code==409
    assert client.post('/routing',data=order).status_code==303
    assert client.get('/routing').json['roles']=={'planner':['primary']}
    assert client.post('/automation',data=dict(csrf=csrf,action='pause')).status_code==409
    assert client.post('/automation',data=dict(csrf=csrf,action='restart')).status_code==400
    from unittest.mock import patch
    units=Path(h)/'.config/systemd/user'
    units.mkdir(parents=True,exist_ok=True)
    for ext in ('timer','service'):
        (units/('lamai-swarm.'+ext)).write_text('# lamai-swarm managed v1\n')
    with patch.object(s.sp,'run') as run:
        for action,verb in [('pause','disable'),('resume','enable')]:
            s.automation(action)
            run.assert_any_call(['systemctl','--user',verb,'--now','lamai-swarm.timer'],check=True,timeout=10)
    with s.db:
        s.db.executemany("insert into events(role,backend,outcome,duration_ms) values('planner','demo',?,?)",[('response',10),('TimeoutError',100)])
    stat=client.get('/performance').json[0]
    assert stat['p95_ms']==100 and stat['success_pct']==50 and stat['avg_ms']==55
    assert client.post('/deployment').status_code==403
    assert client.post('/deployment',data=dict(csrf=csrf,action='rollback')).status_code==400
    with patch.object(s.sp,'run') as command:
        assert client.post('/deployment',data=dict(csrf=csrf,action='rollback',confirm='ROLLBACK')).status_code==303
        assert command.call_args.args[0]==[str(work/'swarm'),'update','rollback']
    assert client.get('/daily').json['enabled'] is False
    assert client.get('/graph').json==[]
    with s.db: s.db.execute('insert into dependencies values(1,1)')
    assert client.get('/graph').json[0][:2]==[1,1]
    with s.db: s.db.execute('delete from dependencies')
    assert client.get('/executive').json['counts']['queued']==1
    s.lock()
    s.mark_active('qa')
    status=client.get('/status').json
    assert status['current']['role']=='qa'
    assert status['jobs'][0]['task']=='Private task'
    assert 'private' not in json.dumps(status['info']).lower()
    s.fd.close()
    other=Path(h)/'second'
    subprocess.run(['git','clone','-q',repo,other],check=True)
    form=dict(csrf=csrf,question='Compare file.py private_source',projects=[str(repo),str(other)])
    assert client.post('/compare',data=form).status_code==400
    s.web_command(['allow',str(other)])
    (other/'file.py').write_text('uncommitted')
    assert client.post('/compare',data=form).status_code==303
    ctx=s.db.execute("select context from jobs where repo='comparison'").fetchone()[0]
    assert 'uncommitted' not in ctx
    evidence=[dict(path=k,quote='private_source') for k in json.loads(ctx)['files']]
    report=dict(summary='Similar',evidence=evidence[:1],experiments=['Run tests'],uncertainties=[])
    with patch.object(s,'ask',side_effect=[json.dumps(report),json.dumps(dict(report,evidence=evidence))]) as ask:
        assert len(json.loads(s.explore(ctx))['revisions'])==2 and ask.call_count==2
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
        sock.listen()
        s.WEB_PORT.write_text(str(port))
        server=subprocess.Popen([sys.executable,str(work/'swarm'),'web','serve'])
        try:
            for _ in range(100):
                if s.WEB_PORT.read_text()!=str(port): break
                time.sleep(.05)
            target=s.WEB_PORT.read_text()
            assert target!=str(port)
            assert b'Sign in' in urlopen('http://127.0.0.1:'+target+'/',timeout=4).read()
        finally:
            server.terminate()
            server.wait(timeout=10)
    print('Flask tests passed')

# Model the installer boundary without requiring PyPI access in this test.
from unittest.mock import patch
def bootstrap(uv, pip, seed, imports=True):
    calls=[]
    def run(argv,**kwargs):
        nonlocal pip
        calls.append(argv)
        ok=True
        if '--version' in argv:
            ok=pip
        elif 'ensurepip' in argv:
            pip=ok=seed
        elif 'import flask, waitress' in argv:
            ok=imports
        return subprocess.CompletedProcess(argv,0 if ok else 1)
    with patch.object(s.shutil,'which',return_value=uv), patch.object(s.sp,'run',side_effect=run):
        s.prepare_web_env()
    return calls

with tempfile.TemporaryDirectory() as h:
    s.WEB_PY=Path(h)/'web-env/bin/python'
    s.WEB_PY.parent.mkdir(parents=True)
    s.WEB_PY.touch()
    calls=bootstrap('/bin/uv',False,False)
    assert any(c[0]=='uv' and c[c.index('--python')+1]==str(s.WEB_PY) for c in calls)
    assert not any('venv' in c for c in calls)
    assert any('ensurepip' in c for c in bootstrap(None,False,True))
    assert any('install' in c and c[0]==str(s.WEB_PY) for c in bootstrap(None,True,False))
    for options in [(None,False,False),(None,True,False,False)]:
        try:
            bootstrap(*options)
        except ValueError:
            pass
        else:
            raise AssertionError('Expected dependency failure')
    print('Web environment checks passed')

import runpy
identify=runpy.run_path(str(root/'inkling-id.py'))['identify']
generic={'data':[{'id':'strata'}]}
assert identify(dict(status='ok',model='Inkling UD-Q2_K_XL'),generic)=='strata'
assert identify(dict(status='ok',model='strata'),{'data':[{'id':'inkling2'}]})=='inkling2'
for name in ['ornith','strata','']:
    try: identify(dict(status='ok',model=name),generic)
    except ValueError: pass
    else: raise AssertionError('Unverified generic model accepted')
assert '18082:127.0.0.1:8083' in (root/'swarm.py').read_text()
print('Inkling identity checks passed')

# Exercise the launcher without a real GPU, model download or systemd.
with tempfile.TemporaryDirectory() as h:
    base=Path(h)
    install=base/'PolyStrata/PolyStrata'
    (install/'terminal').mkdir(parents=True)
    (base/'systemctl').write_text("""#!/bin/bash
case "$2" in
show) echo "$HOME/PolyStrata/PolyStrata/terminal/run-inkling-ud-q2_k_xl.sh";;
is-active) exit 3;;
*) exit 1;;
esac
""")
    (install/'setup.sh').write_text("""#!/bin/bash
set -eu
while [[ "$1" != --models-dir ]]; do shift; done
test -d "$2"
echo "$2" > "$HOME/selected-path"
touch terminal/run-inkling-ud-q2_k_xl.sh
chmod +x terminal/run-inkling-ud-q2_k_xl.sh
""")
    for exe in (base/'systemctl',install/'setup.sh'): exe.chmod(0o700)
    env=dict(os.environ,HOME=h,PATH=h+':'+os.environ['PATH'])
    env.pop('INKLING_MODELS_DIR',None)
    for custom in (None,base/'model storage'):
        if custom: env['INKLING_MODELS_DIR']=str(custom)
        subprocess.run(['bash',str(root/'fami-start.sh'),'--prepare'],env=env,check=True)
        assert (base/'selected-path').read_text().strip()==str(custom or base/'Documents/models')
