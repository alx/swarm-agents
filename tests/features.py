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

    auth=Path(home)/'.pi/agent/auth.json'
    auth.parent.mkdir(parents=True,exist_ok=True)
    auth.write_text(json.dumps({'demo':{'type':'api_key','key':'!bad'}}))
    reject(lambda:s.pi_auth('demo'))
    auth.write_text(json.dumps({'demo':{'type':'api_key','key':'fixture'},'other':{}}))
    def fake_pi(*args,**kw):
        if '--list-models' in args[0]: return subprocess.CompletedProcess([],0,'demo model 128k')
        assert list(json.loads((Path(kw['env']['PI_CODING_AGENT_DIR'])/'auth.json').read_text()))==['demo']
        return subprocess.CompletedProcess([],0,'READY')
    with patch.object(s.sp,'run',side_effect=fake_pi):
        assert ('demo','model') in s.pi_catalog()
        assert s.native_pi(dict(provider='demo',model='model'),'ping','probe')=='READY'


    route=dict(provider='example',model='test')
    for _ in range(2): s.record('planner','TimeoutError',s.describe(route),s.time.monotonic())
    assert s.cooling(route)
    s.record('probe','response',s.describe(route),s.time.monotonic())
    assert not s.cooling(route)


    root=s.D/'fakeproc'
    (root/'pressure').mkdir(parents=True)
    (root/'meminfo').write_text('MemAvailable: 1000 kB')
    (root/'pressure/cpu').write_text('some avg10=1 avg60=36.0')
    (root/'pressure/memory').write_text('full avg10=1 avg60=8.0')
    assert set(s.pressure_reasons(root))>={'cpu','memory','ram'}


    (s.D/'specialist-reviewer').write_text('Check accessibility')
    assert 'accessibility' in s.specialize('reviewer','task')
    assert s.specialize('developer','task')=='task'
    reject(lambda:s.specialist(['../invalid']))


    assert len(s.distinct_jobs([{'repo':'a'},{'repo':'a'},{'repo':'b'}],2))==2
    reject(lambda:s.parallel(['6']))
    with s.endpoint_slot({'host':'fami-1'}):
        with s.endpoint_slot({'host':'uncanny'}): pass


    bp=s.D/'budget.json'
    bp.write_text('[10,6]')
    command=[]
    rid=s.reserve_cloud(route,command)
    reject(lambda:s.reserve_cloud(route,[]))
    msg=dict(role='assistant',content=[dict(type='text',text='READY')],usage=dict(totalTokens=50,cost=dict(total=.12)))
    assert s.metered_answer(json.dumps(dict(type='message_end',message=msg)),rid)=='READY'
    assert tuple(s.db.execute('select tokens,cents from spend').fetchone())==(50,12)
    bp.unlink()


    item=dict(title='Chart',body='Issue details',state='open',number=3,html_url='https://github.com/alx/sample/issues/3')
    def fixture_git(repo,*args):
        return {'rev-parse':str(repo) if args[1]=='--show-toplevel' else 'sha','remote':'git@github.com:alx/sample.git','ls-tree':'100644','cat-file':'3','show':'abc'}[args[0]]
    with patch.object(s,'git',side_effect=fixture_git),patch.object(s.sp,'run',return_value=subprocess.CompletedProcess([],0,json.dumps(item))):
        s.issue([home,'3','sample.py'])
        reject(lambda:s.issue([home,'3','sample.py']))
        assert s.db.execute('select state from jobs order by id desc').fetchone()[0]=='exploring'


    with patch.object(s,'lock'),patch.object(s,'git',side_effect=fixture_git):
        s.campaign(['create','weekly-check','Inspect charts',home,'sample.py'])
        s.campaign(['pause','weekly-check'])
        s.enqueue_audits()
        assert s.db.execute('select last_job from audits').fetchone()[0] is None
        s.campaign(['resume','weekly-check'])
        s.enqueue_audits()
        assert s.db.execute('select last_job from audits').fetchone()[0]
        s.campaign(['remove','weekly-check'])
        assert not s.db.execute('select * from audits').fetchall()


    s.record('developer','response','primary/vendor/model',job=8)
    reject(lambda:s.independent_choices(8,[dict(model='vendor/model')]))
    reject(lambda:s.independent_choices(99,[dict(model='other')]))
    assert s.independent_choices(8,[dict(model='other')])==[dict(model='other')]


    cfg={'backends':{'a':{},'b':{},'c':{'cloud':True}}}
    assert s.calibration_order(['a','c','b'],cfg,{'b':.5})==['b','c','a']
    reject(lambda:s.calibrate(['planner','--cloud']))


    with patch.object(s,'routes',return_value=[route]),patch.object(s,'backend',return_value='available'):
        s.ping_nodes()
        assert s.node_status()[0]['state']=='listed'
    with patch.object(s,'routes',return_value=[route]),patch.object(s,'backend',side_effect=ValueError()):
        s.ping_nodes()
        assert s.node_status()[0]['state']=='offline'
    with s.db: s.db.execute('update heartbeats set checked=0')
    assert s.node_status()[0]['state']=='stale'


    with patch.object(s.sp,'run') as ctl:
        s.service(['heartbeat','enable'])
        unit=Path(home)/'.config/systemd/user/lamai-swarm-heartbeat.service'
        assert 'nodes watch' in unit.read_text()
        unit.write_text('other')
        reject(lambda:s.service(['heartbeat','enable']))
        reject(lambda:s.service(['other','enable']))


    s.check_window('x'*5632,8192)
    reject(lambda:s.check_window('x'*5633,8192))
    reject(lambda:s.check_window('é'*3000,8192))
    s.check_window('a'*46000,500224)

    (s.D/'parallel-0.json').write_text(json.dumps(dict(pid=99,job=13,role='planner',started=s.time.time())))
    assert s.parallel_status(['99'])[0]['job']==13
    assert not s.parallel_status(['98'])

    reject(lambda:s.gpu(['add','gpu','-oOption=bad']))
    s.gpu(['add','lab','tester@lab'])
    with patch.object(s.sp,'run',return_value=subprocess.CompletedProcess([],0,'5000,8192,49,12')):
        s.sample_gpus()
    assert s.gpu_rows()[0]['temp_c']==49
    s.gpu(['remove','lab'])


    s.slot_index=1
    x,y,z=dict(host='x'),dict(host='y'),dict(cloud=True)
    order=s.dispatch_order([x,y,z])
    assert next(order)==(x,False)
    x['_busy']=True
    assert list(order)==[(y,False),(x,True),(z,True)]
    with s.endpoint_slot(x):
        with s.endpoint_slot(x,False) as available: assert not available
    del s.slot_index

    with patch.object(s,'pi_catalog',return_value={('deepinfra','demo')}),patch.object(s,'pi_auth'):
        reject(lambda:s.deepinfra_checks('planner','demo'))
        (s.D/'cloud-limit').write_text('20')
        (s.D/'budget.json').write_text('[50,5]')
        s.deepinfra_checks('planner','demo')
        reject(lambda:s.deepinfra_checks('probe','demo'))
        (s.D/'budget.json').unlink()


    assert s.quality_score('repair','{"old":"a-b","new":"a+b"}')==(2,2)
    assert s.quality_score('planner','{"actual":3}')==(1,3)
    assert s.quality_score('reviewer','{"defect":false}')[0]==0


    with patch.object(s,'lock'):
        s.depends(['2','3'])
        reject(lambda:s.depends(['3','2']))
        reject(lambda:s.depends(['2','2']))
        s.depends(['2','clear'])
        assert not s.db.execute('select * from dependencies').fetchall()


    votes=[dict(vote=v,reason='test') for v in ['accept','revise','revise','accept']]
    with patch.object(s,'opinion',side_effect=votes) as mocked:
        assert s.deliberate([dict(model='x'),dict(model='y')],'task')['outcome']=='human_review'
        assert mocked.call_count==4
    reject(lambda:s.deliberate([dict(model='x'),dict(model='y',cloud=True)],'task'))


    with s.db:
        s.db.execute('insert into notes(repo,note) values(?,?)',('project-a','Test Hugo charts'))
        s.db.execute('insert into notes(repo,note) values(?,?)',('project-b','Check charts'))
    assert s.retrieve('Hugo charts',set())[0]['score']==2
    assert len(s.retrieve('charts',{'project-b'}))==1


    project=s.inventory(['hugo.toml','package.json','test_data.py','nested/test_secret.py','.env'])
    assert project['profiles']==['python','node','hugo']
    assert 'nested/test_secret.py' not in project['suggestions']


    with patch.object(s.sp,'run',return_value=subprocess.CompletedProcess([],0,b'ok')) as docker:
        s.run_tests(None,{'calc.test.js':'test()'})
        cmd=docker.call_args.args[0]
        assert '--network=none' in cmd and '--read-only' in cmd and './calc.test.js' in cmd
        s.run_tests(None,{'hugo.toml':'','layouts/index.html':'hello'})
        assert 'lamai-hugo:local' in docker.call_args.args[0]
        reject(lambda:s.web_qa({'../calc.test.js':'test()'},False))

    ref={'repo':{'full_name':'alx/demo'},'sha':'a'*40}
    checks={'total_count':1,'check_runs':[dict(name='build',conclusion='failure',status='completed')]}
    with patch.object(s.sp,'run',side_effect=[subprocess.CompletedProcess([],0,json.dumps(v)) for v in
          [dict(head=ref,base=ref,state='open'),checks]]):
        assert s.pr_metadata('alx/demo','3')['failed']==['build']


    with patch.object(s,'lock'),patch.object(s,'git',side_effect=fixture_git):
        s.campaign(['create','follow','Inspect',home,'sample.py'])
        s.enqueue_audits()
        job=s.db.execute('select last_job from audits').fetchone()[0]
        s.save(job,'report',result=json.dumps(dict(summary='sample',experiments=['Add a test'])))
        s.manager_cycle()
        s.manager_cycle()
        plans=s.manager_summary()['plans_today_utc']
        assert len(plans)==1 and plans[0]['source']==job
        assert s.db.execute('select state from jobs where id=?',(plans[0]['job'],)).fetchone()[0]=='queued'


    # Several eligible reports for one repo must not block other repos.
    real_manager_db=s.db
    test_db=s.sqlite3.connect(':memory:')
    test_db.row_factory=s.sqlite3.Row
    target=Path(home)/'manager-fixture'
    target.mkdir()
    with test_db,patch.object(s,'db',test_db),patch.object(s,'D',target), \
         patch.object(s,'git',return_value='abc'),patch.object(s,'manager_summary',return_value={}):
        for table in ('jobs','audits','campaigns','events','followups'):
            ddl=real_manager_db.execute("select sql from sqlite_master where name=?",(table,)).fetchone()[0]
            test_db.execute(ddl)
        for i,repo in ((1,'other-repo'),(2,'same-repo'),(3,'same-repo')):
            test_db.execute("insert into jobs(id,repo,base,state,context,result) values(?,?,'abc','report',?,?)",
                            (i,repo,json.dumps(dict(task='Review')),json.dumps(dict(experiments=['Add a fixture']))))
            test_db.execute('insert into audits(id,last_job) values(?,?)',(i,i))
            test_db.execute('insert into campaigns values(?,?,0)',(repo,i))
            s.record('state','report',job=i)
        with patch.object(s.time,'strftime',return_value='2030-01-01'):
            s.manager_cycle()
            assert [r[0] for r in test_db.execute('select source from followups order by source')]==[1,3]
            assert test_db.execute('select count(*) from jobs').fetchone()[0]==5
        with patch.object(s.time,'strftime',return_value='2030-01-02'):
            s.manager_cycle()
            assert [r[0] for r in test_db.execute('select source from followups order by source')]==[1,2,3]
            assert test_db.execute('select count(*) from jobs').fetchone()[0]==6
    test_db.close()


    events=[dict(type='message_update',assistantMessageEvent=dict(type='text_delta',delta='a')),
            dict(type='message_end',message=dict(role='assistant',usage=dict(output=3),content=[dict(type='text',text='abc')]))]
    with patch.object(s.time,'monotonic',return_value=1.5):
        assert s.read_stream(map(json.dumps,events),1)==('abc',500,3)
    reject(lambda:s.read_stream([],1))


    (s.D/'quality-interval').write_text('60')
    with patch.object(s,'quality') as quality:
        s.idle_quality()
        s.idle_quality()
        quality.assert_called_once_with(['planner'],locked=True)
    (s.D/'quality-interval').unlink()


    with patch.object(s,'lock'):
        s.identity(['create','explorer','Scout','Question inference assumptions'])
        s.identity(['use','explorer','Scout'])
        assert 'Scout' in s.specialize('explorer','question')
        reject(lambda:s.identity(['use','explorer','Missing']))
        assert 'Scout' in s.specialize('explorer','question')
        s.identity(['reset','explorer'])


    s.active_job=1
    s.transcript('planner','demo','invisible')
    assert not s.db.execute('select * from messages').fetchall()
    (s.D/'transcripts').touch()
    s.transcript('planner','demo','api_key=example')
    assert 'omitted' in s.db.execute('select body from messages').fetchone()[0]
    s.active_job=None


    with patch.object(s,'backend',return_value='{"idea":"count","experiment":"sample"}'):
        assert s.workshop_round(route,'Question')['experiment']=='sample'
    with patch.object(s,'backend',return_value='{}'):
        reject(lambda:s.workshop_round(route,'Question'))


    with patch.object(s,'git',side_effect=fixture_git):
        _,items=s.mission_contexts(Path(home),[dict(task='Test',files=['x.py'])])
        assert json.loads(items[0])['files']=={'x.py':'abc'}
        reject(lambda:s.mission_contexts(Path(home),[dict(task='Test',files=['../x'])]))


    fixture=dict(state='report',id=10,base='sha',context=ctx,result=json.dumps(dict(summary='sample',evidence=[dict(path='a.py',quote='foo')])))
    fixture['context']=json.dumps(dict(files={'a.py':'foo'}))
    with patch.object(s,'mission_rows',return_value=[fixture]),patch.object(s,'lock'),patch.object(s,'ask',return_value='{"summary":"report","actions":[{"action":"test","sources":["99.0"]}]}'):
        reject(lambda:s.synthesize(['10']))


    assert s.imports_for('lib/a.py','from . import b',{'lib/b.py'})==['lib/b.py']
    assert s.imports_for('web/a.ts','import x from "./b"',{'web/b.ts'})==['web/b.ts']


    with patch.object(s,'source_text_blob',return_value='Industrial flow') as blob:
        assert s.refresh_index(home,'1',{'a.py':'aaa'})['changed']==1
        assert s.refresh_index(home,'2',{'a.py':'aaa'})['reused']==1
        assert s.refresh_index(home,'3',{})['deleted']==1
        blob.assert_called_once()


    docs={'a':{'flight':4,'aircraft':2},'b':{'aircraft':2,'takeoff':2},'c':{'vendor':1}}
    hits=s.semantic_hits(docs,'flight')
    assert [r['path'] for r in hits]==['a','b'] and hits[1]['related']==['aircraft']
    assert s.semantic_hits(docs,'unknown')==[]


    left=dict(provider='gpu',model='one')
    right=dict(provider='gpu',model='two')
    with patch.object(s,'ratings',return_value=[dict(role='developer',backend='gpu/one',votes=3,score=.2),
          dict(role='developer',backend='gpu/two',votes=3,score=.8)]):
        assert s.learned_order('developer',[left,right])==[right,left]
        assert s.learned_order('planner',[left,right])==[left,right]


    assert s.complexity({'task':'fix concurrency bug'},'small')=='complex'
    assert s.complexity({},'small')=='routine'
    assert s.delegate_order('complex',[left,right],{'complex':'gpu/two'})==[right,left]


    with s.db:
        s.db.execute('insert into priority values(2,20)')
        s.db.execute('insert into dependencies values(2,3)')
    assert 2 not in [r['id'] for r in s.eligible_backlog(s.db)]
    with s.db: s.db.execute('delete from dependencies where job=2')
    assert s.eligible_backlog(s.db)[0]['id']==2


    assert 'ranking' in s.executive_summary()


    # A bad quote cannot pass validation. Retry IDs resolve only against pinned text.
    evidence_data=dict(task='Inspect',files={'a.py':'first\n\n  real line\n'})
    valid=dict(summary='report',uncertainties=[],experiments=['check'],evidence=['1.3'])
    bad=json.dumps(dict(valid,evidence=[dict(path='a.py',quote='invented')]))
    with patch.object(s,'ask',side_effect=[bad,json.dumps(valid)]) as calls:
        report=json.loads(s.explore(json.dumps(evidence_data)))
        assert report['evidence']==[dict(path='a.py',quote='  real line')]
        assert '1.3' in calls.call_args.args[0]
    _,source=s.numbered_research(evidence_data)
    reject(lambda:s.validate_research(json.dumps(dict(valid,evidence=['1.2'])),evidence_data,source))
    reject(lambda:s.validate_research(bad,evidence_data,source))
    assert json.loads(s.validate_research('```json\n'+json.dumps(report)+'\n```',evidence_data))==report
    with s.db:
        for i,state in [(101,'report'),(102,'paused-exploring'),(103,'paused-exploring')]:
            s.db.execute('insert into jobs(id,repo,state,context,result) values(?,?,?,?,?)',(i,'repo',state,json.dumps(evidence_data),'old'))
            s.db.execute('insert into missions values(101,?)',(i,))
    with patch.object(s,'lock'),patch.object(s,'explore',return_value=json.dumps(report)) as worker:
        s.record('explorer','response','A/original',job=102)
        s.missions(['resume','101'])
        assert worker.call_count==2
        assert s.mission_rows(101)[0]['result']=='old'

    assert '1.3' in calls.call_args_list[0].args[0]

    s.record('explorer','response','A/original',job=102)
    s.record('research-validation','quote-mismatch #12','A/original',job=102)
    assert s.validation_counts(101)['A/original']['reasons']=={'quote-mismatch':1}

    s.live_backend='B/model'
    with patch.object(s,'ask',return_value='{"verdict":"supported","reason":"ok","citations":["0"]}') as review:
        assert s.peer_check(s.mission_rows(101)[1])['verdict']=='supported'
        assert review.call_args.kwargs['exclude_author']=='A/original'
        assert s.peer_check(s.mission_rows(101)[1])['backend']=='B/model'
        assert review.call_count==1

    assert s.referenced_paths(dict(report,uncertainties=['Missing site.js and auth.json']),['js/site.js','auth.json','other.js'],{})==['js/site.js']

    with s.db: s.db.execute('update jobs set result=? where id=101',(json.dumps(report),))
    with patch.object(s,'lock'),patch.object(s,'ask',return_value='[{"left":"101.0","right":"101.0","reason":"x"}]'):
        reject(lambda:s.detect_conflicts(101))
    with patch.object(s,'lock'),patch.object(s,'ask',return_value='[]'):
        s.detect_conflicts(101)
        assert s.conflicts_for(s.mission_rows(101))==[]

    assert list(s.confidence(s.mission_rows(101)))[1]['score_of_4']==3
    (s.D/'independent-review').touch()
    with patch.object(s,'ranked',return_value=[dict(provider='alias',model='SAME')]),patch.object(s,'mark_active'):
        try: s.ask('review','reviewer',exclude_author='source/same')
        except s.NoBackend: pass
        else: raise AssertionError('author allowed')
    (s.D/'independent-review').unlink()

    synthesis=dict(summary='example',base='abc',actions=[dict(action='Improve tests',sources=['102.0'])],evidence={'102.0':report['evidence'][0]})
    with s.db: s.db.execute('insert into syntheses values(101,?)',(json.dumps(synthesis),))
    key=next(s.proposals(101))['key']
    with patch.object(s,'lock'),patch.object(s,'mission_contexts',return_value=('abc',['{}'])):
        s.propose(['101',key,'a.py'])
        reject(lambda:s.propose(['101',key,'a.py']))
        assert s.db.execute('select state from jobs where id=?',(next(s.proposals(101))['queued_job'],)).fetchone()[0]=='queued'

    assert any(e['outcome']=='quote-mismatch #12' for e in s.mission_timeline(s.db,101))
    assert 'timeline' in s.executive_summary()

    assert next(s.mission_usage(101))['measured_output_tokens'] is None
    with s.db: s.db.execute("insert into inference(job,role,output_tokens) values(102,'explorer',31)")
    assert list(s.mission_usage(101))[1]['measured_output_tokens']==31

    markdown='\n\n'.join(s.briefing_markdown(101))
    assert '102.0 a.py' in markdown and '## Mission 103' in markdown and '    Improve tests' in markdown

    with patch.object(s,'lock'),patch.object(s,'mission_contexts',return_value=('new',[json.dumps(evidence_data)]*3)):
        s.schedule_repeat(101,'on')
        with s.db: s.db.execute('update repeat_batches set due=0')
        s.enqueue_repeats()
        latest=s.db.execute('select latest from repeat_batches').fetchone()[0]
        assert latest!=101
        reject(lambda:list(s.mission_changes(latest)))
        with s.db: s.db.execute("update jobs set state='report',result=? where id>=?",(json.dumps(report),latest))
        assert list(s.mission_changes(latest))[0]['changed_files']==[]
        s.schedule_repeat(101,'off')

    assert s.research_backlog(101)==[]
    synthesis['actions'].extend([dict(action='check',sources=['102.0']),dict(action='review',sources=['103.0'])])
    with s.db: s.db.execute('update syntheses set body=? where batch=101',(json.dumps(synthesis),))
    assert [r['priority'] for r in s.research_backlog(101)]==[2,3]
    with patch.object(s,'conflicts_for',return_value=[dict(left='102.0',right='101.0')]):
        assert s.research_backlog(101)[0]['stage']=='investigate'

    import io, contextlib
    with contextlib.redirect_stdout(io.StringIO()) as output:
        s.main(['manager','backlog','101'])
    assert json.loads(output.getvalue())==s.research_backlog(101)
    with s.db: s.db.execute('update peer_checks set body=? where job=102',(json.dumps(dict(verdict='insufficient')),))
    with patch.object(s,'lock'),patch.object(s,'ask',return_value='```json\\n{"verdict":"supported","reason":"ok","citations":["a.py"]}\\n```'.replace('\\n','\n')) as peer:
        s.main(['missions','recheck','101'])
        s.main(['missions','recheck','101'])
        assert peer.call_count==1 and 'real line' in s.fit_review(peer.call_args.args[0],peer.call_args.kwargs['review_row'],32768)
    assert s.peer_result(s.mission_rows(101)[1])['scope']=='pinned-context'
    assert s.review_json('```json\n[]\n```')==[]

    s.active_job=None
    (s.D/'independent-review').touch()
    with patch.object(s,'lock'),patch.object(s,'mark_active'),patch.object(s,'ranked',return_value=[dict(provider='local',model='test')]),patch.object(s,'endpoint_slot',side_effect=lambda *a:contextlib.nullcontext(True)),patch.object(s,'backend',side_effect=['bad','[]','bad','bad']) as infer:
        s.main(['missions','conflicts','101'])
        assert infer.call_count==2 and infer.call_args.args[2]=='reviewer'
        reject(lambda:s.main(['missions','conflicts','101']))
        assert s.conflicts_for(s.mission_rows(101))==[]
        reject(lambda:s.ask('code review','reviewer'))
        assert infer.call_count==4
    (s.D/'independent-review').unlink()

    sample=dict(context=json.dumps(dict(files={'a.py':'x'*31000})),result=json.dumps(report))
    assert json.loads(s.fit_review('',sample,32768))['a.py']['partial']
    assert not json.loads(s.fit_review('',sample,500224))['a.py']['partial']
    assert len(s.fit_review('prefix',sample,8192).encode())<=8192-2560

    assert s.mission_inventory(s.mission_job(102))[0]['path']=='a.py'
    mixed=dict(sample,context=json.dumps(dict(files={'a.py':'a','b.py':'z'*30000})),complete=True)
    assert len(json.loads(s.fit_review('',mixed,500224))['b.py'])==30000
    try: s.fit_review('',mixed,8192)
    except s.BackendError: pass
    else: raise AssertionError('truncated evidence')

    fixture_claim=dict(id=500,result=json.dumps(dict(report,summary='V1.2 works. F-W is moderate; confidence is possible.')))
    assert len(list(s.claim_rows(fixture_claim)))==4
    assert len({c['key'] for c in s.batch_claims(101)})==6

    one=next(s.claim_rows(s.mission_job(102)))
    opinion=dict(key=one['key'],verdict='supported',reason='present',path='a.py',quote='real line')
    reject(lambda:s.check_opinions([one],[dict(opinion,quote='invented')],evidence_data['files']))
    s.record('explorer','response','A/original',job=102)
    with patch.object(s,'ask',return_value=json.dumps([opinion])) as call:
        s.assess_group(s.mission_job(102),[one])
        assert call.call_args.kwargs['review_row']['complete']
        assert s.claim_result(one)['verdict']=='supported'

    assert s.claim_type('summary','May indicate activity')=='hypothesis'
    assert s.claim_type('experiment','Baseline')=='proposal'
    assert s.claim_type('summary','F-W returns POSSIBLE')=='fact'

    disputed=dict(opinion,verdict='disputed')
    with s.db: s.db.execute('update claim_reviews set body=? where token=?',(json.dumps(disputed),one['key']))
    with patch.object(s,'ask',return_value=json.dumps(dict(text='Narrower claim',path='a.py',quote='real line'))):
        change=s.revise_claim(s.mission_job(102),one,one)
        assert s.revisions_for(one)==[change] and not s.claim_result(change)

    mixed_report=dict(evidence=[dict(path=p,quote=p) for p in ['a','a','b']])
    assert list(s.conflict_sample(mixed_report,3,2))==['3.0','3.2']
    assert s.db.execute("select outcome from events where role='conflict-scan' order by id desc limit 1").fetchone()[0]=='invalid'

    with patch.object(s,'ask',return_value=json.dumps([dict(opinion,key=change['key'])])) as verify_call:
        s.converge_one(s.mission_job(102),one,1)
        assert s.resolved_item(one)['status']=='supported'
        assert verify_call.call_args.kwargs['exclude_author']==change['author']
        assert s.claim_result(one)['verdict']=='disputed'
    reject(lambda:s.converge(101,3))

    stats=list(s.output_alerts([dict(job=i,responses=1,measured_replies=1,measured_output_tokens=t)
                                 for i,t in enumerate([10866,54550,19169,None])]))
    assert stats[1]['alerts']==['high-total','twice-median']
    assert stats[-1]['coverage']=='partial'

    panel=next(r for r in s.executive_summary()['claim_counts'] if r['batch']==101)
    assert panel['revised']==1 and panel['supported']==1 and panel['proposal']==3
    assert 'Narrower claim' not in json.dumps(panel)

    reject(lambda:s.make_spec(101,one['key'],'change','test',['a.py']))
    reject(lambda:s.make_spec(101,change['key'],'change','test',['secret.txt']))
    token,raw=s.make_spec(101,change['key'],'change','test',['a.py'])
    assert json.loads(raw)['evidence']['quote']=='real line'
    with patch.object(s,'lock'):
        s.main(['missions','spec','101',change['key'],'change','test','a.py'])
        assert s.db.execute('select job from research_specs where token=?',(token,)).fetchone()[0] is None

    with patch.object(s,'lock'),patch.object(s,'mission_contexts',return_value=('different',[json.dumps(evidence_data)])) as ctx:
        reject(lambda:s.approve_spec(token))
        ctx.return_value=(None,[json.dumps(evidence_data)])
        s.main(['missions','approve-spec',token])
        reject(lambda:s.approve_spec(token))
    jobid=s.db.execute('select job from research_specs where token=?',(token,)).fetchone()[0]
    assert s.db.execute('select state from jobs where id=?',(jobid,)).fetchone()[0]=='queued'
    candidate=dict(id=jobid,base='base',tree='repo',context=json.dumps(evidence_data))
    with patch.object(s,'git',side_effect=['commit','base','extra.py']),patch.object(s,'verify') as gate:
        reject(lambda:s.approved_commit(candidate))
        assert not gate.called
    with patch.object(s,'git',side_effect=['commit','base','a.py','100644',evidence_data['files']['a.py'],'commit','']),patch.object(s,'snapshot',return_value=evidence_data['files']),patch.object(s,'verify') as gate:
        assert s.approved_commit(candidate)=='commit'
        gate.assert_called_once_with(candidate,0)
    assert 'Claim reviews and proposed corrections' in '\n'.join(s.briefing_markdown(101))
    assert 'verified excerpt' in s.resolved_item(one)['confidence']
