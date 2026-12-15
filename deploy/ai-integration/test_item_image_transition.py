"""Synthetic metadata only. No registry, Docker or provider required."""
import copy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import item_image_transition as t
from test_collection import fixture

NOW = datetime(2026, 12, 15, 1, tzinfo=timezone.utc)
SHA = 'sha256:'
PREFIX = t.contracts.REGISTRY + '/hobbytree/ai-items@'


def sample(bundle, config, state):
    baseline = t.read(t.ROOT / 'data-contract-transition-review.json')
    old = PREFIX + t.read(t.ROOT / 'ecr-security-review.json')['roleReviews']['api']['manifestDigest']
    image = bundle['ociIdentity']['manifestDigest']
    for role in t.ROLES:
        config['services'][role]['image'] = old
    config['services']['catalog-db']['image'] = baseline['databaseImage']
    candidate = copy.deepcopy(config)
    for role in t.ROLES:
        candidate['services'][role]['image'] = PREFIX + image
    runtime = {'item-api': '1'*64, 'item-worker': '2'*64}
    manifest = dict(version=1, id='test', service='item-api', previousImage=old, image=PREFIX+image,
                    sourceSha=bundle['aiSource'], dataContract=t.compatibility(bundle),
                    reviewedFindings=[], reviewExpiresAt=(NOW+timedelta(hours=1)).isoformat())
    stamp = NOW.isoformat()
    ecr = dict(registryId=t.contracts.REGISTRY.split('.')[0], repositoryName='hobbytree/ai-items',
               imageId=dict(imageDigest=image), imageScanStatus=dict(status='COMPLETE'),
               imageScanFindings=dict(imageScanCompletedAt=stamp, vulnerabilitySourceUpdatedAt=stamp,
                                      findings=[], findingSeverityCounts={}))
    trivy = dict(Trivy=dict(Version='0.77.0'), CreatedAt=stamp, SchemaVersion=2,
                 ArtifactType='container_image', Metadata=dict(ImageID=bundle['imageId'],
                 OS=dict(Family='debian', Name='13.1'), DiffIDs=['test']),
                 Results=[{'Class':'os-pkgs','Type':'debian'}, {'Class':'lang-pkgs','Type':'python-pkg'}])
    meta = dict(Version=2, UpdatedAt=stamp, DownloadedAt=stamp, NextUpdate=manifest['reviewExpiresAt'])
    before = t.contracts.compose_contract(config, 'item-api')
    policy = {'services': {'item-api': dict(initialImage=old, dataContract=baseline['candidateDataContract'],
                                           composeContract=before, runtimeContract=runtime['item-api'])}}
    review = dict(policyHash=t.fingerprint(policy), recordsHash=t.fingerprint([]),
                  manifest=manifest, runtime=runtime, stateDir=state, composeBefore=before,
                  composeAfter=t.contracts.compose_contract(candidate, 'item-api'),
                  renderedBefore=t.fingerprint(config), bundleHash=t.fingerprint(bundle),
                  trivyHash=t.fingerprint(trivy), metadataHash=t.fingerprint(meta))
    return dict(bundle=bundle, compose=config, renderedCandidate=candidate, records=[], policy=policy,
                observedRuntime=runtime.copy(), stagedRuntime=runtime.copy(), review=review,
                ecr=ecr, trivy=trivy, metadata=meta)


def synthetic():
    old = t.data_contract.review()['candidate']
    lock, _ = t.reviewed_files()
    files = old['files'].copy()
    files['/app/item_recommender/matching.py'] = t.digest((t.ROOT/'matching/matching_fix.py').read_bytes())
    prev = dict(imageId=old['imageIds'][0], source=old['source'], files=old['files'])
    image = SHA+'a'*64
    new = dict(imageId=image, source=lock['revision'], files=files)
    identity = dict(dockerId=image, dockerIdKind='index', manifestDigest=SHA+'b'*64,
                    descriptorChain=[image, SHA+'b'*64], layerCount=2, uncompressedLayersVerified=2)
    return dict(imageId=image, aiSource=new['source'], backendCandidate='c'*40, ociIdentity=identity,
                localObservations=dict(previous=prev, candidate=new),
                additionalProvenanceSha256=t.digest(t.provenance(lock)), localSourceMigrationRequired=False,
                externalProviderCalls=0, providerStateRoundtrip=[
                    dict(role=role, count=i, integrity='ok', circuit=[2,0.0,0.0,7])
                    for i,role in enumerate(('previous','candidate','previous'),1)])


class Transition(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        _, state, config = fixture(self.root)
        self.inputs = sample(synthetic(), config, state)

    def test_pair_and_rollback(self):
        original = copy.deepcopy(self.inputs)
        review = original['review']
        result = t.plan(self.inputs, t.fingerprint(review), NOW)
        self.assertEqual(self.inputs, original)
        self.assertFalse(result['deploymentApproved'])
        for key, field in [('candidateOverlay','image'), ('rollbackOverlay','previousImage')]:
            self.assertEqual(result[key], {'services': {
                name: {'image': review['manifest'][field]} for name in ('item-api','item-worker')}})
        self.assertNotEqual(result['composeBefore'], result['composeAfter'])

    def test_reject_drift(self):
        cases = [
            ('records',[{'stage':'completed'}]),
            ('compose.services.item-worker.environment.ADPICK_RATE_LIMIT_PER_MINUTE','6'),
            ('compose.services.item-worker.image', PREFIX+SHA+'e'*64),
            ('policy.services.item-api.initialImage', PREFIX+SHA+'e'*64),
            ('policy.services.item-api.dataContract','e'*64),
            ('renderedCandidate.services.item-worker.environment.ADPICK_FILTERING_APPROVED','false'),
            ('renderedCandidate.services.item-worker.networks',{'catalog':None}),
            ('renderedCandidate.services.item-worker.volumes',[]),
            ('renderedCandidate.services.item-sync.image',PREFIX+SHA+'a'*64),
            ('renderedCandidate.services.catalog-db.image',PREFIX+SHA+'a'*64),
            ('renderedCandidate.services.item-api.image',PREFIX+SHA+'a'*64),
            ('renderedCandidate.services.item-worker.image',PREFIX+SHA+'a'*64),
            ('stagedRuntime.item-worker','d'*64), ('observedRuntime.item-api','d'*64),
            ('review.manifest.image', PREFIX+'latest'), ('review.manifest.service','coach'),
            ('review.manifest.sourceSha','d'*40), ('review.manifest.dataContract','e'*64),
            ('review.composeAfter','d'*64), ('review.stateDir','/other'),
            ('bundle.ociIdentity.manifestDigest',SHA+'c'*64),
            ('bundle.providerStateRoundtrip',[]), ('bundle.externalProviderCalls',1),
            ('bundle.localSourceMigrationRequired',True), ('bundle.localObservations.candidate.files',{}),
            ('bundle.additionalProvenanceSha256','e'*64), ('bundle.ociIdentity.uncompressedLayersVerified',1),
            ('ecr.imageId.imageDigest',SHA+'c'*64), ('ecr.imageScanStatus.status','PENDING'),
            ('ecr.imageScanFindings.findingSeverityCounts',{'HIGH':1}),
            ('ecr.nextToken','pending'), ('review.manifest.reviewExpiresAt',NOW.isoformat()),
            ('metadata.NextUpdate','2026-12-01T00:00:00Z'), ('trivy.Metadata.ImageID',SHA+'d'*64)]
        for path, value in cases:
            with self.subTest(path=path):
                x = copy.deepcopy(self.inputs)
                obj = x
                *keys, last = path.split('.')
                for key in keys:
                    obj = obj[key]
                obj[last] = value
                for k in ('bundle','trivy','metadata'):
                    x['review'][k+'Hash'] = t.fingerprint(x[k])
                with self.assertRaises((AssertionError,ValueError)):
                    t.plan(x, t.fingerprint(x['review']), NOW)

    def test_ledger_release_id_reuse(self):
        x = self.inputs
        x['records'] = [{'stage': 'failed', 'id': 'test', 'createdNs': 1}]
        x['review']['recordsHash'] = t.fingerprint(x['records'])
        with self.assertRaisesRegex(ValueError, 'REUSED_RELEASE_ID'):
            t.plan(x, t.fingerprint(x['review']), NOW)

    def test_wrong_pin_and_missing_scan(self):
        with self.assertRaises(ValueError):
            t.plan(self.inputs, '0'*64, NOW)
        del self.inputs['ecr']
        with self.assertRaises(KeyError):
            t.plan(self.inputs, t.fingerprint(self.inputs['review']), NOW)

    def test_duplicate_keys_and_no_overwrite(self):
        src, dst = self.root/'input', self.root/'output'
        src.write_text('{"a":1,"a":2}')
        with self.assertRaises(ValueError):
            t.read(src)
        src.write_text(json.dumps(self.inputs))
        dst.write_text('keep')
        with patch('sys.argv',['tool',str(src),str(dst),'--review-sha256','0'*64]), patch.object(t,'plan',return_value={}):
            with self.assertRaises(SystemExit):
                t.main()
        self.assertEqual(dst.read_text(), 'keep')
