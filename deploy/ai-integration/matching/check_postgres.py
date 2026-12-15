"""Run synthetic matching/catalog tests in a disposable internal-only PostgreSQL network."""
import argparse
from pathlib import Path
import subprocess
import time
import uuid


def docker(*args, data=None, check=True):
    result = subprocess.run(['docker', *args], input=data, text=True, encoding='utf8',
                            capture_output=True, timeout=180)
    if check and result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    return result


def check(tests_image, db_image, source):
    name = 'item-matching-478-' + uuid.uuid4().hex[:12]
    network, database, tests = name + '-net', name + '-db', name + '-tests'
    created_network = created_database = False
    try:
        docker('network', 'create', '--internal', '--label', 'hobbytree.scope=matching478', network)
        created_network = True
        # No host port, host volume, production credentials, or provider key.
        docker('run', '-d', '--name', database, '--network', network,
               '--network-alias', 'catalog-test', '--label', 'hobbytree.scope=matching478',
               '--tmpfs', '/var/lib/postgresql/data:rw,size=512m', '--memory', '768m', '--cpus', '1',
               '-e', 'POSTGRES_HOST_AUTH_METHOD=trust', '-e', 'POSTGRES_DB=item_test', db_image,
               '-c', 'shared_preload_libraries=pg_cron', '-c', 'cron.database_name=item_test',
               '-c', 'cron.use_background_workers=on')
        created_database = True
        for _ in range(30):
            if docker('exec', database, 'pg_isready', '-h', '127.0.0.1', '-U', 'postgres',
                      '-d', 'item_test', check=False).returncode == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError('POSTGRES_READY_TIMEOUT')
        for filename in ('001_catalog.sql', '002_pg_cron.sql'):
            docker('exec', '-i', database, 'psql', '-U', 'postgres', '-d', 'item_test',
                   '-v', 'ON_ERROR_STOP=1', data=(source / 'sql' / filename).read_text())
        report = docker('exec', database, 'psql', '-U', 'postgres', '-d', 'item_test',
                        '-At', '-v', 'ON_ERROR_STOP=1', '-c',
                        "SELECT count(*) FROM cron.job WHERE active AND schedule='* * * * *' "
                        "AND jobname IN ('hobbytree-item-catalog-enqueue','hobbytree-item-catalog-purge');")
        if report.stdout.strip() != '2':
            raise RuntimeError('CRON_SCHEDULE_MISMATCH')
        print('PG_CRON_ACTIVE_SCHEDULES=2', flush=True)
        result = docker('run', '--rm', '--name', tests, '--network', network,
                        '--label', 'hobbytree.scope=matching478', '--read-only',
                        '--tmpfs', '/tmp:rw,nosuid,nodev,size=128m', '--memory', '512m', '--cpus', '1',
                        '--entrypoint', 'python', '-e', 'PYTHONDONTWRITEBYTECODE=1',
                        '-e', 'PYTEST_DISABLE_PLUGIN_AUTOLOAD=1',
                        '-e', 'CATALOG_TEST_DATABASE_URL=postgresql://postgres@catalog-test:5432/item_test',
                        tests_image, '-m', 'pytest', '/app/tests', '-q', '--tb=short',
                        '-o', 'cache_dir=/tmp/pytest-cache', '--basetemp=/tmp/tests')
        print(result.stdout + result.stderr, end='')
    finally:
        # Names are unique to this invocation; preserve all pre-existing Docker resources.
        docker('rm', '-f', tests, check=False)
        if created_database:
            docker('rm', '-f', database)
        if created_network:
            docker('network', 'rm', network)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tests-image', required=True)
    parser.add_argument('--db-image', required=True)
    parser.add_argument('--source', type=Path, required=True)
    args = parser.parse_args()
    check(args.tests_image, args.db_image, args.source)
