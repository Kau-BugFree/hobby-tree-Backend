"""Host-side commands for one disposable, local-only Compose project."""
import argparse
import json
import math
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
COMPOSE = ['docker', 'compose', '-p', 'ht-load464', '-f', str(ROOT / 'compose.yml')]


def run(args, capture=False):
    return subprocess.run(args, check=True, text=True, encoding='utf-8',
                          stdout=subprocess.PIPE if capture else None).stdout


def validate_model(model):
    expected = {'backend', 'postgres', 'redis', 'mock-ai', 'driver'}
    if set(model['services']) != expected:
        raise ValueError('Unexpected Compose service')
    if not model['networks']['default']['internal']:
        raise ValueError('External network prohibited')
    for service in model['services'].values():
        if service.get('ports') or service.get('network_mode') or service.get('privileged'):
            raise ValueError('Published ports, host networking and privilege prohibited')
        if set(service.get('networks', {})) != {'default'}:
            raise ValueError('Unexpected service network')
        if any(k.startswith(('AWS_', 'ANTHROPIC_', 'GOOGLE_APPLICATION_CREDENTIALS'))
               for k in service.get('environment', {})):
            raise ValueError('External credentials prohibited')
    if model['services']['postgres']['environment']['POSTGRES_DB'] != 'hobbytree_load464':
        raise ValueError('Wrong fixture database')


def local_guard():
    if os.environ.get('DOCKER_HOST') or os.environ.get('DOCKER_CONTEXT'):
        raise ValueError('Use a local Docker context without environment overrides')
    context = json.loads(run(['docker', 'context', 'inspect'], True))[0]
    endpoint = context['Endpoints']['docker']['Host']
    if not endpoint.startswith(('npipe://', 'unix://')):
        raise ValueError('Only a local Docker socket is supported')
    model = json.loads(run(COMPOSE + ['--profile', 'tools', 'config', '--format', 'json'], True))
    validate_model(model)


def recovery_wait_seconds(result, requested):
    if requested is not None:
        return requested
    # Scheduler handles at most 50 records, then waits 60s after that batch finishes.
    return max(130, math.ceil(result['latestRetrySeconds'])
               + 60 * (math.ceil(result['analysisPending'] / 50) + 1))


def verify(wait_seconds=None):
    deadline = None
    query = (ROOT / 'verify.sql').read_text(encoding='utf-8')
    while True:
        raw = run(COMPOSE + ['exec', '-T', 'postgres', 'psql', '-X', '-v', 'ON_ERROR_STOP=1',
                            '-U', 'load_owner', '-d', 'hobbytree_load464', '-Atc', query], True)
        result = json.loads(raw)
        if deadline is None:
            budget = recovery_wait_seconds(result, wait_seconds)
            deadline = time.monotonic() + budget
        result['observationBudgetSeconds'] = budget
        result['observation'] = 'PENDING' if result['analysisPending'] else 'DRAINED'
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        (ROOT / 'results' / (stamp + '-integrity.json')).write_text(
            json.dumps(result, indent=2), encoding='utf-8')
        if result['fixture'] != 'TEST_ONLY_load464':
            raise ValueError('Wrong fixture marker')
        if any(result[k] for k in ('invalidCompletion', 'missingAnalysis', 'missingGrowth', 'growthMismatch')):
            raise ValueError('Record/analysis/growth invariant failed ' + json.dumps(result))
        if not result['analysisPending'] or time.monotonic() >= deadline:
            print(json.dumps(result), flush=True)
            return result
        time.sleep(3)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['up', 'smoke', 'run', 'speech', 'verify', 'stats', 'down'])
    parser.add_argument('--wait-seconds', type=int)
    args, driver_args = parser.parse_known_args()
    if args.action != 'run' and driver_args:
        parser.error('Driver arguments are accepted only by run')
    if args.wait_seconds is not None and (args.action != 'verify' or not 0 <= args.wait_seconds <= 86400):
        parser.error('wait-seconds is supported only for verify, in range 0..86400')
    local_guard()
    (ROOT / 'results').mkdir(exist_ok=True)
    if args.action == 'up':
        run(COMPOSE + ['up', '-d', '--build', '--force-recreate', '--wait', '--wait-timeout', '240'])
    elif args.action == 'smoke':
        run(COMPOSE + ['run', '--rm', 'driver', '--seconds', '1', '--users', '1'])
        result = verify(130)
        if result['completed'] == 0 or result['analysisPending'] != 0:
            raise ValueError('Smoke requires a completed and analyzed record')
    elif args.action == 'run':
        run(COMPOSE + ['run', '--rm', 'driver', *driver_args])
    elif args.action == 'speech':
        run(COMPOSE + ['run', '--rm', '--entrypoint', 'python', 'driver', '-B', '/tools/speech.py'])
    elif args.action == 'verify':
        if verify(args.wait_seconds)['analysisPending']:
            print('Analysis observation is incomplete. Check the saved queue/retry metrics '
                  'and extend verify --wait-seconds as needed.')
            raise SystemExit(2)
    elif args.action == 'stats':
        ids = run(COMPOSE + ['ps', '-q'], True).split()
        if not ids:
            raise ValueError('No running fixture containers')
        stats = run(['docker', 'stats', '--no-stream', '--format', '{{json .}}', *ids], True)
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        (ROOT / 'results' / (stamp + '-stats.jsonl')).write_text(stats, encoding='utf-8')
        print(stats)
    else:
        run(COMPOSE + ['--profile', 'tools', 'down', '--volumes'])


if __name__ == '__main__':
    main()
