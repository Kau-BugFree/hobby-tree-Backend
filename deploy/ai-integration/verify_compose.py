"""Validate the rendered, non-secret production candidate before use."""
import ipaddress
import json
import re
import sys
import traceback
from pathlib import PurePosixPath


def no_host_path_creation(volume):
    # compose-go v2 omits false booleans from JSON; newer Compose retains them.
    # Only normalized long bind syntax is accepted; short syntax renders true.
    if volume.get('type') != 'bind' or volume.get('bind', {}).get('create_host_path', False) is not False:
        raise ValueError('HOST_PATH_CREATION_FORBIDDEN')


def verify(config, *, collection=False, provider_state_dir=None):
    if not __debug__:
        raise ValueError('OPTIMIZED_VALIDATION_FORBIDDEN')
    services = config['services']
    assert set(services) == {'catalog-db', 'item-api', 'item-worker', 'item-sync'}
    assert set(config['networks']) == ({'catalog','ingress','provider-egress'} if collection else {'catalog','ingress'})
    for name,network in config['networks'].items():
        expected_name=config.get('name','hobbytree-items')+'_'+name
        assert network.get('name',expected_name)==expected_name
        assert network.get('driver','bridge')=='bridge' and not network.get('external',False)
    assert config['networks']['catalog']['internal'] is True
    assert not config['networks']['ingress'].get('internal', False)
    if collection:
        egress=config['networks']['provider-egress']
        assert set(egress) <= {'name','driver','internal','external','ipam'}
        assert egress.get('ipam',{}) == {}
        # Existing Compose sources may omit the default bridge driver entirely.
        assert egress.get('driver','bridge')=='bridge'
        assert not egress.get('internal',False) and not egress.get('external',False)
    for name, service in services.items():
        # Namespace sharing invalidates the util-linux local-privilege review.
        assert not any(service.get(key) for key in ('pid', 'ipc', 'userns_mode', 'cgroup', 'uts'))
        assert re.fullmatch(r'[a-z0-9./_-]+@sha256:[0-9a-f]{64}', service['image'])
        assert service['pull_policy'] == 'never'
        assert int(service['mem_limit']) == int(service['memswap_limit'])
        assert 0 < int(service['mem_limit']) <= 512 * 1024**2
        expected_networks={'catalog','ingress'} if name=='item-api' else {'catalog'}
        if collection and name=='item-worker':expected_networks={'catalog','provider-egress'}
        assert set(service['networks']) == expected_networks
        env = service.get('environment', {})
        assert not set(env) & {'SERVICE_TOKEN', 'PGPASSWORD', 'POSTGRES_PASSWORD', 'ADPICK_API_KEY'}
        if name != 'catalog-db':
            assert service['read_only'] and service['user'] == '10001:10001'
            assert 'ALL' in service['cap_drop']
            assert 'no-new-privileges:true' in service['security_opt']
            expected = {'item-api': ('true', 'false'), 'item-worker': ('true', 'true'),
                        'item-sync': ('false', 'false')} if collection else {}
            assert (env['ADPICK_STORAGE_APPROVED'], env['ADPICK_FILTERING_APPROVED']) == expected.get(name, ('false', 'false'))
        if name != 'item-api':
            assert not service.get('ports')
    port, = services['item-api']['ports']
    ip = ipaddress.IPv4Address(port['host_ip'])
    assert any(ip in ipaddress.ip_network(n) for n in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
    assert port['target'] == 8001 and str(port['published']) == '8001'
    assert services['item-worker']['profiles'] == ['collection']
    assert services['item-sync']['profiles'] == ['sync']
    assert services['item-worker']['restart'] == ('unless-stopped' if collection else 'no')
    assert services['item-sync']['restart'] == 'no'
    worker = services['item-worker']
    if collection:
        assert services['item-api']['restart'] == 'unless-stopped'
        assert worker['environment']['ADPICK_RATE_LIMIT_PER_MINUTE']=='10'
        assert worker['networks']['provider-egress'] in (None,{})
        assert isinstance(provider_state_dir, str)
        path = PurePosixPath(provider_state_dir)
        assert path.is_absolute() and '..' not in path.parts and str(path) == provider_state_dir
        assert re.fullmatch(r'/[A-Za-z0-9_./-]+', provider_state_dir)
        assert worker['environment']['STATE_DB_PATH'] == '/var/lib/item-provider-state/provider-state.sqlite3'
        volume, = worker['volumes']
        assert volume['source'] == provider_state_dir and volume['target'] == '/var/lib/item-provider-state'
        assert not volume.get('read_only', False)
        no_host_path_creation(volume)
        # State must not alias or enclose DB, export or Secret files/trees.
        other = [services['catalog-db']['volumes'][0]['source'], services['item-sync']['volumes'][0]['source']]
        other += [v['file'] for v in config['secrets'].values()]
        for value in other:
            p = PurePosixPath(value)
            assert path != p and path not in p.parents and p not in path.parents
        assert {s if isinstance(s,str) else s['source'] for s in worker['secrets']} == {'item_service_token','item_db_password','adpick_api_key'}
        for name in ('item-api','item-worker','item-sync'):
            service = services[name]
            assert not service.get('entrypoint') and not service.get('privileged', False)
            assert not service.get('cap_add') and not service.get('network_mode')
            assert not service.get('build') and not service.get('devices')
            assert not service.get('volumes_from')
            allowed = {'ADPICK_STORAGE_APPROVED','ADPICK_FILTERING_APPROVED',
                       'CATALOG_RETENTION_SECONDS','ADPICK_ALLOWED_PURCHASE_HOSTS'}
            if name == 'item-worker': allowed.update({'STATE_DB_PATH','ADPICK_RATE_LIMIT_PER_MINUTE'})
            assert set(service.get('environment',{})) <= allowed
            assert service['command'] == {'item-api':['api'], 'item-worker':['worker'],
                                          'item-sync':['sync','--help']}[name]
            assert 60 <= int(service['environment']['CATALOG_RETENTION_SECONDS']) <= 604800
        assert not services['item-api'].get('volumes')
        for name in ('item-api','item-sync'):
            assert {s if isinstance(s,str) else s['source'] for s in services[name]['secrets']} == {'item_service_token','item_db_password'}
        db=services['catalog-db']
        assert not db.get('entrypoint') and not db.get('privileged',False) and not db.get('build')
        assert set(db['environment']) == {'POSTGRES_PASSWORD_FILE','POSTGRES_INITDB_ARGS'}
        assert db['environment']['POSTGRES_PASSWORD_FILE'] == '/run/secrets/catalog_admin_password'
        assert db['environment']['POSTGRES_INITDB_ARGS'] == '--auth-host=scram-sha-256'
        assert db['command'] == ['postgres','-c','shared_preload_libraries=pg_cron','-c',
                                 'cron.database_name=hobbytree_items','-c','cron.use_background_workers=on',
                                 '-c','max_connections=30','-c','shared_buffers=64MB']
    else:
        assert not worker.get('volumes') and 'STATE_DB_PATH' not in worker['environment']
        assert all('ADPICK_RATE_LIMIT_PER_MINUTE' not in service.get('environment',{}) for service in services.values())
    no_host_path_creation(services['catalog-db']['volumes'][0])
    no_host_path_creation(services['item-sync']['volumes'][0])
    assert services['catalog-db']['healthcheck']['test'] == [
        'CMD', 'pg_isready', '-h', '127.0.0.1', '-U', 'postgres', '-d', 'hobbytree_items']
    for value in config['secrets'].values():
        assert set(value) <= {'file', 'name'} and value.get('file', '').startswith('/')


if __name__ == '__main__':
    try:
        verify(json.load(sys.stdin))
        print('CANDIDATE_VALID_NOT_APPROVED_FOR_INSTALL')
    except Exception as error:
        # Report only the failed rule line, never configuration or exception values.
        frames = traceback.extract_tb(error.__traceback__)
        line = next((f.lineno for f in reversed(frames) if f.name == 'verify'), 0)
        raise SystemExit(f'CANDIDATE_INVALID_RULE_L{line}') from None
