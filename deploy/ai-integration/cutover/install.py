"""Approved API/worker-only replacement. Never restore an older database over current data."""
import hashlib
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import time

import preflight as p
from contracts import approved_images, compose_contract, fingerprint, runtime_contract, scan_gate
from data_contract import candidate_policy_transition, verify_policy
from runner import atomic, exclusive, write_json, DockerHost


from install_safety import transact, PreservationError, dump_catalog, sqlite_state_summary, ConfigurationDriftError

def preserve(ok, reason):
    if not ok: raise PreservationError(reason)


class Host:
    def __init__(self):
        self.original_raw = (p.WORK / 'original-policy').read_bytes()
        self.original = json.loads(self.original_raw)
        self.artifact = json.loads((p.ROOT / 'compatibility.json').read_bytes())
        self.policy = candidate_policy_transition(self.original, self.artifact)
        self.manifest = json.loads((p.WORK / 'manifest.json').read_bytes())
        self.before = json.loads((p.WORK / 'before-inspect.json').read_bytes())
        self.original_compose = (p.WORK / 'original-compose').read_bytes()
        self.resolved_before = json.loads((p.WORK / 'resolved-before.json').read_bytes())
        self.candidate_compose = (p.WORK / 'candidate-compose').read_bytes()
        self.peers = json.loads((p.WORK / 'peers.json').read_bytes())
        self.compose_path = Path(self.policy['services']['item-api']['compose'])
        self.journal = {'id': p.WORK.name, 'manifest': self.manifest,
                        'manifestHash': fingerprint(self.manifest), 'createdNs': time.time_ns(),
                        'stage': 'preflight', 'paidCalls': 0}

    def mark(self, stage, error=None):
        self.journal['stage'] = stage
        if error is not None:
            self.journal['failure'] = str(error) if isinstance(error, ValueError) else type(error).__name__
        self.journal['updatedNs'] = time.time_ns()
        write_json(p.WORK / 'journal.json', self.journal)

    def peer_check(self):
        for cid, expected in self.peers.items():
            c = json.loads(p.run(['docker', 'inspect', cid]))[0]
            actual = {'state': c['State']['Status'], 'image': c['Image'], 'started': c['State']['StartedAt']}
            p.require(actual == expected, 'PEER_SERVICE_CHANGED')

    def check(self):
        p.window()
        p.require(not (p.WORK / 'journal.json').exists(), 'INSTALL_ALREADY_ATTEMPTED')
        self.ledger_check()
        self.config_owned(candidate_allowed=False)
        p.require(json.loads((p.WORK / 'preflight.json').read_bytes())['status'] == 'PREFLIGHT_PASSED', 'PREFLIGHT_REQUIRED')
        p.require(p.digest(p.POLICY) == p.PLAN['policySha256'], 'POLICY_DRIFT')
        p.require(p.digest(self.compose_path) == p.PLAN['composeSha256'], 'COMPOSE_DRIFT')
        p.require(hashlib.sha256(self.original_raw).hexdigest() == p.PLAN['policySha256'], 'BACKUP_POLICY_DRIFT')
        p.require(hashlib.sha256(self.original_compose).hexdigest() == p.PLAN['composeSha256'], 'BACKUP_COMPOSE_DRIFT')
        verify_policy(self.policy, self.artifact)
        config = json.loads(self.candidate_compose)
        before_config = json.loads((p.WORK / 'resolved-before.json').read_bytes())
        state_dir = before_config['services']['item-worker']['volumes'][0]['source']
        expected = p.candidate_collection(before_config, p.OLD, p.NEW, state_dir)
        p.require(config == expected, 'NON_IMAGE_COMPOSE_CHANGE')
        p.require(compose_contract(config, 'item-api') == p.PLAN['composeContractCandidate'], 'CANDIDATE_CONTRACT_DRIFT')
        for role, before in self.before.items():
            now = p.inspect(role)
            p.require(now['Id'] == before['Id'] and now['State']['StartedAt'] == before['State']['StartedAt'], 'CONTAINER_DRIFT')
            p.require(runtime_contract(now) == runtime_contract(before), 'RUNTIME_DRIFT')
        self.peer_check()
        DockerHost(self.policy, self.manifest, p.WORK).protected()
        p.scan()
        scan_gate(self.manifest, json.loads((p.WORK / 'scan.json').read_bytes()))
        p.require(p.shutil.disk_usage(p.WORK).free >= 4 * 1024**3, 'DISK_HEADROOM')
        self.mark('preflight')

    def ledger_check(self):
        # Preflight and install are separate invocations; repeat under the install lock.
        records = []
        for path in p.WORK.parent.glob('*/journal.json'):
            record = json.loads(path.read_bytes())
            p.require(record['stage'] in ('completed', 'rolled_back', 'rejected')
                      or (path.parent / 'recovered').is_file(), 'PREVIOUS_ATTEMPT_UNRESOLVED')
            records.append(record)
        p.require(approved_images(self.policy, records)['item-api'] == p.OLD, 'IMAGE_LEDGER_DRIFT')

    def sql(self, statement):
        return p.run(['docker', 'exec', 'hobbytree-items-catalog-db-1', 'psql', '-X', '-q', '-U',
                      'postgres', '-d', 'hobbytree_items', '-v', 'ON_ERROR_STOP=1', '-Atc',
                      'BEGIN READ ONLY; ' + statement + '; COMMIT;'], timeout=90).decode().strip()

    def stop_worker(self):
        p.run(p.base(self.policy) + ['stop', '-t', '45', 'item-worker'], timeout=75)
        p.require(not p.inspect('item-worker')['State']['Running'], 'WORKER_NOT_STOPPED')
        leases = self.sql("SELECT count(*) FROM item_recommender.refresh_jobs WHERE status='LEASED' AND lease_until>extract(epoch FROM now())")
        p.require(leases == '0', 'ACTIVE_COLLECTION_LEASE')

    def catalog(self):
        tables = ['catalog_queries', 'material_source_refs', 'material_export_receipts', 'query_fallbacks',
                  'catalog_snapshots', 'refresh_jobs', 'provider_locks', 'provider_calls']
        result = {}
        for name in tables:
            value = self.sql("SELECT json_build_object('count',count(*),'digest',md5(coalesce(string_agg(md5(row_to_json(t)::text),'' ORDER BY md5(row_to_json(t)::text)),''))) FROM item_recommender." + name + ' t')
            result[name] = json.loads(value)
        return result

    def state_path(self):
        mounts = self.before['item-worker']['Mounts']
        mount = next(m for m in mounts if m['Destination'] == '/var/lib/item-provider-state')
        path = Path(mount['Source']) / 'provider-state.sqlite3'
        return path

    def state_summary(self, backup=False):
        return sqlite_state_summary(self.state_path(),
                                    p.WORK / 'provider-state-backup.sqlite3' if backup else None)

    def backup(self):
        p.window()
        # Background retention stays enabled. Reject imminent expiry instead of changing cron.
        imminent = self.sql("SELECT count(*) FROM item_recommender.catalog_snapshots WHERE offers_json IS NOT NULL AND expires_at<extract(epoch FROM now())+3600")
        p.require(imminent == '0', 'IMMINENT_RETENTION_REVIEW_REQUIRED')
        self.catalog_before = self.catalog()
        self.state_before = self.state_summary()
        preserve(self.state_summary(backup=True) == self.state_before, 'STATE_CHANGED_DURING_BACKUP')
        target = p.WORK / 'catalog-backup.dump'
        db = self.before['catalog-db']
        secret = next(m for m in db['Mounts'] if m['Destination'] == '/run/secrets/catalog_admin_password')
        p.require(secret['Type'] == 'bind' and secret['RW'] is False, 'DB_SECRET_MOUNT_CONTRACT')
        dump_catalog(db['Image'], db['Id'], secret['Source'], target)
        toc = p.run(['docker', 'exec', '-i', 'hobbytree-items-catalog-db-1', 'pg_restore', '--list'],
                    data=target.read_bytes()).decode()
        p.require('TABLE DATA item_recommender catalog_snapshots' in toc, 'BACKUP_TOC_INVALID')
        preserve(self.catalog() == self.catalog_before, 'CATALOG_CHANGED_DURING_BACKUP')
        p.require(p.shutil.disk_usage(p.WORK).free >= 4 * 1024**3, 'BACKUP_DISK_HEADROOM')
        write_json(p.WORK / 'preservation-before.json', {'catalog': self.catalog_before, 'state': self.state_before,
                   'dumpSha256': p.digest(target), 'dumpBytes': target.stat().st_size, 'tocVerified': True})

    def before_switch(self):
        p.window()
        self.config_owned(candidate_allowed=False)

    def config_owned(self, candidate_allowed=False):
        policies = [self.original]
        compose_bytes = [self.original_compose]
        if candidate_allowed:
            policies.append(self.policy)
            compose_bytes.append(self.candidate_compose)
        try:
            if json.loads(p.POLICY.read_bytes()) not in policies or self.compose_path.read_bytes() not in compose_bytes:
                raise ConfigurationDriftError('CONFIG_CHANGED_BY_ANOTHER_ACTOR')
            resolved = p.render(self.original)
            if resolved != self.resolved_before and (not candidate_allowed or resolved != json.loads(self.candidate_compose)):
                raise ConfigurationDriftError('RESOLVED_CONFIG_CHANGED')
            # A resolved candidate hides interpolation changes in the original source.
            # Render the saved original with the live environment and original project dir.
            command = p.base(self.original)
            command[command.index('-f') + 1] = str(p.WORK / 'original-compose')
            command += ['--project-directory', str(self.compose_path.parent), 'config', '--format', 'json']
            if json.loads(p.run(command)) != self.resolved_before:
                raise ConfigurationDriftError('RECOVERY_ENVIRONMENT_CHANGED')
        except (OSError, ValueError):
            raise ConfigurationDriftError('CONFIG_OWNERSHIP_UNVERIFIED') from None

    def switch(self):
        p.run(p.base(self.policy) + ['stop', '-t', '40', 'item-api'], timeout=70)
        self.config_owned(candidate_allowed=False)
        self.policy['services']['item-api']['composeContract'] = p.PLAN['composeContractCandidate']
        atomic(self.compose_path, self.candidate_compose)
        write_json(p.POLICY, self.policy)
        p.run(p.base(self.policy) + ['up', '-d', '--no-deps', '--no-build', '--pull', 'never',
              '--force-recreate', '--wait', '--wait-timeout', '150', 'item-api', 'item-worker'], timeout=210)

    def api_probe(self):
        # The recommendation route only reads the stored catalog; no provider/LLM request.
        code = """import json,urllib.request,urllib.error
from pathlib import Path
body=json.dumps({'activityId':1,'activityContentVersion':1,'reviewStatus':'PUBLISHED','materials':[{'materialId':1,'name':'flour'}]}).encode()
url='http://127.0.0.1:8001/internal/v1/item-recommendations'
try:urllib.request.urlopen(urllib.request.Request(url,data=body,headers={'Content-Type':'application/json'}),timeout=8);raise AssertionError('AUTH_NOT_ENFORCED')
except urllib.error.HTTPError as e:assert e.code==401
token=Path('/run/secrets/item_service_token').read_text().strip()
with urllib.request.urlopen(urllib.request.Request(url,data=body,headers={'Content-Type':'application/json','X-Service-Token':token}),timeout=8) as r:
 result=json.load(r);assert r.status==200 and result['isSuccess'] is True
print(json.dumps({'unauthorizedStatus':401,'storedCatalogStatus':200,'providerCalls':0}))
"""
        result = json.loads(p.run(['docker', 'exec', 'hobbytree-items-item-api-1', 'python', '-c', code]))
        write_json(p.WORK / 'api-probe.json', result)

    def verify_running(self, image):
        for role in ('item-api', 'item-worker'):
            c = p.inspect(role)
            p.require(c['Config']['Image'] == image and c['State']['Running'], 'WRONG_RUNNING_IMAGE')
            p.require(not c['State']['OOMKilled'] and c['RestartCount'] == 0, 'CANDIDATE_UNSTABLE')
            expected_runtime = (p.PLAN['workerRuntimeCandidate']
                                if role == 'item-worker' and image == p.NEW
                                else runtime_contract(self.before[role]))
            p.require(runtime_contract(c) == expected_runtime, 'EFFECTIVE_RUNTIME_CHANGED')
            if role == 'item-api':
                p.require(c['State']['Health']['Status'] == 'healthy', 'API_UNHEALTHY')
        self.peer_check()
        DockerHost(self.policy, self.manifest, p.WORK).protected()

    def verify(self):
        p.window()
        self.verify_running(p.NEW)
        self.api_probe()
        time.sleep(12)
        self.verify_running(p.NEW)
        self.verify_preservation(required=True)
        p.require(json.loads(p.POLICY.read_bytes()) == self.policy, 'INSTALLED_POLICY_MISMATCH')
        p.require(compose_contract(p.render(self.policy), 'item-api') == p.PLAN['composeContractCandidate'], 'INSTALLED_COMPOSE_MISMATCH')
        records = [json.loads(f.read_bytes()) for f in p.WORK.parent.glob('*/journal.json') if f.parent != p.WORK]
        proposed = dict(self.journal, stage='completed')
        p.require(approved_images(self.policy, records + [proposed])['item-api'] == p.NEW, 'LEDGER_MISMATCH')
        self.journal['preservationVerified'] = True
        self.journal['apiProbe'] = {'unauthorized': 401, 'storedCatalog': 200}

    def verify_preservation(self, required=False):
        if required:
            preserve(hasattr(self, 'catalog_before') and hasattr(self, 'state_before'), 'PRESERVATION_BASELINE_MISSING')
        try:
            if hasattr(self, 'catalog_before'):
                preserve(self.catalog() == self.catalog_before, 'CATALOG_PRESERVATION_MISMATCH')
            if hasattr(self, 'state_before'):
                preserve(self.state_summary() == self.state_before, 'PROVIDER_STATE_CHANGED')
        except PreservationError:
            raise
        except Exception:
            raise PreservationError('RECOVERY_PRESERVATION_UNVERIFIED') from None

    def restart_worker(self):
        self.config_owned(candidate_allowed=False)
        # Reconcile a possibly still-running daemon-side stop before sending start.
        p.run(p.base(self.original) + ['stop', '-t', '45', 'item-worker'], timeout=75)
        p.require(not p.inspect('item-worker')['State']['Running'], 'RECOVERY_STOP_UNCONFIRMED')
        self.config_owned(candidate_allowed=False)
        p.run(p.base(self.original) + ['start', 'item-worker'], timeout=90)
        self.verify_running(p.OLD)

    def restore(self):
        self.config_owned(candidate_allowed=True)
        # Reuse current DB/state; no data restore, cleanup, or migration command.
        p.run(p.base(self.policy) + ['stop', '-t', '40', 'item-api', 'item-worker'], timeout=100)
        self.config_owned(candidate_allowed=True)
        atomic(self.compose_path, self.original_compose)
        atomic(p.POLICY, self.original_raw)
        p.run(p.base(self.original) + ['up', '-d', '--no-deps', '--no-build', '--pull', 'never',
              '--force-recreate', '--wait', '--wait-timeout', '150', 'item-api', 'item-worker'], timeout=210)
        self.verify_running(p.OLD)
        p.require(p.digest(p.POLICY) == p.PLAN['policySha256'] and p.digest(self.compose_path) == p.PLAN['composeSha256'], 'RESTORE_CONFIG_MISMATCH')


def main():
    os.umask(0o077)
    p.verify_package(p.ROOT)
    p.require(os.geteuid() == 0, 'ROOT_REQUIRED')
    def interrupted(signum, frame):
        raise TimeoutError('INSTALL_INTERRUPTED')
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGALRM, interrupted)
    signal.alarm(1200)
    with exclusive(p.WORK.parent):
        p.require(not (p.WORK / 'journal.json').exists(), 'INSTALL_ALREADY_ATTEMPTED')
        host = Host()
        try:
            result = transact(host)
            print(json.dumps({'status': result, 'services': ['item-api', 'item-worker'], 'paidCalls': 0}))
        except BaseException:
            print(json.dumps({'status': host.journal['stage'], 'failure': host.journal.get('failure'), 'paidCalls': 0}))
            raise SystemExit(1) from None
        finally:
            signal.alarm(0)

if __name__ == '__main__':
    main()
