#!/usr/bin/python3 -I
"""Update the single-file worker from alx's cumulative PRs. Optional SHA-guarded merge via gh."""
import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile
import time
from urllib.request import Request, urlopen

REPO = 'alx/swarm-agents'
REMOTE = 'https://github.com/' + REPO + '.git'
API = 'https://api.github.com/repos/' + REPO + '/pulls'
D = Path.home()/'.local/share/lamai-swarm'
CACHE = D/'updates.git'
WORKER = D/'swarm'
UPDATER = D/'update.py'
UNIT = 'lamai-swarm-update'
UNITS = Path.home()/'.config/systemd/user'
MARK = '# managed by swarm-agents update.py'
CLEAN = {'HOME': str(D), 'PATH': '/usr/bin:/bin', 'GIT_TERMINAL_PROMPT': '0',
         'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null',
         'GIT_NO_REPLACE_OBJECTS': '1', 'LANG': 'C.UTF-8'}


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def api(suffix):
    return github_json(API + suffix)


def github_json(url):
    req = Request(url, headers={'User-Agent':'swarm-agents-updater',
                                         'Accept':'application/vnd.github+json'})
    with urlopen(req, timeout=20) as response:
        return json.load(response)


WORKFLOW = '.github/workflows/validate.yml'
WORKFLOW_SHA256 = '6a8dd0ab80a59735780ecec030f76740f0c32ac0c9d6851411a4d927ad975b04'


def validation(n, sha):
    """Treat absent, ambiguous, stale or non-success runs as a hard stop."""
    import hashlib
    require(hashlib.sha256(git('show',sha+':'+WORKFLOW)).hexdigest()==WORKFLOW_SHA256,
            'Workflow differs from the trusted validation definition')
    url = (f'https://api.github.com/repos/{REPO}/actions/runs'
           f'?event=pull_request&head_sha={sha}&per_page=100')
    data = github_json(url)
    rows = data['workflow_runs']
    require(data['total_count']==len(rows),'Incomplete workflow history')
    matches = [r for r in rows if r.get('path')==WORKFLOW
               and r.get('event')=='pull_request' and r.get('head_sha')==sha
               and (r.get('head_repository') or {}).get('full_name')==REPO
               and any(p.get('number')==n for p in r.get('pull_requests',[]))]
    require(matches, f'Missing GitHub Actions validation for PR #{n} at {sha[:12]}')
    run = max(matches,key=lambda r:(r['id'],r['run_attempt']))
    require(run['status']=='completed' and run['conclusion']=='success',
            f"PR #{n} validation: {run['status']} / {run.get('conclusion')}")
    return run['id'],run['run_attempt']


def eligible(pr):
    return (pr['user']['login'] == 'alx' and pr.get('draft') is False
            and (pr['state'] == 'open' or bool(pr.get('merged_at')))
            and all((pr[side]['repo'] or {}).get('full_name') == REPO for side in ('base','head'))
            and re.fullmatch('[a-f0-9]{40}', pr['head']['sha']) is not None)


def candidates():
    result = {}
    for page in range(1, 21):
        rows = api(f'?state=all&per_page=100&page={page}')
        for pr in rows:
            if eligible(pr):
                result[pr['number']] = pr['head']['sha']
        if len(rows) < 100:
            return result
    raise RuntimeError('PR catalog incomplete')


def git(*args):
    return sp.check_output(['git','--git-dir',str(CACHE),*args], env=CLEAN, timeout=120)


def fetch(catalog):
    if not CACHE.exists():
        git('init','--bare','-q')
    # Fetch only eligible refs. Never execute a floating branch or merge ref.
    git('fetch','-q','--no-tags',REMOTE,
        *(f'+refs/pull/{n}/head:refs/swarm/{n}' for n in catalog))
    for n, sha in catalog.items():
        require(git('rev-parse',f'refs/swarm/{n}').decode().strip()==sha,
                f'PR #{n} moved during download. Retry later.')


def ancestor(a, b):
    try:
        git('merge-base','--is-ancestor',a,b)
        return True
    except sp.CalledProcessError as e:
        if e.returncode != 1:
            raise
        return False


def blob(sha):
    return git('show',sha+':swarm.py')


def select(catalog, installed, number):
    marker = D/'installed.sha'
    if marker.exists():
        base = marker.read_text().strip()
        require(re.fullmatch('[a-f0-9]{40}',base) and blob(base)==installed,
                'Worker differs from last managed revision. Refusing overwrite.')
    else:
        matches = []
        for sha in set(catalog.values()):
            if b'swarm.py' in git('ls-tree','--name-only',sha,'--','swarm.py').splitlines():
                if blob(sha)==installed:
                    matches.append(sha)
        require(matches, 'Installed worker does not match an eligible PR. Check local changes.')
        # Only consider heads carrying every matching baseline.
        base = matches[0]
    bases = [base] if marker.exists() else matches
    if number is not None:
        require(number in catalog, 'PR is not eligible')
        catalog = {number:catalog[number]}
    ahead = {n:s for n,s in catalog.items() if all(ancestor(b,s) for b in bases)}
    if number is not None:
        require(ahead, 'PR does not contain the installed revision')
    tips = [(n,s) for n,s in ahead.items() if all(ancestor(other,s) for other in ahead.values())]
    require(not ahead or tips, 'Divergent PRs. Select one with --pr NUMBER.')
    require(ahead or len(bases)==1, 'Ambiguous installed baseline')
    return max(tips) if tips else (None,base)


def record_install(action, pr=None, sha=''):
    path=D/'deployments.json'
    try:
        try:
            rows=json.loads(path.read_text())
        except (ValueError, FileNotFoundError):
            rows=[]
        entry=dict(utc=time.strftime('%Y-%m-%d %H:%M:%S',time.gmtime()),
                   action=action,pr=pr,commit=sha[:12])
        atomic(path,json.dumps([entry]+rows[:49]).encode())
    except Exception:
        print('Warning: could not record deployment')


def atomic(path, content, mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(content)
        os.fchmod(tmp.fileno(),mode)
    os.replace(tmp.name,path)


@contextlib.contextmanager
def locked(name):
    with (D/name).open('a') as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(f'{name} busy. Retry later.') from None
        yield


def test(sha):
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        # Materialize regular files only, no symlinks, submodules or repository hooks.
        for item in git('ls-tree','-rz',sha,'--','install.sh','swarm.py','tests').split(b'\0'):
            if not item:
                continue
            meta, name = item.split(b'\t',1)
            mode, kind, oid = meta.split()
            dest = root/name.decode()
            require(kind==b'blob' and mode in (b'100644',b'100755')
                    and dest.resolve().is_relative_to(root), 'Unexpected test tree')
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(git('cat-file','blob',oid.decode()))
            dest.chmod(0o700 if mode==b'100755' else 0o600)
        env = dict(CLEAN, HOME=work, TMPDIR=work)
        logs = D/'validation-logs'
        logs.mkdir(exist_ok=True,mode=0o700)
        for old in sorted(logs.glob('*.log'),key=lambda f:f.stat().st_mtime,reverse=True)[9:]:
            old.unlink()
        log = logs/f'{time.time_ns()}-{sha[:12]}.log'
        for command in (['python3','-m','py_compile','swarm.py'],
                        ['bash','tests/smoke.sh'], ['python3','tests/routes.py']):
            started=time.monotonic()
            with log.open('ab') as output:
                output.write(('\n$ '+' '.join(command)+'\n').encode())
                output.flush()
                try:
                    sp.run(command, cwd=root, env=env, check=True, timeout=240,
                           stdout=output, stderr=sp.STDOUT)
                except (sp.SubprocessError,OSError) as exc:
                    raise RuntimeError(f'{command[-1]} failed. Details: {log}') from exc
            print(f'PASS {command[-1]} ({time.monotonic()-started:.1f}s)',flush=True)
        print('Validation log:',log)


def gh(path, *fields):
    """Use the host's GitHub CLI credentials only outside the test subprocesses."""
    cmd = ['gh', 'api', '--hostname', 'github.com', f'repos/{REPO}/{path}', *fields]
    return json.loads(sp.check_output(cmd, cwd=D, timeout=60,
                                      env=dict(os.environ, GH_PROMPT_DISABLED='1')))


def verify_target(pr, n, sha):
    require(eligible(pr) and pr['number']==n and pr['head']['sha']==sha,
            'PR author, source or head changed')
    require(pr['base']['ref']=='main', 'Merge mode only accepts PRs targeting main')
    branch = pr['head']['ref']
    require(branch not in ('main','master','HEAD') and
            re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_./-]*',branch),
            'Refusing reserved or unsupported branch name')
    git('check-ref-format','refs/heads/'+branch)
    return branch


def merge_validated(n, sha, run):
    pr = gh(f'pulls/{n}')
    branch = verify_target(pr,n,sha)
    require(pr['state']=='open' and not pr.get('merged'), 'PR is no longer open')
    require(pr.get('mergeable') is True and pr.get('mergeable_state')=='clean',
            'GitHub merge state is not clean. Retry after checks and reviews.')
    git('fetch','-q','--no-tags',REMOTE,'refs/heads/main')
    main = git('rev-parse','FETCH_HEAD').decode().strip()
    require(main==pr['base']['sha'] and ancestor(main,sha),
            'Update the PR with current main and validate the new head first')
    require(validation(n,sha)==run, 'Validation changed before merge')
    result = gh(f'pulls/{n}/merge','--method','PUT','-f','merge_method=merge','-f','sha='+sha)
    require(result.get('merged') is True, 'GitHub did not confirm merge')
    print(f'Merged #{n} into main at {result["sha"][:12]}', flush=True)
    return branch


def cleanup(n,sha,branch):
    from urllib.parse import quote
    pr = gh(f'pulls/{n}')
    require(verify_target(pr,n,sha)==branch and pr.get('merged') is True,
            'Cannot confirm the merged PR; branch retained')
    git('fetch','-q','--no-tags',REMOTE,'refs/heads/main')
    require(ancestor(sha,'FETCH_HEAD'),'Validated commit missing from main; branch retained')
    ref = 'refs/heads/'+branch
    remote = git('ls-remote','--heads',REMOTE,ref).decode().split()
    if not remote:
        print('Branch already removed:',branch)
        return
    require(remote==[sha,ref], 'Source branch moved; refusing deletion')
    encoded = quote(branch,safe='')
    require(not gh(f'pulls?state=open&base={encoded}&per_page=1')
            and not gh(f'pulls?state=open&head=alx%3A{encoded}&per_page=1'),
            'Another open PR uses this branch; retaining it')
    require(gh('branches/'+encoded).get('protected') is False,
            'Protected branch retained')
    # gh pr merge --delete-branch does not guard a subsequent branch push.
    # An explicit lease lets the remote reject deletion if the tip moved.
    env = dict(os.environ, **CLEAN)
    env['HOME'] = str(Path.home())
    env['GH_PROMPT_DISABLED'] = '1'
    sp.run(['git','--git-dir',str(CACHE),'-c','credential.helper=',
            '-c','credential.helper=!gh auth git-credential',
            'push','--force-with-lease='+ref+':'+sha,REMOTE,':'+ref],
           cwd=D,env=env,check=True,timeout=90)
    print('Deleted remote branch',branch)


def update(args):
    installed = WORKER.read_bytes()
    catalog = candidates()
    require(catalog, 'No eligible PRs')
    fetch(catalog)
    n, sha = select(catalog, installed, args.pr)
    merging = getattr(args,'merge',False) and args.action=='apply'
    if merging and n is not None:
        candidate = api('/'+str(n))
        if not candidate.get('merged_at') and blob(sha)==installed:
            # The public API can briefly retain the open PR after branch deletion.
            candidate=gh(f'pulls/{n}')
            require(candidate['head']['sha']==sha,'PR changed during status check')
        if candidate.get('merged_at'):
            merging = False
        else:
            verify_target(candidate,n,sha)
    if n is None or (blob(sha)==installed and not merging):
        print('Worker already current on eligible lineage', sha[:12])
        return
    print(f'Candidate #{n} {sha}', flush=True)
    run = validation(n,sha)
    print('Required Actions validation passed:',run[0], 'attempt',run[1])
    if args.action=='check':
        return
    test(sha)
    current = api('/'+str(n))
    require(eligible(current) and current['head']['sha']==sha, 'PR changed during tests')
    require(validation(n,sha)==run, 'Validation changed during local tests. Retry later.')
    with locked('worker.lock'):
        require(WORKER.read_bytes()==installed,'Worker changed while testing')
        if merging:
            branch = merge_validated(n,sha,run)
        if not UPDATER.exists():
            atomic(UPDATER, Path(__file__).read_bytes(), 0o700)
        if blob(sha)!=installed:
            atomic(D/'swarm.previous', installed, 0o700)
            atomic(WORKER, blob(sha), 0o700)
        try:
            atomic(D/'installed.sha',(sha+'\n').encode())
        except Exception:
            atomic(WORKER,installed,0o700)
            raise
        (D/'probe-qwen4-ok').unlink(missing_ok=True)
        record_install('merged and installed' if merging else 'installed',n,sha)
    print(f'Installed #{n} {sha[:12]}.')
    if merging:
        cleanup(n,sha,branch)


def systemctl(*args):
    sp.run(['systemctl','--user',*args],check=True)


def enable(merge=False):
    UNITS.mkdir(exist_ok=True,parents=True)
    units = {'service':"""[Unit]
Description=Test and install eligible swarm PR updates
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I %h/.local/share/lamai-swarm/update.py apply
NoNewPrivileges=yes
PrivateTmp=yes
UMask=0077
Nice=15
TimeoutStartSec=12min
""", 'timer':"""[Unit]
Description=Check for swarm PR updates every 30 minutes
[Timer]
OnActiveSec=1min
OnUnitInactiveSec=30min
[Install]
WantedBy=timers.target
"""}
    if merge:
        import shutil
        cli = shutil.which('gh')
        require(cli and re.fullmatch(r'/[a-zA-Z0-9_./-]+',cli),'Install gh on the worker host')
        gh('pulls?state=open&per_page=1')
        sp.run([cli,'auth','status','--hostname','github.com'],check=True,
               stdout=sp.DEVNULL,stderr=sp.DEVNULL)
        units['service'] = units['service'].replace('update.py apply',
            'update.py apply --merge\nEnvironment=PATH='+str(Path(cli).parent)+':/usr/local/bin:/usr/bin:/bin')
    for ext in units:
        path = UNITS/(UNIT+'.'+ext)
        require(not path.exists() or path.read_text().startswith(MARK+'\n'), 'Existing unmanaged unit')
    atomic(UPDATER,Path(__file__).read_bytes(),0o700)
    for ext, text in units.items():
        atomic(UNITS/(UNIT+'.'+ext),(MARK+'\n'+text).encode())
    systemctl('daemon-reload')
    systemctl('enable','--now',UNIT+'.timer')
    print('Update timer enabled. First check in one minute.')


def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',nargs='?',default='check',
                        choices=('check','apply','enable','disable','status','rollback'))
    parser.add_argument('--pr',type=int)
    parser.add_argument('--merge',action='store_true',
                        help='Merge validated main PRs via gh and delete the remote source branch')
    args=parser.parse_args()
    require(not args.merge or args.action in ('enable','apply'),'--merge requires enable or apply')
    require(args.pr is None or args.action in ('check','apply'),'--pr requires check or apply')
    require((D/'.owned-v1').is_file() and WORKER.is_file(),'Install the managed worker first')
    with locked('update.lock'):
        if args.action=='enable':
            enable(args.merge)
        elif args.action=='disable':
            systemctl('disable','--now',UNIT+'.timer')
        elif args.action=='status':
            systemctl('status',UNIT+'.timer','--no-pager')
        elif args.action=='rollback':
            require((D/'swarm.previous').is_file(),'No update backup')
            if (UNITS/(UNIT+'.timer')).exists():
                systemctl('disable','--now',UNIT+'.timer')
            with locked('worker.lock'):
                atomic(WORKER,(D/'swarm.previous').read_bytes(),0o700)
                (D/'installed.sha').unlink(missing_ok=True)
                (D/'probe-qwen4-ok').unlink(missing_ok=True)
                record_install('rollback')
            print('Restored previous worker. Automatic updates disabled.')
        else:
            update(args)


if __name__=='__main__':
    try:
        main()
    except Exception as exc:
        sys.exit(f'Update failed: {exc}')
