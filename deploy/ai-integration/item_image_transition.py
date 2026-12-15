"""Offline, non-installable API + worker transition and rollback planner."""
import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import data_contract
from check_scan_freshness import validate as fresh
from check_vulnerabilities import validate as scan
from matching.prepare_matching_source import provenance, reviewed_files
from prepare_collection import contracts, safe_path
from verify_compose import verify

ROOT = Path(__file__).resolve().parent
ROLES = ('item-api', 'item-worker')
require = contracts.require
fingerprint = contracts.fingerprint


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), 'DUPLICATE_KEY')
    return obj


def read(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique, parse_constant=reject_number)


def reject_number(_):
    raise ValueError('NONFINITE_NUMBER')


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def compatibility(bundle):
    """Derive a new contract from the locked files, never from a supplied pass flag."""
    old = data_contract.review()['candidate']
    lock, files = reviewed_files()
    expected = {'/app/' + path: value for path, value in files.items()
                if not path.startswith('tests/')}
    expected.update({path: value for path, value in old['files'].items()
                     if path.startswith('/integration/')})
    changed = '/app/item_recommender/matching.py'
    expected[changed] = digest((ROOT / 'matching/matching_fix.py').read_bytes())
    require(set(old['files']) == set(expected) and
            [k for k in expected if old['files'][k] != expected[k]] == [changed],
            'UNREVIEWED_FILE_CHANGE')
    previous, candidate = (bundle['localObservations'][key] for key in ('previous', 'candidate'))
    data_contract.verify_observation(previous, old)
    image_id = bundle['imageId']
    require(isinstance(image_id, str) and image_id.startswith('sha256:')
            and contracts.full_sha(image_id[7:]) and image_id not in old['imageIds'], 'IMAGE_ID')
    data_contract.verify_observation(candidate, {
        'source': lock['revision'], 'imageIds': [image_id], 'files': expected})
    require(bundle['aiSource'] == lock['revision'] and contracts.full_sha(bundle['backendCandidate'], 40)
            and bundle['additionalProvenanceSha256'] == digest(provenance(lock)), 'SOURCE_DRIFT')
    require(bundle['localSourceMigrationRequired'] is False and type(bundle['externalProviderCalls']) is int
            and bundle['externalProviderCalls'] == 0, 'UNSAFE_BUNDLE')
    sequence = [{'role': role, 'count': i, 'integrity': 'ok', 'circuit': [2, 0.0, 0.0, 7]}
                for i, role in enumerate(('previous', 'candidate', 'previous'), 1)]
    require(fingerprint(bundle['providerStateRoundtrip']) == fingerprint(sequence), 'STATE_DRIFT')
    return fingerprint({'version': 1, 'backend': bundle['backendCandidate'],
                        'observations': bundle['localObservations'], 'roundtrip': sequence,
                        'provenance': bundle['additionalProvenanceSha256']})


def overlay(image):
    return {'services': {role: {'image': image} for role in ROLES}}


def transform(config, previous, candidate, state):
    """Never normalize the legacy 6 rpm configuration or rewrite any other field."""
    safe_path(state)
    verify(config, collection=True, provider_state_dir=state)
    result = copy.deepcopy(config)
    for role in ROLES:
        require(config['services'][role]['image'] == previous, 'IMAGE_PAIR_DRIFT')
        result['services'][role]['image'] = candidate
    verify(result, collection=True, provider_state_dir=state)
    return result


def plan(inputs, review_sha256, now=None):
    now = now or datetime.now(timezone.utc)
    review = inputs['review']
    require(fingerprint(review) == review_sha256, 'REVIEW_PIN')
    manifest = contracts.validate_manifest(review['manifest'])
    require(manifest['service'] == 'item-api' and type(manifest['version']) is int, 'SERVICE')
    old, new = manifest['previousImage'], manifest['image']
    baseline = read(ROOT / 'data-contract-transition-review.json')
    former = read(ROOT / 'ecr-security-review.json')['roleReviews']['api']
    require(old.split('@')[1] == former['manifestDigest'], 'PREVIOUS_MANIFEST')
    config = inputs['compose']
    policy = inputs['policy']
    require(config['name'] == 'hobbytree-items'
            and config['services']['catalog-db']['image'] == baseline['databaseImage'], 'DB_OR_PROJECT')
    require(fingerprint(policy) == review['policyHash'] and
            fingerprint(inputs['records']) == review['recordsHash'], 'LEDGER_PIN')
    require(contracts.approved_images(policy, inputs['records'])['item-api'] == old, 'LEDGER_DRIFT')
    require(all(record['id'] != manifest['id'] for record in inputs['records']), 'REUSED_RELEASE_ID')
    current = policy['services']['item-api']
    require(current['dataContract'] == baseline['candidateDataContract'], 'OLD_DATA_CONTRACT')
    before = contracts.compose_contract(config, 'item-api')
    require(before == current['composeContract'] == review['composeBefore'], 'COMPOSE_DRIFT')
    require(fingerprint(config) == review['renderedBefore'], 'RENDER_DRIFT')
    runtime = review['runtime']
    require(set(runtime) == set(ROLES) and all(contracts.full_sha(v) for v in runtime.values())
            and runtime['item-api'] == current['runtimeContract']
            and runtime == inputs['observedRuntime'] == inputs['stagedRuntime'], 'RUNTIME_DRIFT')
    bundle = inputs['bundle']
    identity = bundle['ociIdentity']
    require(fingerprint(bundle) == review['bundleHash']
            and identity['dockerId'] == bundle['imageId']
            and identity['manifestDigest'] == new.split('@')[1]
            and identity['dockerIdKind'] == 'index'
            and identity['descriptorChain'] == [bundle['imageId'], identity['manifestDigest']]
            and type(identity['layerCount']) is int and identity['layerCount'] > 0
            and identity['uncompressedLayersVerified'] == identity['layerCount'], 'OCI_BINDING')
    require(manifest['dataContract'] == compatibility(bundle)
            and manifest['sourceSha'] == bundle['aiSource'], 'NEW_DATA_CONTRACT')
    require(fingerprint(inputs['trivy']) == review['trivyHash']
            and fingerprint(inputs['metadata']) == review['metadataHash'], 'SCAN_PIN')
    fresh(inputs['trivy'], inputs['metadata'], now)
    scan(inputs['trivy'], read(ROOT / 'security-review.json'), 'matching',
         bundle['imageId'], now.astimezone(timezone.utc).date())
    contracts.scan_gate(manifest, inputs['ecr'], now)
    after = transform(config, old, new, review['stateDir'])
    candidate_contract = contracts.compose_contract(after, 'item-api')
    require(candidate_contract == review['composeAfter'] != before, 'NEW_COMPOSE_CONTRACT')
    require(fingerprint(after) == fingerprint(inputs['renderedCandidate']), 'CANDIDATE_DRIFT')
    rollback = transform(after, new, old, review['stateDir'])
    require(fingerprint(rollback) == fingerprint(config), 'ROLLBACK_DRIFT')
    return {'status': 'REVIEW_ONLY', 'deploymentApproved': False, 'reviewSha256': review_sha256,
            'candidateOverlay': overlay(new), 'rollbackOverlay': overlay(old),
            'composeBefore': before, 'composeAfter': candidate_contract,
            'dataBefore': current['dataContract'], 'dataAfter': manifest['dataContract'],
            'runtime': runtime, 'backendCandidate': bundle['backendCandidate']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--review-sha256', required=True)
    args = parser.parse_args()
    try:
        result = plan(read(args.input), args.review_sha256)
        with args.output.open('x', encoding='utf8') as stream:
            json.dump(result, stream, indent=2, sort_keys=True)
    except (AssertionError, ValueError, KeyError, TypeError, AttributeError, OSError,
            OverflowError, RecursionError):
        raise SystemExit('ITEM_TRANSITION_REJECTED') from None


if __name__ == '__main__':
    main()
