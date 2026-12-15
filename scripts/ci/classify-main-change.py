"""Read-only main-push classification; AI-only never publishes or deploys backend."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.error import HTTPError

REPOSITORY='Kau-BugFree/hobby-tree-Backend'
REPOSITORY_ID=1405678704
SHA=re.compile(r'[0-9a-f]{40}\Z')
AI_PREFIXES=('deploy/ai-integration/','deploy/ai-release/')
AI_WORKFLOWS={'.github/workflows/ai-integration-validation.yml',
              '.github/workflows/item-matching-validation.yml',
              '.github/workflows/ai-release-validation.yml',
              '.github/workflows/ai-image-release.yml'}
CORE_CHECKS={'Spotless Check':'.github/workflows/spotless.yml',
             'Docker amd64 and PostgreSQL 17':'.github/workflows/docker-validation.yml',
             'Flyway PostgreSQL 17 migrations':'.github/workflows/docker-validation.yml'}
ITEM_CHECK='Item deployment and sync contracts (no AWS or providers)'
RELEASE_CHECK='Image-only release and rollback (no AWS or providers)'
MATCHING_PATHS={'deploy/ai-integration/check_scan_freshness.py',
                'deploy/ai-integration/check_security_surface.py',
                'deploy/ai-integration/check_vulnerabilities.py',
                'deploy/ai-integration/scan_item_security.py',
                'deploy/ai-integration/test_matching_source.py',
                'deploy/ai-integration/security-review.json',
                '.github/workflows/item-matching-validation.yml'}


class ScopeError(ValueError):
    pass


def require(ok,code):
    if not ok:
        raise ScopeError(code)


def canonical(path):
    return (bool(path) and not path.startswith('/') and '\\' not in path
            and all(part not in ('','.','..') for part in path.split('/'))
            and not any(ord(c)<32 or ord(c)==127 for c in path))


def git(repo,*args):
    return subprocess.check_output(['git','-C',str(repo),*args],stderr=subprocess.DEVNULL,timeout=30)


def changes(repo,parent,sha):
    raw=git(repo,'diff-tree','--no-commit-id','--raw','-r','-z','--no-renames',parent,sha)
    if not raw:
        return []
    fields=raw.split(b'\0')
    require(fields[-1]==b'' and len(fields)%2==1,'DIFF_FORMAT_INVALID')
    result=[]
    for index in range(0,len(fields)-1,2):
        header=fields[index].decode('ascii').split()
        require(len(header)==5 and header[0].startswith(':'),'DIFF_HEADER_INVALID')
        path=fields[index+1].decode('utf8')
        require(canonical(path),'NONCANONICAL_PATH')
        result.append({'path':path,'oldMode':header[0][1:],'newMode':header[1],
                       'status':header[4]})
    return result


def allowed(row):
    return (row['status'] in ('A','M','D')
            and row['oldMode'] in ('000000','100644','100755')
            and row['newMode'] in ('000000','100644','100755')
            and (row['path'].startswith(AI_PREFIXES) or row['path'] in AI_WORKFLOWS))


def required_checks(rows):
    required=dict(CORE_CHECKS)
    paths=[row['path'] for row in rows]
    if any(p.startswith('deploy/ai-integration/') or p in (
           'deploy/ai-release/contracts.py','deploy/ai-release/runner.py',
           '.github/workflows/ai-integration-validation.yml','.github/workflows/item-matching-validation.yml') for p in paths):
        required[ITEM_CHECK]='.github/workflows/ai-integration-validation.yml'
    if any(p.startswith('deploy/ai-integration/matching/') or p.startswith('deploy/ai-integration/item-matching.Dockerfile')
           or p in MATCHING_PATHS for p in paths):
        required['matching']='.github/workflows/item-matching-validation.yml'
    if any(p.startswith('deploy/ai-release/') or p in (
           '.github/workflows/ai-release-validation.yml','.github/workflows/ai-image-release.yml') for p in paths):
        required[RELEASE_CHECK]='.github/workflows/ai-release-validation.yml'
    return required


def pages(api,path,key=None):
    records=[]
    ids=set()
    total=None
    for page in range(1,11):
        response=api(path+('&' if '?' in path else '?')+f'per_page=100&page={page}')
        values=response[key] if key else response
        if key:
            count=response.get('total_count')
            require(type(count) is int and count>=0 and (total is None or total==count),'API_TOTAL_INVALID_OR_CHANGED')
            total=count
        require(isinstance(values,list) and len(values)<=100,'API_PAGE_INVALID')
        for item in values:
            identity=item.get('id')
            require(type(identity) is int and identity>0 and identity not in ids,'API_PAGE_OVERLAP')
            ids.add(identity)
            records.append(item)
        if len(values)<100:
            require(total is None or len(records)==total,'API_PAGE_INCOMPLETE')
            return records
    raise ScopeError('API_PAGINATION_BOUND')


def check_run(api,check,head,workflow,runs):
    match=re.fullmatch(r'https://github\.com/'+re.escape(REPOSITORY)+r'/actions/runs/([1-9][0-9]*)/job/([1-9][0-9]*)',
                       check.get('details_url',''))
    require(match is not None and int(match[2])==check.get('id'),'CI_RUN_URL_INVALID')
    run_id=int(match[1])
    if run_id not in runs:
        runs[run_id]=api(f'actions/runs/{run_id}')
    run=runs[run_id]
    suite=check.get('check_suite',{}).get('id')
    require(run.get('id')==run_id and run.get('head_sha')==head and run.get('path')==workflow
            and all(run.get(key,{}).get('id')==REPOSITORY_ID for key in ('repository','head_repository'))
            and type(suite) is int and suite>0 and suite==run.get('check_suite_id'),'CI_RUN_PROVENANCE_INVALID')
    return run


def verify_pr_check(api,checks,head,number,name,workflow,runs):
    candidates=[c for c in checks if c.get('name')==name and c.get('head_sha')==head
                and c.get('app',{}).get('slug')=='github-actions']
    # Only these workflows also run on a develop push. Bound lookups before fetching run metadata.
    require(1<=len(candidates)<=(2 if name in CORE_CHECKS else 1),'CI_MISSING_OR_AMBIGUOUS')
    pr_checks=[]
    for check in candidates:
        run=check_run(api,check,head,workflow,runs)
        if (name in CORE_CHECKS and run.get('event')=='push' and run.get('head_branch')=='develop'
                and run.get('display_title')==head):
            continue
        require(run.get('event')=='pull_request' and run.get('display_title')==f'PR {number} into main',
                'CI_RUN_PROVENANCE_INVALID')
        pr_checks.append((check,run))
    # A successful push must never replace a missing, failing or ambiguous PR check.
    require(len(pr_checks)==1,'CI_MISSING_OR_AMBIGUOUS')
    require(all(row.get('status')=='completed' and row.get('conclusion')=='success'
                for row in pr_checks[0]),'CI_NOT_SUCCESSFUL')


def reviewed_ai_pr(api,sha,head,rows):
    prs=pages(api,f'commits/{sha}/pulls')
    matched=[p for p in prs if type(p.get('number')) is int and p['number']>0
             and p.get('state')=='closed' and p.get('merged_at')
             and p.get('merge_commit_sha')==sha and p.get('draft') is False
             and p.get('base',{}).get('ref')=='main'
             and p.get('head',{}).get('sha')==head
             and all(p.get(side,{}).get('repo',{}).get('full_name')==REPOSITORY
                     and p.get(side,{}).get('repo',{}).get('id')==REPOSITORY_ID for side in ('base','head'))]
    require(len(matched)==1,'ONE_MERGED_MAIN_PR_REQUIRED')
    checks=pages(api,f'commits/{head}/check-runs?filter=latest',key='check_runs')
    runs={}
    required=required_checks(rows)
    for name,workflow in required.items():
        verify_pr_check(api,checks,head,matched[0]['number'],name,workflow,runs)
    return matched[0]['number'],len(required)


def classify(repo,sha,event,payload,api):
    require(SHA.fullmatch(sha) is not None,'SHA_INVALID')
    require(git(repo,'rev-parse','HEAD').decode().strip()==sha,'CHECKOUT_SHA_MISMATCH')
    if event=='workflow_dispatch':
        return {'backend_required':True,'reason':'MANUAL_BACKEND_RELEASE'}
    require(event=='push','EVENT_INVALID')
    require(payload.get('after')==sha and payload.get('ref')=='refs/heads/main'
            and payload.get('forced') is False and payload.get('deleted') is False
            and payload.get('repository',{}).get('full_name')==REPOSITORY
            and payload.get('repository',{}).get('id')==REPOSITORY_ID,'PUSH_CONTEXT_INVALID')
    parents=git(repo,'rev-list','--parents','-n','1',sha).decode().strip().split()[1:]
    if len(parents)!=2 or payload.get('before')!=parents[0]:
        return {'backend_required':True,'reason':'NONMERGE_OR_BATCH_PUSH'}
    rows=changes(repo,parents[0],sha)
    if not rows or not all(allowed(row) for row in rows):
        return {'backend_required':True,'reason':'BACKEND_OR_UNREVIEWED_SCOPE','changedFiles':len(rows)}
    pr,checks=reviewed_ai_pr(api,sha,parents[1],rows)
    return {'backend_required':False,'reason':'AI_ONLY_NO_BACKEND_PUBLICATION_OR_DEPLOYMENT',
            'pullRequest':pr,'changedFiles':len(rows),'verifiedChecks':checks,
            'diffSha256':hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()}


def github_api():
    spec=importlib.util.spec_from_file_location('scope_github_read',Path(__file__).with_name('v5-artifact.py'))
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return lambda path:module.api_json(path,{'repository':REPOSITORY})


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo',type=Path,default=Path.cwd())
    args=parser.parse_args()
    try:
        require(os.environ.get('GITHUB_REPOSITORY')==REPOSITORY
                and os.environ.get('GITHUB_REPOSITORY_ID')==str(REPOSITORY_ID)
                and os.environ.get('GITHUB_REF')=='refs/heads/main','WORKFLOW_CONTEXT_INVALID')
        event=os.environ['GITHUB_EVENT_NAME']
        payload=json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text()) if event=='push' else {}
        result=classify(args.repo,os.environ['GITHUB_SHA'],event,payload,github_api())
        value='true' if result['backend_required'] else 'false'
        with Path(os.environ['GITHUB_OUTPUT']).open('a',encoding='utf8') as output:
            output.write('backend_required='+value+'\n')
        print(json.dumps(result,sort_keys=True))
        return 0
    except ScopeError as error:
        print('MAIN_SCOPE_GATE_FAILED:'+str(error),file=sys.stderr)
    except HTTPError as error:
        status=error.code
        error.close()
        print('MAIN_SCOPE_GATE_FAILED:GITHUB_HTTP_'+str(status),file=sys.stderr)
    except Exception:
        print('MAIN_SCOPE_GATE_FAILED:READ_OR_FORMAT_ERROR',file=sys.stderr)
    return 1


if __name__=='__main__':
    raise SystemExit(main())
