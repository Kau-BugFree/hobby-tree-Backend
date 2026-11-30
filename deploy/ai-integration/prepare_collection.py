"""Stage a reviewed collection candidate locally. No install, start, reload, API or AWS calls."""
import argparse
import hashlib
import importlib.util
import ipaddress
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys

from verify_compose import verify

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('collection_release_contracts',ROOT/'deploy/ai-release/contracts.py')
contracts=importlib.util.module_from_spec(spec)
spec.loader.exec_module(contracts)
PATH_KEYS={'ITEM_DB_DIR','ITEM_SECRET_DIR','ITEM_EXPORT_DIR','ITEM_PROVIDER_STATE_DIR'}
ENV_KEYS=PATH_KEYS|{'ITEM_API_IMAGE','ITEM_DB_IMAGE','AI_PRIVATE_IP'}


def safe_path(value):
    path=PurePosixPath(value)
    if (not path.is_absolute() or '..' in path.parts or str(path)!=value
            or not re.fullmatch(r'/[A-Za-z0-9_./-]+',value) or value=='/'):
        raise ValueError('ABSOLUTE_LITERAL_PATH_REQUIRED')
    return value


def settings(contents, provider_state):
    values={}
    for line in contents.splitlines():
        if not line or line.startswith('#'):continue
        key,sep,value=line.partition('=')
        if not sep or key not in ENV_KEYS or key in values or not value or value.strip()!=value:
            raise ValueError('INVALID_ENV')
        values[key]=value
    if set(values)-{'ITEM_PROVIDER_STATE_DIR'} != ENV_KEYS-{'ITEM_PROVIDER_STATE_DIR'}:
        raise ValueError('ENV_FIELDS')
    safe_path(provider_state)
    if values.get('ITEM_PROVIDER_STATE_DIR',provider_state)!=provider_state:
        raise ValueError('PROVIDER_STATE_CHANGED')
    values['ITEM_PROVIDER_STATE_DIR']=provider_state
    for key in PATH_KEYS:
        safe_path(values[key])
        p=Path(values[key])
        if p.resolve()!=p.absolute():raise ValueError('SYMLINK_DATA_OR_SECRET_PATH')
    return values


def unit(target):
    safe_path(target)
    base='/usr/bin/docker compose --env-file '+target+'/runtime.env -p hobbytree-items --profile collection -f '+target+'/compose.json'
    return ('[Unit]\nDescription=HobbyTree reviewed item collection\nRequires=docker.service\n'
            'After=docker.service network-online.target\nWants=network-online.target\n\n'
            '[Service]\nType=oneshot\nRemainAfterExit=yes\nTimeoutStartSec=900\nTimeoutStopSec=180\n'
            'ExecStart='+base+' up -d --no-build --pull never --wait --wait-timeout 600 catalog-db item-api item-worker\n'
            'ExecStop='+base+' stop -t 40 item-worker item-api catalog-db\n\n[Install]\nWantedBy=multi-user.target\n')


def stage(config, env_contents, provider_state, target, output):
    safe_path(target)
    if Path(target).resolve()!=Path(target).absolute():raise ValueError('TARGET_SYMLINK')
    values=settings(env_contents,provider_state)
    state=Path(provider_state)
    if state.resolve()!=state.absolute() or not state.is_dir():
        raise ValueError('EXISTING_PROVIDER_STATE_REQUIRED')
    secret_dir=Path(values['ITEM_SECRET_DIR'])
    if state==secret_dir or state in secret_dir.parents or secret_dir in state.parents:
        raise ValueError('STATE_SECRET_DIR_OVERLAP')
    verify(config,collection=True,provider_state_dir=provider_state)
    if str(ipaddress.IPv4Address(values['AI_PRIVATE_IP'])) != config['services']['item-api']['ports'][0]['host_ip']:
        raise ValueError('INGRESS_IP_DRIFT')
    for name,service in config['services'].items():
        expected=values['ITEM_DB_IMAGE' if name=='catalog-db' else 'ITEM_API_IMAGE']
        if service['image']!=expected:raise ValueError('IMAGE_ENV_DRIFT')
    if config.get('name')!='hobbytree-items':raise ValueError('PROJECT_DRIFT')
    # Bind sources are literal absolute paths, never relative to the staging output.
    for service in config['services'].values():
        for volume in service.get('volumes',[]):safe_path(volume['source'])
    if config['services']['catalog-db']['volumes'][0]['source']!=values['ITEM_DB_DIR']:
        raise ValueError('DB_PATH_DRIFT')
    if config['services']['catalog-db']['volumes'][0]['target']!='/var/lib/postgresql/data':
        raise ValueError('DB_TARGET_DRIFT')
    if config['services']['item-sync']['volumes'][0]['source']!=values['ITEM_EXPORT_DIR']:
        raise ValueError('EXPORT_PATH_DRIFT')
    for name,secret in config['secrets'].items():
        if secret['file']!=values['ITEM_SECRET_DIR']+'/'+name:raise ValueError('SECRET_PATH_DRIFT')
    output=Path(output)
    if output.resolve()!=output.absolute():raise ValueError('OUTPUT_SYMLINK')
    for value in PATH_KEYS:
        data=Path(values[value])
        for candidate in (output.absolute(),Path(target)):
            if candidate==data or candidate in data.parents or data in candidate.parents:
                raise ValueError('STAGING_OR_CONFIG_OVERLAPS_DATA')
    output.mkdir(mode=0o700)  # Exclusive: preserve partial and prior evidence on failure.
    def write(name,raw):
        path=output/name
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb') as stream:
            stream.write(raw);stream.flush();os.fsync(stream.fileno())
        return hashlib.sha256(raw).hexdigest()
    env=''.join(k+'='+values[k]+'\n' for k in sorted(values))
    write('runtime.env',env.encode())
    write('compose.json',(json.dumps(config,sort_keys=True,indent=2)+'\n').encode())
    unit_raw=unit(target).encode();write('hobbytree-items.service',unit_raw)
    sources={}
    for name in ('compose.items.yml','compose.items.collection.yml'):
        raw=(Path(__file__).parent/name).read_bytes()
        sources[name]=write(name,raw)
    # The managed Compose is intentionally mutable by the runner. Protect its contract,
    # not its original bytes: pinning that file hash would reject every image replacement.
    protected={target+'/runtime.env':hashlib.sha256(env.encode()).hexdigest(),
               '/etc/systemd/system/hobbytree-items.service':hashlib.sha256(unit_raw).hexdigest()}
    protected.update({target+'/'+n:h for n,h in sources.items()})
    candidate=dict(enabled=False,installationApproved=False,providerPermissionVerified=False,
        scope='ITEM_API_POLICY_INPUTS_ONLY_NOT_A_DROP_IN_POLICY',
        service=dict(compose=target+'/compose.json',envFile=target+'/runtime.env',project='hobbytree-items',
            configProfiles=['*'],
            port=8001,initialImage=values['ITEM_API_IMAGE'],composeContract=contracts.compose_contract(config,'item-api'),
            runtimeContract=None,dataContract=None),protectedFiles=protected,
        mutableDataPaths=[values['ITEM_DB_DIR'],provider_state],
        workerImageManagedByApiRelease=False,originalSourceSha256=sources)
    write('policy-inputs.json',(json.dumps(candidate,indent=2)+'\n').encode())
    write('receipt.json',(json.dumps(dict(stagedOnly=True,target=target,providerStateCreated=False,
        serviceStarted=False,providerCalls=0),indent=2)+'\n').encode())
    return candidate


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('compose','env-file','provider-state-dir','target-dir','output'):
        parser.add_argument('--'+name,required=True)
    parser.add_argument('--reviewed-collection-config',action='store_true')
    args=parser.parse_args()
    try:
        if not args.reviewed_collection_config:raise ValueError('EXPLICIT_COLLECTION_REVIEW_REQUIRED')
        stage(json.loads(Path(args.compose).read_text()),Path(args.env_file).read_text('ascii'),
              args.provider_state_dir,args.target_dir,args.output)
        print('COLLECTION_STAGED_ONLY_NOT_INSTALLED_OR_APPROVED')
        return 0
    except Exception:
        print('COLLECTION_STAGING_FAILED_KEEP_EXISTING_FILES',file=sys.stderr)
        return 1


if __name__=='__main__':raise SystemExit(main())
