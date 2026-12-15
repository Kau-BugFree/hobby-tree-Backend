"""Synthetic Git merges and read-only GitHub metadata. No AWS, network or user repos."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
SPEC=importlib.util.spec_from_file_location('main_scope',ROOT/'scripts/ci/classify-main-change.py')
C=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(C)


class MainScope(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='main-scope-test-')
        self.repo=Path(self.temp.name).resolve()
        self.addCleanup(self.temp.cleanup)
        self.git('init','-q','-b','main')
        self.write('backend.txt','baseline\n')
        self.git('add','.')
        self.git('commit','-qm','baseline')
        self.parent=self.git('rev-parse','HEAD').strip()
        self.sha=self.head=None
        self.calls=[]

    def git(self,*args):
        result=subprocess.run(['git','-c','core.autocrlf=false','-c','core.eol=lf',
                    '-c','user.name=Synthetic CI','-c','user.email=ci@example.invalid',
                    '-C',str(self.repo),*args],capture_output=True,text=True)
        if result.returncode:
            raise RuntimeError('Synthetic git '+args[0]+' failed: '+result.stderr)
        return result.stdout

    def write(self,path,content):
        target=self.repo/path
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(content,encoding='utf8',newline='\n')

    def merge(self,files):
        self.git('checkout','-qb','deploy/443-item-test')
        for name in files:self.write(name,'synthetic change\n')
        self.git('add','.')
        self.git('commit','-qm','item change')
        self.head=self.git('rev-parse','HEAD').strip()
        self.git('checkout','-q','main')
        self.git('merge','--no-ff','-qm','reviewed merge','deploy/443-item-test')
        self.sha=self.git('rev-parse','HEAD').strip()
        self.payload={'before':self.parent,'after':self.sha,'ref':'refs/heads/main',
                      'forced':False,'deleted':False,
                      'repository':{'full_name':C.REPOSITORY,'id':C.REPOSITORY_ID}}
        repo={'full_name':C.REPOSITORY,'id':C.REPOSITORY_ID}
        self.pr={'id':443,'number':443,'state':'closed','draft':False,
                 'merged_at':'2026-12-15T00:00:00Z','merge_commit_sha':self.sha,
                 'base':{'ref':'main','repo':repo},
                 'head':{'sha':self.head,'ref':'deploy/443-item-test','repo':repo}}
        rows=C.changes(self.repo,self.parent,self.sha)
        self.checks=[];self.runs={}
        workflow_ids={}
        for index,(name,workflow) in enumerate(C.required_checks(rows).items(),1):
            run_id=workflow_ids.setdefault(workflow,len(workflow_ids)+100)
            suite_id=run_id+1000
            self.checks.append({'id':index,'name':name,'head_sha':self.head,'status':'completed',
                'conclusion':'success','app':{'slug':'github-actions'},'check_suite':{'id':suite_id},
                'details_url':f'https://github.com/{C.REPOSITORY}/actions/runs/{run_id}/job/{index}'})
            self.runs[run_id]={'display_title':'PR 443 into main','id':run_id,'head_sha':self.head,'event':'pull_request',
                'status':'completed','conclusion':'success','path':workflow,'check_suite_id':suite_id,
                'repository':repo,'head_repository':repo}

    def api(self,path):
        self.calls.append(path)
        if path.startswith(f'commits/{self.sha}/pulls?'):
            return [self.pr]
        if path.startswith(f'commits/{self.head}/check-runs?'):
            return {'check_runs':self.checks,'total_count':len(self.checks)}
        if path.startswith('actions/runs/'):
            return self.runs[int(path.rsplit('/',1)[1])]
        raise AssertionError('Unexpected API path')

    def result(self):
        return C.classify(self.repo,self.sha,'push',self.payload,self.api)

    def test_reviewed_item_only_skips_every_backend_phase(self):
        self.merge(['deploy/ai-integration/matching/matching_fix.py'])
        result=self.result()
        self.assertIs(result['backend_required'],False)
        self.assertEqual(result['verifiedChecks'],5)
        self.assertEqual(result['reason'],'AI_ONLY_NO_BACKEND_PUBLICATION_OR_DEPLOYMENT')

    def test_past_440_style_item_and_ai_release_scope(self):
        self.merge(['deploy/ai-integration/security-review.json','deploy/ai-release/agent_config.py'])
        self.assertFalse(self.result()['backend_required'])
        self.assertEqual(self.result()['verifiedChecks'],6)

    def test_single_backend_file_always_keeps_original_path_without_api(self):
        self.merge(['deploy/ai-integration/file.py'])
        for path in ('src/main/java/App.java','src/main/resources/db/migration/V99__x.sql',
                     'Dockerfile','scripts/ci/main-release.py','.github/workflows/ecr-push.yml',
                     'deploy/next-activity/config.json','deploy/ai-integration-escape/file.py'):
            rows=[{'path':'deploy/ai-integration/file.py','oldMode':'100644','newMode':'100644','status':'M'},
                  {'path':path,'oldMode':'000000','newMode':'100644','status':'A'}]
            with self.subTest(path=path),patch.object(C,'changes',return_value=rows):
                self.assertTrue(self.result()['backend_required'])
                self.assertEqual(self.calls,[])

    def test_real_mixed_merge_and_rename_cannot_skip(self):
        self.merge(['deploy/ai-integration/file.py','src/main/java/App.java'])
        self.assertTrue(self.result()['backend_required']);self.assertFalse(self.calls)
        self.assertFalse(C.allowed({'path':'deploy/ai-integration/link','oldMode':'000000','newMode':'120000','status':'A'}))
        self.assertFalse(C.allowed({'path':'deploy/ai-integration/module','oldMode':'000000','newMode':'160000','status':'A'}))

    def test_real_backend_to_ai_rename_is_not_hidden(self):
        self.git('checkout','-qb','deploy/443-rename')
        (self.repo/'deploy/ai-integration').mkdir(parents=True)
        self.git('mv','backend.txt','deploy/ai-integration/moved.txt')
        self.git('commit','-qm','rename')
        self.git('checkout','-q','main');self.git('merge','--no-ff','-qm','merge','deploy/443-rename')
        self.sha=self.git('rev-parse','HEAD').strip()
        payload={'before':self.parent,'after':self.sha,'ref':'refs/heads/main','forced':False,'deleted':False,
                 'repository':{'full_name':C.REPOSITORY,'id':C.REPOSITORY_ID}}
        self.assertTrue(C.classify(self.repo,self.sha,'push',payload,self.api)['backend_required'])
        self.assertFalse(self.calls)

    def test_noncanonical_paths_rejected(self):
        for path in ('/deploy/ai-integration/a','deploy/ai-integration/../main-release/x',
                     'deploy/ai-integration//a','deploy/ai-integration\\a','deploy/ai-integration/a\n'):
            with self.subTest(path=path):self.assertFalse(C.canonical(path))

    def test_manual_dispatch_and_batch_push_never_skip(self):
        self.merge(['deploy/ai-integration/a.py'])
        self.assertTrue(C.classify(self.repo,self.sha,'workflow_dispatch',{},self.api)['backend_required'])
        self.payload['before']='a'*40
        self.assertTrue(self.result()['backend_required']);self.assertFalse(self.calls)

    def test_direct_commit_never_skips(self):
        self.write('deploy/ai-integration/a.py','x');self.git('add','.');self.git('commit','-qm','direct')
        self.sha=self.git('rev-parse','HEAD').strip()
        payload={'before':self.parent,'after':self.sha,'ref':'refs/heads/main','forced':False,'deleted':False,
                 'repository':{'full_name':C.REPOSITORY,'id':C.REPOSITORY_ID}}
        self.assertTrue(C.classify(self.repo,self.sha,'push',payload,self.api)['backend_required'])

    def test_context_tampering_fails_closed(self):
        self.merge(['deploy/ai-integration/a.py'])
        for key,value in [('after','a'*40),('ref','refs/heads/develop'),('forced',True),('deleted',True)]:
            with self.subTest(key=key),self.assertRaises(C.ScopeError):
                C.classify(self.repo,self.sha,'push',{**self.payload,key:value},self.api)

    def test_missing_pending_failed_or_foreign_checks_rejected(self):
        self.merge(['deploy/ai-integration/matching/a.py'])
        original=copy.deepcopy(self.checks)
        for key,value in [('head_sha','a'*40),('conclusion','failure'),('status','in_progress'),
                          ('app',{'slug':'foreign'}),('details_url','https://evil.test/token')]:
            self.checks=copy.deepcopy(original);self.checks[0][key]=value
            with self.subTest(key=key),self.assertRaises(C.ScopeError):self.result()
        self.checks=original[1:]
        with self.assertRaises(C.ScopeError):self.result()

    def test_fork_unmerged_or_wrong_parent_pr_rejected(self):
        self.merge(['deploy/ai-integration/a.py'])
        original=copy.deepcopy(self.pr)
        for mutate in (lambda p:p.update(merged_at=None),lambda p:p['head'].update(sha='a'*40),
                       lambda p:p['head']['repo'].update(id=999),lambda p:p['base'].update(ref='develop')):
            self.pr=copy.deepcopy(original);mutate(self.pr)
            with self.assertRaises(C.ScopeError):self.result()

    def test_wrong_workflow_event_repository_or_suite_rejected(self):
        self.merge(['deploy/ai-integration/a.py'])
        run_id=min(self.runs);original=copy.deepcopy(self.runs)
        for key,value in [('path','.github/workflows/other.yml'),('event','push'),('head_sha','a'*40),
                          ('check_suite_id',1),('head_repository',{'id':2})]:
            self.runs=copy.deepcopy(original);self.runs[run_id][key]=value
            with self.subTest(key=key),self.assertRaises(C.ScopeError):self.result()

    def add_develop_push(self,check):
        # Docker and Flyway share one run, but have separate jobs in each event.
        source=int(check['details_url'].split('/')[-3])
        run_id=source+500
        job=check['id']+500
        self.runs[run_id]=dict(self.runs[source],id=run_id,check_suite_id=run_id+1000,
                               event='push',head_branch='develop',display_title=self.head)
        self.checks.append(dict(check,id=job,check_suite={'id':run_id+1000},
            details_url=f'https://github.com/{C.REPOSITORY}/actions/runs/{run_id}/job/{job}'))
        return self.runs[run_id]

    def test_510_develop_push_and_main_pr_in_either_order(self):
        self.merge(['deploy/ai-release/releases/coach.json'])
        self.pr['head']['ref']='develop'
        for check in list(self.checks):
            if check['name'] in C.CORE_CHECKS:self.add_develop_push(check)
        for reverse in (False,True):
            with self.subTest(reverse=reverse):
                if reverse:self.checks.reverse()
                self.calls.clear()
                result=self.result()
                self.assertFalse(result['backend_required'])
                self.assertEqual(result['verifiedChecks'],4)
                calls=[p for p in self.calls if p.startswith('actions/runs/')]
                self.assertCountEqual(calls,[f'actions/runs/{i}' for i in self.runs])

    def test_push_cannot_supply_a_missing_failed_or_pending_pr_check(self):
        self.merge(['deploy/ai-release/releases/coach.json'])
        pr=self.checks[0]
        self.add_develop_push(pr)
        for status,conclusion in [('in_progress',None),('completed','failure'),('completed','skipped')]:
            pr.update(status=status,conclusion=conclusion)
            with self.subTest(status=status,conclusion=conclusion),self.assertRaises(C.ScopeError):
                self.result()
        pr.update(status='completed',conclusion='success')
        self.runs[100]['conclusion']='failure'
        with self.assertRaises(C.ScopeError):self.result()
        self.checks.remove(pr)
        with self.assertRaisesRegex(C.ScopeError,'CI_MISSING_OR_AMBIGUOUS'):self.result()

    def test_only_a_verified_develop_push_can_accompany_a_required_pr(self):
        self.merge(['deploy/ai-release/releases/coach.json'])
        push=self.add_develop_push(self.checks[0])
        original=push.copy()
        for fields in [dict(event='pull_request',display_title='PR 443 into main'),
                       dict(event='workflow_dispatch'),dict(head_branch='main'),dict(display_title='other'),
                       dict(path='other.yml'),dict(check_suite_id=1),dict(head_repository={'id':2}),
                       dict(head_sha='f'*40),dict(id=999)]:
            push.update(original)
            push.update(fields)
            with self.subTest(fields=fields),self.assertRaises(C.ScopeError):self.result()
        push.update(original)
        self.checks[-1]['details_url']+='1'
        with self.assertRaisesRegex(C.ScopeError,'CI_RUN_URL_INVALID'):self.result()

    def test_pr_only_workflows_reject_a_same_name_push(self):
        self.merge(['deploy/ai-release/releases/coach.json'])
        self.add_develop_push(next(c for c in self.checks if c['name']==C.RELEASE_CHECK))
        with self.assertRaises(C.ScopeError):self.result()

    def test_incomplete_overlapping_or_unbounded_pages_rejected(self):
        with self.assertRaises(C.ScopeError):C.pages(lambda p:{'check_runs':[{'id':1}],'total_count':2},'checks',key='check_runs')
        full=[{'id':n} for n in range(1,101)]
        with self.assertRaises(C.ScopeError):C.pages(lambda p:full,'prs')

    def test_contract_paths_and_release_gates(self):
        workflows=ROOT/'.github/workflows'
        integration=(workflows/'ai-integration-validation.yml').read_text(encoding='utf8')
        for path in ['deploy/ai-release/runner.py','deploy/ai-release/contracts.py',
                     '.github/workflows/item-matching-validation.yml']:
            self.assertIn(C.ITEM_CHECK,C.required_checks([{'path':path}]))
            self.assertIn('      - '+path,integration)
        release=(workflows/'ecr-push.yml').read_text(encoding='utf8')
        self.assertIn('steps.scope.outputs.backend_required',release)
        self.assertEqual(release.count("if: ${{ needs.guard.outputs.backend_required == 'true'"),2)
        self.assertIn('needs: [guard, validate]',release)

    def test_wrong_pr_or_target_and_missing_matching_check(self):
        self.merge(['deploy/ai-integration/test_matching_source.py'])
        run=self.runs[min(self.runs)]
        for title in ['PR 443 into develop','PR 442 into main',None]:
            run['display_title']=title
            with self.assertRaises(C.ScopeError):self.result()
        run['display_title']='PR 443 into main'
        self.checks=[c for c in self.checks if c['name']!='matching']
        with self.assertRaises(C.ScopeError):self.result()

    def test_complete_second_page(self):
        data=[{'id':n} for n in range(1,102)]
        def api(path):
            return {'total_count':101,'check_runs':data[:100] if path.endswith('page=1') else data[100:]}
        self.assertEqual(C.pages(api,'checks',key='check_runs'),data)

    def test_no_output_is_written_on_read_error(self):
        output=self.repo/'github-output';event=self.repo/'event.json';event.write_text('{}')
        env={'GITHUB_REPOSITORY':C.REPOSITORY,'GITHUB_REPOSITORY_ID':str(C.REPOSITORY_ID),
             'GITHUB_REF':'refs/heads/main','GITHUB_EVENT_NAME':'push','GITHUB_SHA':'a'*40,
             'GITHUB_EVENT_PATH':str(event),'GITHUB_OUTPUT':str(output)}
        with patch.object(C.os,'environ',{**os.environ,**env}),patch.object(C,'github_api',side_effect=OSError),patch('sys.argv',['scope']):
            self.assertEqual(C.main(),1)
        self.assertFalse(output.exists())


if __name__=='__main__':unittest.main()
