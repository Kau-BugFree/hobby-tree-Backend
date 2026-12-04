import copy
import json
import os
from pathlib import Path
import tempfile
import unittest

import prepare_collection as c
from verify_compose import verify


def fixture(root):
    env=dict(ITEM_API_IMAGE='example.test/api@sha256:'+'a'*64,ITEM_DB_IMAGE='example.test/db@sha256:'+'b'*64,
             AI_PRIVATE_IP='10.99.1.10',ITEM_DB_DIR=str(root/'catalog'),ITEM_EXPORT_DIR=str(root/'exports'),
             ITEM_SECRET_DIR=str(root/'secrets'))
    state=str(root/'provider')
    Path(state).mkdir()
    common=dict(image=env['ITEM_API_IMAGE'],pull_policy='never',user='10001:10001',read_only=True,
                cap_drop=['ALL'],security_opt=['no-new-privileges:true'],networks={'catalog':None},
                environment=dict(ADPICK_STORAGE_APPROVED='false',ADPICK_FILTERING_APPROVED='false',
                                 CATALOG_RETENTION_SECONDS='86400'),
                secrets=['item_service_token','item_db_password'],mem_limit='268435456',memswap_limit='268435456')
    api=copy.deepcopy(common);api.update(command=['api'],restart='unless-stopped',networks={'catalog':None,'ingress':None},ports=[dict(host_ip=env['AI_PRIVATE_IP'],published='8001',target=8001)])
    api['environment']['ADPICK_STORAGE_APPROVED']='true'
    worker=copy.deepcopy(common);worker.update(command=['worker'],profiles=['collection'],restart='unless-stopped',networks={'catalog':None,'provider-egress':None},volumes=[dict(type='bind',source=state,target='/var/lib/item-provider-state',bind={'create_host_path':False})])
    worker['environment'].update(ADPICK_STORAGE_APPROVED='true',ADPICK_FILTERING_APPROVED='true',ADPICK_RATE_LIMIT_PER_MINUTE='10',STATE_DB_PATH='/var/lib/item-provider-state/provider-state.sqlite3')
    worker['secrets'].append('adpick_api_key')
    sync=copy.deepcopy(common);sync.update(command=['sync','--help'],profiles=['sync'],restart='no',volumes=[dict(type='bind',source=env['ITEM_EXPORT_DIR'],target='/exports',read_only=True,bind={})])
    db=dict(image=env['ITEM_DB_IMAGE'],pull_policy='never',networks={'catalog':None},mem_limit='536870912',memswap_limit='536870912',
        environment={'POSTGRES_PASSWORD_FILE':'/run/secrets/catalog_admin_password','POSTGRES_INITDB_ARGS':'--auth-host=scram-sha-256'},
        command=['postgres','-c','shared_preload_libraries=pg_cron','-c','cron.database_name=hobbytree_items','-c','cron.use_background_workers=on','-c','max_connections=30','-c','shared_buffers=64MB'],
        volumes=[dict(type='bind',source=env['ITEM_DB_DIR'],target='/var/lib/postgresql/data',bind={})],
        healthcheck={'test':['CMD','pg_isready','-h','127.0.0.1','-U','postgres','-d','hobbytree_items']})
    config=dict(name='hobbytree-items',services={'item-api':api,'item-worker':worker,'item-sync':sync,'catalog-db':db},
        networks={'catalog':{'internal':True},'ingress':{},'provider-egress':{'driver':'bridge'}},
        secrets={n:{'file':env['ITEM_SECRET_DIR']+'/'+n} for n in ['item_service_token','item_db_password','item_db_init_password','catalog_admin_password','adpick_api_key']})
    return env,state,config


class CollectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.env,self.state,self.config=fixture(self.root)
        self.text=''.join(k+'='+v+'\n' for k,v in self.env.items())

    def stage(self,output=None):
        return c.stage(self.config,self.text,self.state,'/opt/item-reviewed',output or self.root/'staged')

    def test_namespace_overrides_require_new_review(self):
        for name in self.config['services']:
            for key in ('pid', 'ipc', 'userns_mode', 'cgroup', 'uts'):
                config=copy.deepcopy(self.config)
                config['services'][name][key]='host'
                with self.subTest(service=name,key=key),self.assertRaises(AssertionError):
                    verify(config,collection=True,provider_state_dir=self.state)

    def test_disabled_default_remains_closed_and_collection_explicit(self):
        with self.assertRaises(AssertionError):verify(self.config)
        verify(self.config,collection=True,provider_state_dir=self.state)
        self.config['services']['item-api']['environment']['ADPICK_FILTERING_APPROVED']='true'
        with self.assertRaises(AssertionError):verify(self.config,collection=True,provider_state_dir=self.state)

    def test_one_compose_for_unit_and_policy_and_no_mutable_compose_hash(self):
        marker=Path(self.state)/'provider-state.sqlite3';marker.write_bytes(b'synthetic-state')
        p=self.stage();out=self.root/'staged'
        self.assertEqual(marker.read_bytes(),b'synthetic-state')
        self.assertEqual(p['service']['compose'],'/opt/item-reviewed/compose.json')
        self.assertIn('-f /opt/item-reviewed/compose.json',(out/'hobbytree-items.service').read_text())
        self.assertNotIn(p['service']['compose'],p['protectedFiles'])
        self.assertIn('/opt/item-reviewed/compose.items.collection.yml',p['protectedFiles'])
        self.assertFalse(p['enabled']);self.assertFalse(p['providerPermissionVerified'])
        self.assertIsNone(p['service']['runtimeContract']);self.assertIsNone(p['service']['dataContract'])
        self.assertIn('ITEM_PROVIDER_STATE_DIR='+self.state,(out/'runtime.env').read_text())
        if os.name!='nt':
            self.assertEqual((out/'runtime.env').stat().st_mode&0o777,0o600)
        with self.assertRaises(FileExistsError):self.stage()

    def test_image_only_contract_ignores_api_but_preserves_worker(self):
        old=c.contracts.compose_contract(self.config,'item-api')
        changed=copy.deepcopy(self.config);changed['services']['item-api']['image']='example.test/new@sha256:'+'c'*64
        self.assertEqual(c.contracts.compose_contract(changed,'item-api'),old)
        changed['services']['item-worker']['image']='example.test/new@sha256:'+'c'*64
        self.assertNotEqual(c.contracts.compose_contract(changed,'item-api'),old)

    def test_only_collection_worker_has_dedicated_egress(self):
        verify(self.config,collection=True,provider_state_dir=self.state)
        for name in ('item-api','item-sync','catalog-db'):
            config=copy.deepcopy(self.config)
            config['services'][name]['networks']['provider-egress']=None
            with self.subTest(name=name),self.assertRaises(AssertionError):verify(config,collection=True,provider_state_dir=self.state)
        for networks in ({'catalog':None},{'catalog':None,'ingress':None},
                         {'catalog':None,'provider-egress':None,'ingress':None}):
            config=copy.deepcopy(self.config);config['services']['item-worker']['networks']=networks
            with self.subTest(networks=networks),self.assertRaises(AssertionError):verify(config,collection=True,provider_state_dir=self.state)

    def test_egress_network_definition_and_worker_ports_are_fixed(self):
        changes=[('driver','host'),('driver','overlay'),('internal',True),('external',True),
                 ('name','hobbytree-items_catalog'),('driver_opts',{'unreviewed':'true'}),
                 ('ipam',{'config':[{'subnet':'10.99.0.0/24'}]})]
        for key,value in changes:
            config=copy.deepcopy(self.config);config['networks']['provider-egress'][key]=value
            with self.subTest(key=key,value=value),self.assertRaises(AssertionError):verify(config,collection=True,provider_state_dir=self.state)
        for kind in ('catalog-internet','extra-network','worker-ports','endpoint-options'):
            config=copy.deepcopy(self.config)
            if kind=='catalog-internet':config['networks']['catalog']['internal']=False
            if kind=='extra-network':config['networks']['unreviewed']={}
            if kind=='worker-ports':config['services']['item-worker']['ports']=[{'target':8001,'published':'8001'}]
            if kind=='endpoint-options':config['services']['item-worker']['networks']['provider-egress']={'ipv4_address':'10.99.0.10'}
            with self.subTest(kind=kind),self.assertRaises(AssertionError):verify(config,collection=True,provider_state_dir=self.state)

    def test_default_bridge_omission_is_accepted_without_mutating_render(self):
        for definition in ({}, {'name':'hobbytree-items_provider-egress','ipam':{}}, {'driver':'bridge'}):
            config=copy.deepcopy(self.config)
            config['networks']['provider-egress']=definition
            before=copy.deepcopy(config)
            with self.subTest(definition=definition):
                verify(config,collection=True,provider_state_dir=self.state)
                self.assertEqual(config,before)

    def test_default_bridge_does_not_accept_invalid_explicit_values(self):
        for value in (None,'','Bridge',False,'host','overlay'):
            config=copy.deepcopy(self.config)
            config['networks']['provider-egress']['driver']=value
            with self.subTest(value=value),self.assertRaises(AssertionError):
                verify(config,collection=True,provider_state_dir=self.state)

    def test_rate_limit_is_exact_ten_and_worker_only(self):
        for value in ('','0','6','9','11','010','10.0',10,True,None):
            config=copy.deepcopy(self.config)
            if value is None:config['services']['item-worker']['environment'].pop('ADPICK_RATE_LIMIT_PER_MINUTE')
            else:config['services']['item-worker']['environment']['ADPICK_RATE_LIMIT_PER_MINUTE']=value
            with self.subTest(value=value),self.assertRaises((AssertionError,KeyError)):verify(config,collection=True,provider_state_dir=self.state)
        for name in ('item-api','item-sync','catalog-db'):
            config=copy.deepcopy(self.config);config['services'][name]['environment']['ADPICK_RATE_LIMIT_PER_MINUTE']='10'
            with self.subTest(name=name),self.assertRaises(AssertionError):verify(config,collection=True,provider_state_dir=self.state)

    def test_other_networks_cannot_alias_egress_or_become_external(self):
        for name in ('catalog','ingress'):
            for key,value in [('name','hobbytree-items_provider-egress'),('external',True),('driver','host')]:
                config=copy.deepcopy(self.config);config['networks'][name][key]=value
                with self.subTest(name=name,key=key),self.assertRaises(AssertionError):verify(config,collection=True,provider_state_dir=self.state)

    def test_worker_rate_and_network_remain_in_image_only_contract(self):
        old=c.contracts.compose_contract(self.config,'item-api')
        for kind in ('rate','network'):
            changed=copy.deepcopy(self.config)
            if kind=='rate':changed['services']['item-worker']['environment']['ADPICK_RATE_LIMIT_PER_MINUTE']='11'
            else:changed['services']['item-worker']['networks'].pop('provider-egress')
            with self.subTest(kind=kind):self.assertNotEqual(c.contracts.compose_contract(changed,'item-api'),old)

    def test_plaintext_unknown_and_duplicate_env_rejected(self):
        for extra in ['SERVICE_TOKEN=synthetic-secret\n','ITEM_API_IMAGE=duplicate\n','UNKNOWN=x\n']:
            with self.subTest(extra=extra),self.assertRaises(ValueError):c.settings(self.text+extra,self.state)
        with self.assertRaises(ValueError):c.settings(self.text+'ITEM_PROVIDER_STATE_DIR=/other\n',self.state)

    def test_existing_state_and_no_output_inside_data(self):
        with self.assertRaises(ValueError):c.stage(self.config,self.text,str(self.root/'missing'),'/opt/item-reviewed',self.root/'new')
        with self.assertRaises(ValueError):self.stage(Path(self.state)/'output')
        self.assertFalse((Path(self.state)/'output').exists())
        alias=self.root/'link';alias.symlink_to(self.state,target_is_directory=True)
        with self.assertRaises(ValueError):c.stage(self.config,self.text,str(alias),'/opt/item-reviewed',self.root/'new')

    def test_other_paths_cannot_alias_provider_state(self):
        for key in ('ITEM_DB_DIR','ITEM_EXPORT_DIR','ITEM_SECRET_DIR'):
            alias=self.root/(key.lower()+'-link');alias.symlink_to(self.state,target_is_directory=True)
            values=dict(self.env);values[key]=str(alias)
            text=''.join(k+'='+v+'\n' for k,v in values.items())
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,'SYMLINK_DATA_OR_SECRET_PATH'):
                c.settings(text,self.state)
        parent=self.root/'alias-parent';parent.symlink_to(self.root,target_is_directory=True)
        values=dict(self.env);values['ITEM_DB_DIR']=str(parent/'future-catalog')
        with self.assertRaisesRegex(ValueError,'SYMLINK_DATA_OR_SECRET_PATH'):
            c.settings(''.join(k+'='+v+'\n' for k,v in values.items()),self.state)

    def test_secret_directory_overlap_rejected_before_output(self):
        for secret_dir in (self.root,Path(self.state),Path(self.state)/'secrets'):
            values=dict(self.env);values['ITEM_SECRET_DIR']=str(secret_dir)
            config=copy.deepcopy(self.config)
            for name,secret in config['secrets'].items():secret['file']=str(secret_dir/name)
            with self.subTest(secret_dir=secret_dir),self.assertRaisesRegex(ValueError,'STATE_SECRET_DIR_OVERLAP'):
                c.stage(config,''.join(k+'='+v+'\n' for k,v in values.items()),self.state,
                        '/opt/item-reviewed',self.root/'rejected')
            self.assertFalse((self.root/'rejected').exists())

    def test_target_symlink_and_db_mount_drift_rejected_before_output(self):
        alias=self.root/'target-alias';alias.symlink_to(self.state,target_is_directory=True)
        for target in (str(alias),str(alias/'not-created')):
            with self.subTest(target=target),self.assertRaisesRegex(ValueError,'TARGET_SYMLINK'):
                c.stage(self.config,self.text,self.state,target,self.root/'rejected')
            self.assertFalse((self.root/'rejected').exists())
        self.config['services']['catalog-db']['volumes'][0]['target']='/wrong-data'
        with self.assertRaisesRegex(ValueError,'DB_TARGET_DRIFT'):self.stage()
        self.assertFalse((self.root/'staged').exists())

    def test_api_restart_policy_drift_rejected(self):
        self.config['services']['item-api']['restart']='no'
        with self.assertRaises(AssertionError):self.stage()
        self.assertFalse((self.root/'staged').exists())

    def test_role_state_secret_and_privilege_changes_rejected(self):
        for kind in ('mount','privilege','secret','command','creation','overlap','db-command'):
            config=copy.deepcopy(self.config);worker=config['services']['item-worker']
            if kind=='mount':worker['volumes'][0]['target']='/other'
            if kind=='privilege':worker['privileged']=True
            if kind=='secret':config['services']['item-api']['secrets'].append('adpick_api_key')
            if kind=='command':worker['command']=['sh']
            if kind=='creation':worker['volumes'][0]['bind']['create_host_path']=True
            if kind=='overlap':config['services']['catalog-db']['volumes'][0]['source']=self.state
            if kind=='db-command':config['services']['catalog-db']['command']=['sh']
            with self.subTest(kind=kind),self.assertRaises((AssertionError,ValueError)):verify(config,collection=True,provider_state_dir=self.state)

    def test_paths_and_systemd_substitution_rejected(self):
        for value in ['/opt/../etc','/opt/with space','/opt/%i','/opt/$HOME','/']:
            with self.subTest(value=value),self.assertRaises(ValueError):c.unit(value)
        self.config['services']['item-api']['ports'][0]['host_ip']='10.99.1.11'
        with self.assertRaises(ValueError):self.stage()
        self.assertFalse((self.root/'staged').exists())


if __name__=='__main__':unittest.main()
