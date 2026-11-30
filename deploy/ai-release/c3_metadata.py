"""Offline, label-only compatible coach candidate. Never push, scan or dispatch."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import re
import subprocess

BASE_INDEX = 'sha256:a1cd69e97e701ab33da1053783f1863c66256906fce221babcfbfe546a5541cc'
BASE_CONFIG = 'sha256:c109aa353515259a1e8be4f2688a57da5bde3628b16bed37287adb13728b3a22'
BASE_AMD64 = 'sha256:3637f822bd66a694aff85ffb3bc66bea18442639586c1a54b6a619c906da0972'
REGISTRY = '494915081306.dkr.ecr.ap-northeast-2.amazonaws.com/hobbytree/ai-coach'
AI_SOURCE = '9364bface2638fb62c54edef6782ea58d5d73df9'
DATA_CONTRACT = '5ca3ac54d5a17ba1bed134fe58814dfe28812f4215c5c3a9823d6f3d4abee167'
LABEL_PREFIX = 'io.hobbytree.release.'


def require(value, code):
    if not value:
        raise ValueError(code)


def labels(revision):
    require(re.fullmatch(r'[0-9a-f]{40}', revision) is not None, 'REVIEWED_REVISION')
    return {LABEL_PREFIX + 'backend-revision': revision,
            LABEL_PREFIX + 'base-image': REGISTRY + '@' + BASE_AMD64,
            LABEL_PREFIX + 'purpose': 'approved-workflow-verification'}


def dockerfile(base, revision):
    require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9./:@_-]{0,255}', base) is not None,
            'LOCAL_BASE_REFERENCE')
    return 'FROM ' + base + '\n' + '\n'.join(
        'LABEL ' + key + '=' + json.dumps(value) for key, value in sorted(labels(revision).items())) + '\n'


def verify_base(info):
    require(info.get('Os') == 'linux' and info.get('Architecture') == 'amd64', 'BASE_PLATFORM')
    require(info.get('Id') in (BASE_INDEX, BASE_AMD64, BASE_CONFIG), 'BASE_IDENTITY')
    accepted = {REGISTRY + '@' + BASE_INDEX, REGISTRY + '@' + BASE_AMD64,
                'hobbytree/coach-gpu@' + BASE_INDEX}
    require(bool(accepted.intersection(info.get('RepoDigests', []))), 'BASE_PROVENANCE')
    config = info['Config']
    require(config.get('Labels', {}).get('org.opencontainers.image.revision') == AI_SOURCE,
            'AI_SOURCE_CHANGED')
    require(config.get('Labels', {}).get('org.opencontainers.image.source') ==
            'https://github.com/Kau-BugFree/hobby-tree-AI', 'AI_REPOSITORY_CHANGED')
    require(not any(k.startswith(LABEL_PREFIX) for k in config.get('Labels', {})), 'ALREADY_RELABELED')
    require(info.get('RootFS', {}).get('Type') == 'layers' and info['RootFS'].get('Layers'), 'BASE_LAYERS')


def verify_candidate(base, candidate, revision):
    verify_base(base)
    require(candidate.get('Id') != base['Id'] and
            re.fullmatch(r'sha256:[0-9a-f]{64}', candidate.get('Id', '')) is not None,
            'NEW_LOCAL_ID_REQUIRED')
    for key in ('Os', 'Architecture', 'RootFS'):
        require(base.get(key) == candidate.get(key), 'FILESYSTEM_OR_PLATFORM_CHANGED')
    expected = copy.deepcopy(base['Config'])
    expected['Labels'] = {**expected.get('Labels', {}), **labels(revision)}
    require(candidate['Config'] == expected, 'NON_LABEL_RUNTIME_CHANGE')
    # Local containerd IDs may be index IDs, not ECR amd64 manifest digests.
    # Publication must resolve and independently scan the actual ECR digest later.
    return {'filesystemUnchanged': True, 'runtimeDefaultsUnchanged': True,
            'labelsOnly': True, 'aiSourceSha': AI_SOURCE, 'backendRevision': revision,
            'baseAmd64Digest': BASE_AMD64, 'candidateLocalImageId': candidate['Id'],
            'ecrDigest': None, 'ecrPublished': False, 'readyForDeployment': False,
            'manifestInputs': {'version': 1, 'service': 'coach', 'previousImage': REGISTRY + '@' + BASE_AMD64,
                               'sourceSha': AI_SOURCE, 'dataContract': DATA_CONTRACT},
            'pending': ['approved ECR publication and actual amd64 digest identity',
                        'independent fresh scan and reviewed findings/expiry',
                        'reviewed release manifest merged into main',
                        'separate deployment and operator environment approval']}


def verify_base_unchanged(before, after):
    # Docker updates access/usage metadata during a build. Bind the immutable
    # identity and every filesystem/runtime field, not LastTagTime/LastUsed.
    for key in ('Id', 'Os', 'Architecture', 'RootFS', 'Config'):
        require(before.get(key) == after.get(key), 'LOCAL_BASE_CHANGED')
    verify_base(after)


def run(args, cwd=None):
    return subprocess.check_output(args, cwd=cwd).decode().strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    parser.add_argument('--base-image', default='hobbytree/coach-gpu:readonly347-local')
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[2]
    require(not run(['git', 'status', '--porcelain'], repo), 'COMMIT_REVIEWED_SOURCES_FIRST')
    revision = run(['git', 'rev-parse', 'HEAD'], repo)
    recipe = dockerfile(args.base_image, revision)
    base = json.loads(run(['docker', 'image', 'inspect', args.base_image]))[0]
    verify_base(base)
    output = Path(args.output).resolve()
    # Output belongs outside the reviewed tree and never overwrites prior evidence.
    require(repo != output and repo not in output.parents, 'OUTPUT_OUTSIDE_REVIEWED_TREE')
    output.mkdir(parents=True, exist_ok=False)
    (output / 'Dockerfile').write_text(recipe, encoding='utf-8')
    (output / '.dockerignore').write_text('*\n', encoding='utf-8')
    tag = 'hobbytree/coach-gpu:c3-' + revision[:12]
    require(subprocess.run(['docker', 'image', 'inspect', tag], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL).returncode != 0, 'CANDIDATE_TAG_EXISTS')
    subprocess.run(['docker', 'build', '--network', 'none', '--pull=false',
                    '--provenance=false', '--sbom=false', '--platform', 'linux/amd64',
                    '-t', tag, str(output)], check=True)
    verify_base_unchanged(base, json.loads(run(['docker', 'image', 'inspect', args.base_image]))[0])
    info = json.loads(run(['docker', 'image', 'inspect', tag]))[0]
    proof = verify_candidate(base, info, revision)
    proof.update(candidateLocalTag=tag, sourceFileSha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    (output / 'candidate.json').write_text(json.dumps(proof, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(proof))


if __name__ == '__main__':
    main()
