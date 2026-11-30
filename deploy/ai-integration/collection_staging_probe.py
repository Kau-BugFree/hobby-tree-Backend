"""Real local Compose rendering only, with synthetic paths. No containers/API/AWS started."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

from prepare_collection import stage,contracts
from verify_compose import verify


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
        command=base+['-f',str(source/'compose.items.collection.yml'),'config','--format','json']
        failed=subprocess.run(command,env=env,capture_output=True)
        assert failed.returncode!=0,'Missing state directory variable accepted'
        env['ITEM_PROVIDER_STATE_DIR']=str(state)
        config=json.loads(subprocess.check_output(command,env=env))
        candidate=stage(config,text,str(state),'/opt/item-reviewed',root/'staged')
        again=json.loads(subprocess.check_output(['docker','compose','--env-file',str(root/'staged/runtime.env'),
            '--profile','collection','--profile','sync','-f',str(root/'staged/compose.json'),
            'config','--format','json'],cwd=root,env=env))
        verify(again,collection=True,provider_state_dir=str(state))
        assert contracts.compose_contract(again,'item-api')==candidate['service']['composeContract']
        assert marker.read_bytes()==b'preserve-synthetic-data'
        print('COLLECTION_RENDER_STAGE_RERENDER_PRESERVED_NO_START')


if __name__=='__main__':main()
