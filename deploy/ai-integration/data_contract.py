"""Offline, image-bound item data compatibility evidence; never installs a policy."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent


def require(ok, code):
    if not ok:
        raise ValueError(code)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def review():
    spec = json.loads((ROOT / 'data-contract-review.json').read_text(encoding='utf8'))
    before, after = spec['previous']['files'], spec['candidate']['files']
    require(set(before) == set(after), 'DATA_SOURCE_SET_CHANGED')
    require(sorted(k for k in before if before[k] != after[k]) == sorted(spec['reviewedChanges']),
            'UNREVIEWED_DATA_SOURCE_CHANGE')
    require(spec['migrationRequired'] is False, 'MIGRATION_REQUIRES_SEPARATE_PLAN')
    # A future source-lock edit cannot silently reuse this review.
    lock = json.loads((ROOT / 'source-lock.json').read_text(encoding='utf8'))
    require(lock['revision'] == spec['candidate']['source'], 'DATA_SOURCE_REVISION_CHANGED')
    expected = {'/app/' + row['path']: row['sha256'] for row in lock['files']
                if not row['path'].startswith('tests/')}
    expected.update({'/integration/' + name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                     for name in ('entrypoint.py', 'import_export.py')})
    require(expected == after, 'DATA_REVIEW_SOURCE_DRIFT')
    return spec


def verify_observation(value, expected):
    require(set(value) == {'imageId', 'source', 'files'}, 'DATA_OBSERVATION_FIELDS')
    require(value['imageId'] in expected['imageIds'], 'DATA_IMAGE_MISMATCH')
    require(value['source'] == expected['source'], 'DATA_SOURCE_MISMATCH')
    require(value['files'] == expected['files'], 'DATA_FILES_MISMATCH')


def prepare(observations):
    spec = review()
    require(set(observations) == {'previous', 'candidate', 'providerStateRoundtrip'}, 'DATA_EVIDENCE_FIELDS')
    for role in ('previous', 'candidate'):
        verify_observation(observations[role], spec[role])
    require(observations['providerStateRoundtrip'] == {
        'sequence': ['previous', 'candidate', 'previous'], 'counts': [1, 2, 3],
        'integrity': ['ok', 'ok', 'ok'], 'circuits': [[2, 0, 0, 7]] * 3,
        'externalCalls': 0}, 'DATA_ROUNDTRIP_REQUIRED')
    contract = {'version': 1, 'reviewSha256': fingerprint(spec),
                'reviewDocumentSha256': hashlib.sha256(
                    (ROOT / 'DATA-CONTRACT.md').read_text(encoding='utf8').encode('utf8')).hexdigest(),
                'previousImage': spec['previous']['image'], 'candidateImage': spec['candidate']['image'],
                'databaseImage': spec['databaseImage'], 'migrationRequired': False,
                'preservation': spec['preservation']}
    return {'contract': contract, 'dataContract': fingerprint(contract), 'evidence': observations,
            'deploymentApproved': False}


def verify_artifact(artifact):
    require(artifact == prepare(artifact['evidence']), 'DATA_ARTIFACT_MISMATCH')
    return artifact['dataContract']


def verify_policy(policy, artifact):
    """Must run before publication/pull, backup, stopping services or writing policy."""
    expected = verify_artifact(artifact)
    actual = policy['services']['item-api'].get('dataContract')
    require(isinstance(actual, str) and re.fullmatch('[0-9a-f]{64}', actual) is not None,
            'ITEM_DATA_CONTRACT_UNSET')
    require(actual == expected, 'ITEM_DATA_CONTRACT_MISMATCH')


def candidate_policy(policy, artifact):
    """Explicit proposal only; preserve every unrelated setting and enabled state."""
    expected = verify_artifact(artifact)
    current = policy['services']['item-api'].get('dataContract')
    require(current in (None, expected), 'EXISTING_DATA_CONTRACT_REVIEW_REQUIRED')
    result = copy.deepcopy(policy)
    result['services']['item-api']['dataContract'] = expected
    verify_policy(result, artifact)
    return result


def candidate_policy_transition(policy, artifact):
    """Review one existing non-null contract before proposing a new one.

    This is an offline proposal, not permission to switch images or write policy.
    """
    expected = verify_artifact(artifact)
    transition = json.loads((ROOT / 'data-contract-transition-review.json').read_text(encoding='utf8'))
    spec = review()
    require(set(transition) == {'previousDataContract', 'candidateDataContract',
                               'previousSource', 'candidateSource', 'previousImage',
                               'candidateImage', 'databaseImage'}, 'DATA_TRANSITION_FIELDS')
    require(transition['candidateDataContract'] == expected
            and transition['previousSource'] == spec['previous']['source']
            and transition['candidateSource'] == spec['candidate']['source']
            and transition['previousImage'] == spec['previous']['image']
            and transition['candidateImage'] == spec['candidate']['image']
            and transition['databaseImage'] == spec['databaseImage'],
            'DATA_TRANSITION_REVIEW_DRIFT')
    require(isinstance(policy, dict) and isinstance(policy.get('services'), dict)
            and isinstance(policy['services'].get('item-api'), dict),
            'ITEM_POLICY_REQUIRED')
    require(policy['services']['item-api'].get('dataContract')
            == transition['previousDataContract'], 'PREVIOUS_DATA_CONTRACT_DRIFT')
    result = copy.deepcopy(policy)
    result['services']['item-api']['dataContract'] = expected
    verify_policy(result, artifact)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('evidence', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    try:
        value = prepare(json.loads(args.evidence.read_text(encoding='utf8')))
        with args.output.open('x', encoding='utf8') as f:
            json.dump(value, f, indent=2)
        print(json.dumps({'status': 'DATA_CONTRACT_CANDIDATE', 'dataContract': value['dataContract'],
                          'deploymentApproved': False}))
    except (ValueError, KeyError, TypeError, OSError):
        raise SystemExit('DATA_CONTRACT_PREPARATION_FAILED') from None
