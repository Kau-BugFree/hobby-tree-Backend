import json,os,subprocess,hashlib,shutil,tempfile,time,sqlite3
from pathlib import Path
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
from contracts import compose_contract,runtime_contract,approved_images,validate_manifest,fingerprint
from verify_compose import verify
from check_ecr_scan import validate
from runner import exclusive,DockerHost
from data_contract import candidate_policy_transition,verify_policy,review,verify_observation
from check_data_contract import observe
from install_safety import AttemptEvidence
from cutover_contracts import candidate_collection,candidate_worker_runtime
from package import verify_package

ROOT=Path(__file__).resolve().parent
PLAN=json.loads((ROOT/'install-scope.json').read_text())
WORK=Path(PLAN['work'])
EVIDENCE=AttemptEvidence(WORK)
OLD=PLAN['previousImage']; NEW=PLAN['candidateImage']; POLICY=Path(PLAN['policy'])
PACKAGE_VERIFIED=False
def require(ok,reason):
 if not ok: raise ValueError(reason)
def run(args,timeout=120,data=None,env=None):
 r=subprocess.run(args,input=data,capture_output=True,timeout=timeout,env=env)
 require(r.returncode==0,'COMMAND_FAILED_'+Path(args[0]).name.upper())
 return r.stdout
def dump(path,obj):
 path.write_text(json.dumps(obj,sort_keys=True),encoding='utf8');path.chmod(0o600)
def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def window():
 now=datetime.now(ZoneInfo('Asia/Seoul'))
 require(not (2<=now.hour<5),'COLLECTION_OR_APPROACHING_WINDOW')
def inspect(role):
 return json.loads(run(['docker','inspect','hobbytree-items-'+role+'-1']))[0]
def base(p):
 t=p['services']['item-api']
 return ['docker','compose','--env-file',t['envFile'],'-p',t['project'],'-f',t['compose'],'--profile','collection','--profile','sync']
def render(p):return json.loads(run(base(p)+['config','--format','json']))
def scan():
 report=json.loads(run(['aws','ecr','describe-image-scan-findings','--region','ap-northeast-2','--repository-name','hobbytree/ai-items','--image-id','imageDigest='+NEW.split('@')[1],'--output','json']))
 counts=validate(report,json.loads((ROOT/'ecr-security-review.json').read_text()),registry='494915081306',repository='hobbytree/ai-items',digest=NEW.split('@')[1],role='api')
 dump(WORK/'scan.json',report)
 return counts
def main():
 global PACKAGE_VERIFIED
 os.umask(0o077);verify_package(ROOT);PACKAGE_VERIFIED=True;window()
 require(os.geteuid()==0,'ROOT_REQUIRED')
 require(sqlite3.sqlite_version_info >= (3,37,0),'SQLITE_TABLE_METADATA_REQUIRED')
 require(digest(POLICY)==PLAN['policySha256'],'POLICY_DRIFT')
 require(digest(PLAN['compose'])==PLAN['composeSha256'],'COMPOSE_DRIFT')
 original_policy=json.loads(POLICY.read_bytes())
 artifact=json.loads((ROOT/'compatibility.json').read_bytes())
 p=candidate_policy_transition(original_policy,artifact);verify_policy(p,artifact)
 t=p['services']['item-api']
 with exclusive(WORK.parent):
  EVIDENCE.create()
  records=[]
  for f in WORK.parent.glob('*/journal.json'):
   r=json.loads(f.read_bytes());records.append(r)
   require(r['stage'] in ('completed','rolled_back','rejected') or (f.parent/'recovered').is_file(),'PREVIOUS_ATTEMPT_UNRESOLVED')
  require(approved_images(p,records)['item-api']==OLD,'IMAGE_LEDGER_DRIFT')
  cfg=render(p);state=cfg['services']['item-worker']['volumes'][0]['source']
  candidate=candidate_collection(cfg,OLD,NEW,state)
  require(compose_contract(cfg,'item-api')==t['composeContract']==PLAN['composeContractBefore'],'COMPOSE_CONTRACT_DRIFT')
  current={r:inspect(r) for r in ('item-api','item-worker','catalog-db','item-sync')}
  for r in ('item-api','item-worker'):
   require(current[r]['Config']['Image']==OLD and current[r]['State']['Running'],'OLD_SERVICE_CHANGED')
  require(current['item-api']['State']['Health']['Status']=='healthy' and current['catalog-db']['State']['Health']['Status']=='healthy','UNHEALTHY_CURRENT')
  require(runtime_contract(current['item-api'])==t['runtimeContract'],'API_RUNTIME_DRIFT')
  m={'version':1,'id':WORK.name,'service':'item-api','image':NEW,'previousImage':OLD,'sourceSha':PLAN['candidateSource'],
     'dataContract':t['dataContract'],'reviewedFindings':json.loads((ROOT/'ecr-security-review.json').read_text())['images']['api'],
     'reviewExpiresAt':PLAN['reviewExpiresExclusive']}
  validate_manifest(m)
  DockerHost(p,m,WORK).protected()
  (WORK/'original-compose').write_bytes(Path(t['compose']).read_bytes())
  (WORK/'original-policy').write_bytes(POLICY.read_bytes())
  require(current['catalog-db']['Config']['Image']==artifact['contract']['databaseImage'],'DB_IMAGE_DRIFT')
  require(runtime_contract(current['item-worker'])==PLAN['workerRuntimeBefore'],'WORKER_RUNTIME_DRIFT')
  require(candidate_worker_runtime(current['item-worker'])==PLAN['workerRuntimeCandidate'],'WORKER_CANDIDATE_RUNTIME_DRIFT')
  dump(WORK/'candidate-policy.json',p)
  dump(WORK/'before-inspect.json',current);dump(WORK/'manifest.json',m);dump(WORK/'resolved-before.json',cfg)
  peers={}
  for cid in run(['docker','ps','-aq']).decode().split():
   c=json.loads(run(['docker','inspect',cid]))[0]
   if c['Id'] not in (current['item-api']['Id'],current['item-worker']['Id']):peers[c['Id']]={'state':c['State']['Status'],'image':c['Image'],'started':c['State']['StartedAt']}
  dump(WORK/'peers.json',peers)
  counts=scan();require(shutil.disk_usage(WORK).free>=4*1024**3,'DISK_HEADROOM')
  with tempfile.TemporaryDirectory(prefix='item421-ecr-') as tmp:
   env=dict(os.environ,DOCKER_CONFIG=tmp)
   token=run(['aws','ecr','get-login-password','--region','ap-northeast-2'])
   run(['docker','login','--username','AWS','--password-stdin','494915081306.dkr.ecr.ap-northeast-2.amazonaws.com'],data=token,env=env)
   run(['docker','pull',NEW],timeout=600,env=env)
  old=json.loads(run(['docker','image','inspect',OLD]))[0]
  new=json.loads(run(['docker','image','inspect',NEW]))[0]
  require(new['Architecture']=='amd64' and new['Os']=='linux','PLATFORM_CHANGED')
  # Docker classic/containerd stores expose different Id kinds; bind the pulled RepoDigest.
  require(NEW in new.get('RepoDigests',[]),'CANDIDATE_REPODIGEST_MISMATCH')
  require(new['Config']['Labels']['org.opencontainers.image.revision']==PLAN['candidateSource'],'SOURCE_MISMATCH')
  changed=[k for k in ('User','Env','Entrypoint','Cmd','WorkingDir','Healthcheck') if old['Config'].get(k)!=new['Config'].get(k)]
  dump(WORK/'image-default-comparison.json',{'changedKeys':changed,'oldId':old['Id'],'newId':new['Id']})
  require(not changed,'IMAGE_DEFAULTS_REQUIRE_REVIEW')
  spec=review()
  actual={role:observe(image,spec[role]) for role,image in (('previous',OLD),('candidate',NEW))}
  for role in actual:verify_observation(actual[role],spec[role])
  dump(WORK/'actual-image-observations.json',actual)
  require(compose_contract(candidate,'item-api')==PLAN['composeContractCandidate'],'CANDIDATE_CONTRACT_MISMATCH')
  dump(WORK/'candidate-compose',candidate)
  require(shutil.disk_usage(WORK).free>=4*1024**3,'POST_PULL_DISK_HEADROOM')
  dump(WORK/'preflight.json',{'status':'PREFLIGHT_PASSED','counts':counts,'serviceChanges':False,'freeMiB':shutil.disk_usage(WORK).free//1048576})
  print((WORK/'preflight.json').read_text())
if __name__=='__main__':
 try:main()
 except Exception as e:
  reason=str(e) if isinstance(e,ValueError) else type(e).__name__
  if PACKAGE_VERIFIED:EVIDENCE.failure(reason)
  print(json.dumps({'status':'PREFLIGHT_FAILED_NO_SERVICE_CHANGE','reason':reason}));raise SystemExit(1)
