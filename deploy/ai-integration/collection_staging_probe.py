"""Real local Compose rendering only, with synthetic paths. No containers/API/AWS started."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import sys

from prepare_collection import stage,contracts
from verify_compose import verify

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'ai-release'))
from runner import DockerHost


def main():
    source=Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix='item-collection-review-') as tmp:
        root=Path(tmp);state=root/'provider';state.mkdir()
        marker=state/'state.sqlite3';marker.write_bytes(b'preserve-synthetic-data')
        values=dict(ITEM_API_IMAGE='example.test/api@sha256:'+'a'*64,ITEM_DB_IMAGE='example.test/db@sha256:'+'b'*64,
            AI_PRIVATE_IP='10.99.1.10',ITEM_DB_DIR=str(root/'catalog'),ITEM_SECRET_DIR=str(root/'secrets'),
            ITEM_EXPORT_DIR=str(root/'exports'))
        text=''.join(k+'='+v+'\n' for k,v in values.items())
        envfile=root/'source.env';envfile.write_text(text)
        # Do not inherit any real project environment values into the fixture render.
        env={k:v for k,v in os.environ.items() if not k.startswith(('ITEM_','ADPICK_','AI_PRIVATE_IP','COMPOSE_'))}
        base=['docker','compose','--env-file',str(envfile),'--profile','collection','--profile','sync',
              '-f',str(source/'compose.items.yml')]
        disabled=json.loads(subprocess.check_output(base+['config','--format','json'],env=env))
        verify(disabled)
        assert set(disabled['services']['item-worker']['networks'])=={'catalog'}
        assert 'ADPICK_RATE_LIMIT_PER_MINUTE' not in disabled['services']['item-worker']['environment']
        command=base+['-f',str(source/'compose.items.collection.yml'),'config','--format','json']
        failed=subprocess.run(command,env=env,capture_output=True)
        assert failed.returncode!=0,'Missing state directory variable accepted'
        env['ITEM_PROVIDER_STATE_DIR']=str(state)
        config=json.loads(subprocess.check_output(command,env=env))
        # Reproduce the existing host source with its implicit default bridge.
        legacy=root/'legacy-overlay.json'
        legacy.write_text(json.dumps({'services':{'item-api':{'environment':{'ADPICK_STORAGE_APPROVED':'true'}},
            'item-worker':{'restart':'unless-stopped','environment':{'ADPICK_STORAGE_APPROVED':'true','ADPICK_FILTERING_APPROVED':'true',
                'ADPICK_RATE_LIMIT_PER_MINUTE':'10','STATE_DB_PATH':'/var/lib/item-provider-state/provider-state.sqlite3'},
                'volumes':[{'type':'bind','source':str(state),'target':'/var/lib/item-provider-state',
                            'bind':{'create_host_path':False}}],
                'networks':['catalog','provider-egress']}},'networks':{'provider-egress':{}}}))
        previous=json.loads(subprocess.check_output(base+['-f',str(legacy),'config','--format','json'],env=env))
        assert 'driver' not in previous['networks']['provider-egress']
        verify(previous,collection=True,provider_state_dir=str(state))
        normalized=json.loads(json.dumps(previous))
        normalized['networks']['provider-egress']['driver']='bridge'
        assert contracts.compose_contract(normalized,'item-api')==contracts.compose_contract(config,'item-api')
        candidate=stage(config,text,str(state),'/opt/item-reviewed',root/'staged')
        # Exercise the real render method; host trust/ownership installation is outside this local probe.
        host=object.__new__(DockerHost)
        host.m={'service':'item-api'}
        host.target=candidate['service']
        host.base=['docker','compose','--env-file',str(root/'staged/runtime.env'),'-p','hobbytree-items',
                   '-f',str(root/'staged/compose.json')]
        again=host.render_config()
        verify(again,collection=True,provider_state_dir=str(state))
        assert set(again['services']['item-worker']['networks'])=={'catalog','provider-egress'}
        assert again['services']['item-worker']['environment']['ADPICK_RATE_LIMIT_PER_MINUTE']=='10'
        assert contracts.compose_contract(again,'item-api')==candidate['service']['composeContract']
        changed=root/'override.json'
        changed.write_text(json.dumps({'services':{'item-api':{'image':'example.test/new@sha256:'+'c'*64}}}))
        replaced=host.render_config([changed])
        assert set(replaced['services'])==set(config['services'])
        assert replaced['services']['item-worker']['image']==config['services']['item-worker']['image']
        assert set(replaced['services']['item-worker']['networks'])=={'catalog','provider-egress'}
        assert replaced['services']['item-worker']['environment']['ADPICK_RATE_LIMIT_PER_MINUTE']=='10'
        assert contracts.compose_contract(replaced,'item-api')==candidate['service']['composeContract']
        assert marker.read_bytes()==b'preserve-synthetic-data'
        print('COLLECTION_RENDER_STAGE_RERENDER_PRESERVED_NO_START')


if __name__=='__main__':main()
