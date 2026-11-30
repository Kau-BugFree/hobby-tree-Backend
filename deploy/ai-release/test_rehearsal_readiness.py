import copy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from contracts import REGISTRY
import rehearsal_readiness as r


class ReadinessTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.host = dict(observedAt=self.now.isoformat(), observation=dict(readOnly=True, paidCalls=0,
            hostEnabled=False, protectedFilesUnchanged=True, installedRunnerPinned=True,
            releaseJournalCount=0, releaseLockExists=False, trialRootExists=False, freeBytes=5*1024**3,
            containers={name: dict(running=True, health='healthy', sameAsBaseline=True,
                runtimeContractMatches=True, composeContractMatches=True)
                for name in ('coach', 'recommender', 'item-api', 'catalog-db')}))
        self.evidence = {}
        for variant, digest in r.IMAGES.items():
            manifest = dict(version=1,id='fixture-'+variant,service='coach',sourceSha=r.SOURCE,
                image=REGISTRY+'/hobbytree/ai-coach@sha256:'+digest,
                previousImage=REGISTRY+'/hobbytree/ai-coach@sha256:'+'a'*64,
                dataContract='b'*64,reviewedFindings=copy.deepcopy(r.REVIEW),
                reviewExpiresAt=(self.now+timedelta(days=1)).isoformat())
            scan = dict(registryId=REGISTRY.split('.')[0], repositoryName='hobbytree/ai-coach',
                imageId={'imageDigest':'sha256:'+digest},imageScanStatus={'status':'COMPLETE'},
                imageScanFindings=dict(imageScanCompletedAt=self.now.isoformat(),
                    vulnerabilitySourceUpdatedAt=self.now.isoformat(),findingSeverityCounts={},findings=[]))
            self.evidence[variant] = (manifest, scan)

    def assess(self, minutes=90):
        return r.assess(self.host,self.evidence,minutes,now=self.now)

    def test_valid_inputs_are_not_approval_and_missing_setup_is_not_created(self):
        result=self.assess()
        self.assertEqual(result['status'],'CAPTURED_INPUTS_VALID')
        self.assertEqual(result['pendingApprovedSetup'],['releaseLockExists','trialRootExists'])
        self.assertFalse(result['hostExecutionApproved'])
        self.assertFalse(result['productionActivationApproved'])
        self.assertTrue(result['liveStateRecheckRequired'])

    def test_actual_item_drift_cannot_be_overridden_by_good_scans(self):
        item=self.host['observation']['containers']['item-api']
        item.update(sameAsBaseline=False,runtimeContractMatches=False)
        result=self.assess()
        self.assertEqual(result['status'],'BLOCKED')
        self.assertIn('item-api:runtimeContractMatches',result['blockingReasons'])
        self.assertIn('item-api:BASELINE_CHANGED',result['blockingReasons'])

    def test_scan_must_survive_the_whole_window_with_strict_boundary(self):
        for variant in r.IMAGES:
            self.evidence[variant][1]['imageScanFindings']['imageScanCompletedAt']=(self.now-timedelta(hours=22,minutes=30)).isoformat()
        result=self.assess()
        self.assertEqual(len([x for x in result['blockingReasons'] if 'SCAN_EXPIRES' in x]),3)
        self.assertEqual(self.assess(minutes=89)['status'],'CAPTURED_INPUTS_VALID')

    def test_supplier_timestamp_and_review_expiry_can_end_window_first(self):
        self.evidence['new'][1]['imageScanFindings']['vulnerabilitySourceUpdatedAt']=(self.now-timedelta(hours=23)).isoformat()
        self.evidence['bad'][0]['reviewExpiresAt']=(self.now+timedelta(minutes=5)).isoformat()
        self.assertIn('new:SCAN_EXPIRES_DURING_WINDOW',self.assess()['blockingReasons'])
        self.assertIn('bad:SCAN_EXPIRES_DURING_WINDOW',self.assess()['blockingReasons'])

    def test_incomplete_pagination_counts_and_unreviewed_rejected(self):
        for kind in ('status','page','counts','new-cve'):
            with self.subTest(kind=kind):
                evidence=copy.deepcopy(self.evidence)
                scan=evidence['old'][1]
                if kind=='status':scan['imageScanStatus']['status']='PENDING'
                if kind=='page':scan['nextToken']='more'
                if kind=='counts':scan['imageScanFindings']['findingSeverityCounts']={'HIGH':1}
                if kind=='new-cve':
                    scan['imageScanFindings'].update(findingSeverityCounts={'LOW':1},findings=[dict(name='CVE-synthetic',severity='LOW',attributes=[dict(key='package_name',value='x'),dict(key='package_version',value='1')])])
                with self.assertRaises(ValueError):r.assess(self.host,evidence,now=self.now)

    def test_changed_digest_source_review_or_missing_service_rejected(self):
        for kind in ('digest','source','review','service'):
            with self.subTest(kind=kind):
                host,evidence=copy.deepcopy(self.host),copy.deepcopy(self.evidence)
                if kind=='digest':evidence['old'][0]['image']=evidence['new'][0]['image']
                if kind=='source':evidence['old'][0]['sourceSha']='a'*40
                if kind=='review':evidence['old'][0]['reviewedFindings'].append(['CVE-new','x','1','LOW'])
                if kind=='service':del host['observation']['containers']['item-api']
                with self.assertRaises(ValueError):r.assess(host,evidence,now=self.now)

    def test_host_age_future_and_other_guards(self):
        for age in (timedelta(minutes=11),timedelta(seconds=-1)):
            self.host['observedAt']=(self.now-age).isoformat()
            self.assertIn('HOST_OBSERVATION_STALE',self.assess()['blockingReasons'])
        self.host['observedAt']=self.now.isoformat()
        self.host['observation'].update(hostEnabled=True,protectedFilesUnchanged=False,releaseJournalCount=1,freeBytes=0)
        self.host['observation']['containers']['coach']['health']='unhealthy'
        self.assertEqual(self.assess()['status'],'BLOCKED')
        for minutes in (True,0,181):
            with self.assertRaises(ValueError):self.assess(minutes)
        self.host['observedAt']='2026-11-30T00:00:00'
        with self.assertRaises(ValueError):self.assess()

    def test_cli_real_files_preserves_prior_output_and_input_hashes(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); host=root/'host.json';host.write_text(json.dumps(self.host))
            for v,(m,s) in self.evidence.items():
                (root/(v+'-scan-review.json')).write_text(json.dumps(m))
                (root/(v+'-scan-readonly')).mkdir()
                (root/(v+'-scan-readonly')/'scan.json').write_text(json.dumps(s))
            output=root/'result'
            result=r.collect(host,root,root,output)
            self.assertEqual(len(result['inputSha256']),7)
            original=(output/'readiness.json').read_bytes()
            with self.assertRaises(FileExistsError):r.collect(host,root,root,output)
            self.assertEqual((output/'readiness.json').read_bytes(),original)
            host.write_text('{"secret":"must-not-echo", "secret":"second"}')
            with self.assertRaises(ValueError):r.collect(host,root,root,root/'bad')
            raw=(root/'bad/readiness.json').read_text()
            self.assertNotIn('must-not-echo',raw)
            self.assertIn('INVALID_INPUT',raw)

    def test_real_cli_does_not_echo_malformed_timestamp(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            host=copy.deepcopy(self.host)
            host['observedAt']='synthetic-private-value-must-not-echo'
            (root/'host.json').write_text(json.dumps(host))
            for v,(m,s) in self.evidence.items():
                (root/(v+'-scan-review.json')).write_text(json.dumps(m))
                (root/(v+'-scan-readonly')).mkdir()
                (root/(v+'-scan-readonly')/'scan.json').write_text(json.dumps(s))
            p=subprocess.run([sys.executable,str(Path(r.__file__)),
                '--host-report',str(root/'host.json'),'--review-root',str(root),
                '--scan-root',str(root),'--output',str(root/'out')],capture_output=True)
            self.assertEqual(p.returncode,1)
            self.assertEqual(p.stdout+p.stderr,b'')
            self.assertEqual(json.loads((root/'out/readiness.json').read_text())['status'],'INVALID_INPUT')


if __name__=='__main__':unittest.main()
