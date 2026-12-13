"""Prepare a local trial image with the exact operating JAR and patched OS runtime.

No AWS calls, pull, push, production commands or application starts. Images must
already exist in a local Docker engine. An exclusive evidence directory is kept.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess


def require(ok, message):
    if not ok:
        raise ValueError(message)


def docker(*args):
    return subprocess.check_output(['docker', *args], text=True, encoding='utf-8', timeout=60)


def inspect(reference):
    values = json.loads(docker('image', 'inspect', reference))
    require(len(values) == 1, 'Ambiguous local image')
    value = values[0]
    require(value['Os'] == 'linux' and value['Architecture'] == 'amd64'
            and value['Config']['User'] == '10001:10001', 'Unexpected image platform or user')
    return value


def validate_identity(operating, reference, revision):
    require(re.fullmatch(r'.+@sha256:[0-9a-f]{64}', reference), 'Operating digest required')
    require(reference in operating.get('RepoDigests', []), 'Operating digest not present locally')
    require(operating['Config'].get('Labels', {}).get('org.opencontainers.image.revision') == revision,
            'Operating revision mismatch')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--operating-image', required=True)
    parser.add_argument('--operating-revision', required=True)
    parser.add_argument('--expected-jar-sha256', required=True)
    parser.add_argument('--patched-image', required=True)
    parser.add_argument('--patched-revision', required=True)
    parser.add_argument('--trial-tag', required=True)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    require(not any(os.environ.get(k) for k in ('DOCKER_HOST', 'DOCKER_CONTEXT')), 'Local default context required')
    context = json.loads(docker('context', 'inspect'))[0]
    require(context['Endpoints']['docker']['Host'].startswith(('unix://', 'npipe://')), 'Remote Docker prohibited')
    for value in (args.operating_revision, args.patched_revision):
        require(re.fullmatch('[0-9a-f]{40}', value), 'Full source revision required')
    require(re.fullmatch('[0-9a-f]{64}', args.expected_jar_sha256), 'JAR SHA256 required')
    require(re.fullmatch(r'[a-z0-9][a-z0-9./:_@-]*', args.patched_image), 'Invalid patched reference')
    require(re.fullmatch(r'hobbytree/backend:trial-[a-z0-9-]+', args.trial_tag), 'Trial-only local tag required')
    output = args.output.resolve()
    require(not output.exists(), 'Never reuse an evidence directory')
    output.mkdir(parents=True)
    original = inspect(args.operating_image)
    validate_identity(original, args.operating_image, args.operating_revision)
    patched = inspect(args.patched_image)
    require(patched['Config'].get('Labels', {}).get('org.opencontainers.image.revision') == args.patched_revision,
            'Patched runtime revision mismatch')
    # Verify the patched guard without starting Java or permitting network access.
    guard = docker('run', '--rm', '--network', 'none', '--read-only', '--cap-drop', 'ALL',
                   '--security-opt', 'no-new-privileges', '--entrypoint',
                   '/usr/local/lib/hobbytree/check-runtime-packages.sh', args.patched_image)
    (output / 'package-floors.log').write_text(guard, encoding='utf-8')
    container = docker('create', '--network', 'none', '--read-only', '--cap-drop', 'ALL',
                       '--entrypoint', '/bin/true', args.operating_image).strip()
    require(re.fullmatch('[0-9a-f]{64}', container), 'Unexpected local container ID')
    try:
        for name in ('hobbytree.jar', 'docker-entrypoint.sh', 'validate-ec2-config.py'):
            docker('cp', container + ':/app/' + name, str(output / name))
    finally:
        docker('rm', container)
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in output.iterdir() if p.is_file()}
    require(hashes['hobbytree.jar'] == args.expected_jar_sha256, 'Operating JAR changed; no image build')
    dockerfile = ('FROM ' + args.patched_image + '\n'
                  'COPY --chown=10001:10001 hobbytree.jar /app/hobbytree.jar\n'
                  'COPY --chmod=0555 docker-entrypoint.sh /app/docker-entrypoint.sh\n'
                  'COPY --chmod=0444 validate-ec2-config.py /app/validate-ec2-config.py\n'
                  'USER 10001:10001\n')
    (output / 'Dockerfile').write_text(dockerfile, encoding='utf-8')
    (output / '.dockerignore').write_text('*\n!Dockerfile\n!hobbytree.jar\n!docker-entrypoint.sh\n!validate-ec2-config.py\n', encoding='utf-8')
    with (output / 'build.log').open('xb') as log:
        subprocess.run(['docker', 'build', '--network', 'none', '--pull=false', '--platform', 'linux/amd64',
                        '--label', 'org.opencontainers.image.revision=' + args.patched_revision,
                        '--label', 'io.hobbytree.operating-revision=' + args.operating_revision,
                        '--label', 'io.hobbytree.trial-only=true', '-t', args.trial_tag, str(output)],
                       check=True, stdout=log, stderr=subprocess.STDOUT, timeout=300)
    require(inspect(args.patched_image)['Id'] == patched['Id'], 'Patched source tag changed')
    trial = inspect(args.trial_tag)
    verified = output / 'verified-files'
    verified.mkdir()
    check_container = docker('create', '--network', 'none', '--read-only', '--cap-drop', 'ALL',
                             '--entrypoint', '/bin/true', args.trial_tag).strip()
    require(re.fullmatch('[0-9a-f]{64}', check_container), 'Unexpected trial container ID')
    try:
        for name in ('hobbytree.jar', 'docker-entrypoint.sh', 'validate-ec2-config.py'):
            docker('cp', check_container + ':/app/' + name, str(verified / name))
            require(hashlib.sha256((verified / name).read_bytes()).hexdigest() == hashes[name],
                    'Built trial artifact differs: ' + name)
    finally:
        docker('rm', check_container)
    record = dict(trialOnly=True, image=args.trial_tag, imageId=trial['Id'], patchedImageId=patched['Id'],
                  operatingImage=args.operating_image, operatingRevision=args.operating_revision,
                  patchedRevision=args.patched_revision, preservedFileSha256=hashes,
                  published=False, operatingCommands=0, applicationStarts=0,
                  securityGate='Exact trial archive scan and integration tests required before load')
    with (output / 'candidate.json').open('x', encoding='utf-8') as f:
        json.dump(record, f, indent=2)
    print(json.dumps(record))


if __name__ == '__main__':
    main()
