"""Offline Git PR fixtures, real regression suites and stubbed GitHub metadata."""
import json, tempfile, subprocess as sp, sys, os, shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import update as u

def pr(n,sha):
    repo={'full_name':u.REPO}
    return dict(number=n,head=dict(sha=sha,repo=dict(repo)),base=dict(repo=repo),
                user={'login':'alx'},state='open',draft=False)

def reject(fn):
    try:
        fn()
    except (RuntimeError,sp.CalledProcessError):
        return
    raise AssertionError('Expected rejection')

with tempfile.TemporaryDirectory() as td:
    home=Path(td)
    repo=home/'git'
    u.D=home/'state'
    u.D.mkdir()
    u.WORKER=u.D/'swarm'
    u.CACHE=u.D/'updates.git'
    u.UPDATER=u.D/'update.py'
    u.CLEAN['HOME']=str(u.D)
    u.REMOTE=str(repo)
    u.UNITS=home/'units'
    sp.run(['git','init','-q',repo],check=True)
    def git(*args):
        return sp.check_output(['git','-C',repo,'-c','user.name=Test','-c','user.email=test@example.com',*args],text=True).strip()
    def commit(n):
        git('add','.')
        git('commit','-qm',str(n))
        git('update-ref',f'refs/pull/{n}/head','HEAD')
        return git('rev-parse','HEAD')
    u.WORKER.write_text('# old worker')
    (repo/'swarm.py').write_bytes(u.WORKER.read_bytes())
    old=commit(14)
    for f in ('swarm.py','install.sh','update.py'):
        shutil.copy(ROOT/f, repo/f)
    shutil.copytree(ROOT/'tests',repo/'tests',ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copytree(ROOT/'.github',repo/'.github')
    new=commit(15)
    rows=[pr(14,old),pr(15,new)]
    u.api=lambda suffix: rows if suffix.startswith('?') else rows[-1]
    test=pr(99,new)
    assert not u.eligible(dict(test,user={'login':'other'}))
    assert not u.eligible(dict(test,draft=True))
    assert not u.eligible(dict(test,state='closed'))
    test['head']['repo']['full_name']='other/fork'
    assert not u.eligible(test)
    args=SimpleNamespace(pr=None,action='check')
    good=dict(id=42,run_attempt=1,event='pull_request',status='completed',conclusion='success',
              path=u.WORKFLOW,head_sha=new,head_repository={'full_name':u.REPO},pull_requests=[{'number':15}])
    def response(runs):
        return dict(total_count=len(runs),workflow_runs=runs)
    u.github_json=lambda url:response([good])
    for runs in ([],[dict(good,head_sha=old)],[dict(good,pull_requests=[{'number':99}])],
                 [dict(good,event='push')],[dict(good,path='other.yml')],
                 [good,dict(good,id=43,status='queued',conclusion=None)],
                 [dict(good,conclusion='failure')],[dict(good,conclusion='cancelled')]):
        with patch.object(u,'github_json',return_value=response(runs)):
            reject(lambda:u.update(args))
    with patch.object(u,'WORKFLOW_SHA256','wrong'):
        reject(lambda:u.update(args))
    u.update(args)
    assert u.WORKER.read_text()=='# old worker'
    args.action='apply'
    with patch.object(u,'test',lambda sha:None), patch.object(u,'github_json',
            side_effect=[response([good]),response([dict(good,run_attempt=2)])]):
        reject(lambda:u.update(args))
    assert u.WORKER.read_text()=='# old worker'
    with patch.object(u,'test',side_effect=RuntimeError('test failure')):
        reject(lambda:u.update(args))
    assert u.WORKER.read_text()=='# old worker'
    with patch.object(u,'test',lambda sha:None),patch.object(u,'api',lambda s: rows if s.startswith('?') else pr(15,old)):
        reject(lambda:u.update(args))
    with patch.object(u,'test',lambda sha:None),u.locked('worker.lock'):
        reject(lambda:u.update(args))
    u.update(args)
    assert u.WORKER.read_bytes()==(ROOT/'swarm.py').read_bytes()
    assert (u.D/'swarm.previous').read_text()=='# old worker'
    u.update(args)
    reject(lambda:u.select({14:old},u.WORKER.read_bytes(),14))
    git('checkout','-q',old)
    (repo/'swarm.py').write_text('# alternate')
    alt=commit(16)
    u.fetch({16:alt})
    (u.D/'installed.sha').unlink()
    reject(lambda:u.select({14:old,15:new,16:alt},b'# old worker',None))
    with patch.object(u,'systemctl') as ctl:
        u.enable()
        ctl.assert_called_with('enable','--now',u.UNIT+'.timer')
        (u.D/'.owned-v1').touch()
        with patch.object(sys,'argv',['update.py','rollback']):
            u.main()
        assert u.WORKER.read_text()=='# old worker'
    print('Updater checks passed')
