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
    s.lock()
    s.mark_active('qa')
    status=client.get('/status').json
    assert status['current']['role']=='qa'
    assert status['jobs'][0]['task']=='Private task'
    assert 'private' not in json.dumps(status['info']).lower()
    s.fd.close()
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
