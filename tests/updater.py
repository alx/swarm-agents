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
    logs=list((u.D/'validation-logs').glob('*.log'))
    assert len(logs)==1 and 'Route checks passed' in logs[0].read_text()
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

    # Merge a locally validated head using fake gh and real Git push leases.
    git('branch','-f','main',old)
    git('branch','swarm/test',new)
    target=pr(15,new)
    target['base'].update(ref='main',sha=old)
    target['head'].update(ref='swarm/test')
    target.update(mergeable=True,mergeable_state='clean',merged=False)
    calls=[]
    def fake_gh(path,*args):
        calls.append((path,args))
        if path=='pulls/15':
            return target
        if path=='pulls/15/merge':
            assert args==('--method','PUT','-f','merge_method=merge','-f','sha='+new)
            assert u.WORKER.read_bytes()==b'# old worker'
            git('update-ref','refs/heads/main',new,old)
            target.update(merged=True,state='closed',merged_at='today')
            return {'merged':True,'sha':new}
        if path.startswith('pulls?'):
            return []
        if path=='branches/swarm%2Ftest':
            return {'protected':False}
        raise AssertionError(path)

    args.merge=True
    rows[-1]=target
    with patch.object(u,'gh',fake_gh),patch.object(u,'test',side_effect=RuntimeError('test failure')):
        reject(lambda:u.update(args))
        assert not calls
    with patch.object(u,'gh',fake_gh),patch.object(u,'test',lambda sha:None):
        with patch.object(u,'github_json',return_value=response([dict(good,conclusion='failure')])):
            reject(lambda:u.update(args))
        assert not calls
        with patch.dict(target['base'],ref='other'):
            reject(lambda:u.update(args))
        with patch.dict(target,mergeable_state='blocked'):
            reject(lambda:u.update(args))
        with patch.dict(target['head'],sha=old):
            reject(lambda:u.update(args))
        assert not any(path.endswith('/merge') for path,_ in calls)
        u.update(args)
        assert not git('branch','--list','swarm/test')
        assert git('rev-parse','main')==new
        assert u.WORKER.read_bytes()==(ROOT/'swarm.py').read_bytes()
        u.update(args)
        stale=dict(target,state='open',merged_at=None,merged=False)
        with patch.object(u,'api',side_effect=lambda path:rows if path.startswith('?') else stale),patch.object(u,'validation') as validation:
            u.update(args)
            validation.assert_not_called()
        assert json.loads((u.D/'deployments.json').read_text())[0]['pr']==15
        assert sum(path.endswith('/merge') for path,_ in calls)==1
        git('branch','swarm/test',alt)
        reject(lambda:u.cleanup(15,new,'swarm/test'))
        assert git('rev-parse','swarm/test')==alt
        git('branch','-f','swarm/test',new)
        with patch.object(u,'gh',lambda path,*a: target if path=='pulls/15' else [True]):
            reject(lambda:u.cleanup(15,new,'swarm/test'))
        assert git('rev-parse','swarm/test')==new
    print('Merge checks passed')
    with patch.object(u,'systemctl'),patch.object(u,'gh',fake_gh),patch.object(u.sp,'run'),patch('shutil.which',return_value='/usr/bin/gh'):
        u.enable(True)
        assert 'update.py apply --merge' in (u.UNITS/(u.UNIT+'.service')).read_text()
        u.enable(False)
        assert '--merge' not in (u.UNITS/(u.UNIT+'.service')).read_text()
