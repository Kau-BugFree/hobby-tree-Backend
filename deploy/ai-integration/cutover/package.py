"""Build a source-pinned item cutover package; never install or contact AWS."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
# Source tree keeps cutover/ under ai-integration; the handoff is flattened.
INTEGRATION = HERE if (HERE / 'data_contract.py').is_file() else HERE.parent
AI_RELEASE = HERE if (HERE / 'contracts.py').is_file() else INTEGRATION.parent / 'ai-release'
sys.path.insert(0, str(INTEGRATION))
from data_contract import verify_artifact  # noqa: E402

FILES = {
    'package.py': HERE / 'package.py',
    'preflight.py': HERE / 'preflight.py',
    'install.py': HERE / 'install.py',
    'cutover_contracts.py': INTEGRATION / 'cutover_contracts.py',
    'contracts.py': AI_RELEASE / 'contracts.py',
    'runner.py': AI_RELEASE / 'runner.py',
    'verify_compose.py': INTEGRATION / 'verify_compose.py',
    'check_ecr_scan.py': INTEGRATION / 'check_ecr_scan.py',
    'ecr-security-review.json': INTEGRATION / 'ecr-security-review.json',
    'data_contract.py': INTEGRATION / 'data_contract.py',
    'check_data_contract.py': INTEGRATION / 'check_data_contract.py',
    'data-contract-review.json': INTEGRATION / 'data-contract-review.json',
    'data-contract-transition-review.json': INTEGRATION / 'data-contract-transition-review.json',
    'DATA-CONTRACT.md': INTEGRATION / 'DATA-CONTRACT.md',
    'source-lock.json': INTEGRATION / 'source-lock.json',
    'entrypoint.py': INTEGRATION / 'entrypoint.py',
    'import_export.py': INTEGRATION / 'import_export.py',
    'install_safety.py': INTEGRATION / 'install_safety.py',
}
PLAN_FIELDS = {
    'status', 'work', 'instance', 'project', 'compose', 'composeSha256',
    'policy', 'policySha256', 'previousImage', 'candidateImage',
    'candidateSource', 'reviewExpiresExclusive', 'composeContractBefore',
    'composeContractCandidate', 'workerRuntimeBefore', 'workerRuntimeCandidate',
}
HEX64 = re.compile(r'[0-9a-f]{64}\Z')


def require(ok, code):
    if not ok:
        raise ValueError(code)


def validate_plan(plan, artifact):
    transition = json.loads(FILES['data-contract-transition-review.json'].read_text(encoding='utf8'))
    review = json.loads(FILES['ecr-security-review.json'].read_text(encoding='utf8'))
    require(set(plan) == PLAN_FIELDS, 'CUTOVER_PLAN_FIELDS')
    require(plan['status'] == 'PREPARED_NOT_INSTALLED'
            and plan['instance'] == 'i-0a85aa3be9f46205b'
            and plan['project'] == 'hobbytree-items', 'CUTOVER_SCOPE')
    require(re.fullmatch(r'/var/lib/hobbytree-ai-release/item446-[a-z0-9-]+', plan['work'])
            and plan['policy'] == '/etc/hobbytree/ai-release.json'
            and plan['compose'] == '/opt/hobbytree-ai/items-reviewed-e5afb61/compose.json',
            'CUTOVER_HOST_PATH')
    for name in ('composeSha256', 'policySha256', 'composeContractBefore',
                 'composeContractCandidate', 'workerRuntimeBefore', 'workerRuntimeCandidate'):
        require(isinstance(plan[name], str) and HEX64.fullmatch(plan[name]), 'CUTOVER_HASH')
    require(plan['composeContractBefore'] != plan['composeContractCandidate']
            and plan['workerRuntimeBefore'] != plan['workerRuntimeCandidate'],
            'CUTOVER_CHANGE_REQUIRED')
    require(verify_artifact(artifact) == transition['candidateDataContract'],
            'CUTOVER_DATA_CONTRACT')
    require(plan['previousImage'] == transition['previousImage']
            and plan['candidateImage'].endswith('@' + review['roleReviews']['api']['manifestDigest'])
            and plan['candidateImage'].split('@')[0] == transition['candidateImage'].split('@')[0]
            and plan['candidateSource'] == transition['candidateSource']
            and plan['reviewExpiresExclusive'] == review['roleReviews']['api']['expiresAt'],
            'CUTOVER_IMAGE_OR_REVIEW_DRIFT')
    return plan


def prepare(plan, artifact, destination):
    validate_plan(plan, artifact)
    destination = Path(destination)
    destination.mkdir(mode=0o700, parents=False, exist_ok=False)
    file_hashes = {}
    for name, source in FILES.items():
        data = source.read_bytes()
        if name.endswith('.py'):
            ast.parse(data.decode('utf8'), filename=name)
        with (destination / name).open('xb') as stream:
            stream.write(data)
        file_hashes[name] = hashlib.sha256(data).hexdigest()
    for name, value in (('install-scope.json', plan), ('compatibility.json', artifact)):
        data = json.dumps(value, sort_keys=True, separators=(',', ':')).encode()
        with (destination / name).open('xb') as stream:
            stream.write(data)
        file_hashes[name] = hashlib.sha256(data).hexdigest()
    receipt = {'status': 'PACKAGE_PREPARED_NOT_INSTALLED', 'files': file_hashes,
               'dataContract': artifact['dataContract'], 'operationalChangesPerformed': False,
               'paidCalls': 0}
    with (destination / 'receipt.json').open('x', encoding='utf8') as stream:
        json.dump(receipt, stream, indent=2)
    return receipt


def verify_package(directory):
    """Reject a partial or modified handoff before Docker or service work."""
    directory = Path(directory)
    receipt = json.loads((directory / 'receipt.json').read_text(encoding='utf8'))
    require(receipt['status'] == 'PACKAGE_PREPARED_NOT_INSTALLED'
            and receipt['operationalChangesPerformed'] is False
            and receipt['paidCalls'] == 0, 'CUTOVER_RECEIPT_STATUS')
    children = list(directory.iterdir())
    cache = directory / '__pycache__'
    require(not cache.exists() or (cache.is_dir() and not cache.is_symlink()),
            'CUTOVER_PACKAGE_CACHE')
    require(set(receipt['files']) == set(FILES) | {'install-scope.json', 'compatibility.json'}
            and {path.name for path in children if path != cache}
            == set(receipt['files']) | {'receipt.json'},
            'CUTOVER_PACKAGE_FILES')
    for name, expected in receipt['files'].items():
        path = directory / name
        require(path.is_file() and not path.is_symlink()
                and hashlib.sha256(path.read_bytes()).hexdigest() == expected,
                'CUTOVER_PACKAGE_DRIFT')
    plan = json.loads((directory / 'install-scope.json').read_text(encoding='utf8'))
    artifact = json.loads((directory / 'compatibility.json').read_text(encoding='utf8'))
    validate_plan(plan, artifact)
    require(receipt['dataContract'] == artifact['dataContract'], 'CUTOVER_RECEIPT_CONTRACT')
    return plan


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--plan', required=True, type=Path)
    parser.add_argument('--artifact', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    try:
        receipt = prepare(json.loads(args.plan.read_text(encoding='utf8')),
                          json.loads(args.artifact.read_text(encoding='utf8')), args.output)
        print(json.dumps({'status': receipt['status'], 'files': len(receipt['files']),
                          'operationalChangesPerformed': False, 'paidCalls': 0}))
    except (ValueError, KeyError, TypeError, OSError, SyntaxError):
        raise SystemExit('CUTOVER_PACKAGE_REJECTED') from None
