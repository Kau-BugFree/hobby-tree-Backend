import copy
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import ecr_scan_read as reader
from contracts import REGISTRY


class ScanReadTests(unittest.TestCase):
    def setUp(self):
        now = datetime.now(timezone.utc)
        self.manifest = dict(version=1, id='test', service='coach', sourceSha='a'*40,
            image=REGISTRY+'/hobbytree/ai-coach@sha256:'+'b'*64,
            previousImage=REGISTRY+'/hobbytree/ai-coach@sha256:'+'c'*64,
            dataContract='d'*64, reviewedFindings=[], reviewExpiresAt=(now+timedelta(days=1)).isoformat())
        self.report = dict(registryId=REGISTRY.split('.')[0], repositoryName='hobbytree/ai-coach',
            imageId={'imageDigest': 'sha256:'+'b'*64}, imageScanStatus={'status':'COMPLETE'},
            imageScanFindings=dict(imageScanCompletedAt=now.isoformat(),
                vulnerabilitySourceUpdatedAt=now.isoformat(), findings=[], findingSeverityCounts={}))

    def invoke(self, report, root, code=0):
        reply = subprocess.CompletedProcess([], code, json.dumps(report, ensure_ascii=False).encode(), b'')
        with patch.object(reader, 'capture', return_value=reply):
            return reader.collect(self.manifest, 'synthetic', root)

    def test_utf8_real_child_and_scoped_environment(self):
        real_run = subprocess.run
        before = dict(os.environ)
        def child(argv, **kwargs):
            self.assertEqual(argv[1:3], ['ecr', 'describe-image-scan-findings'])
            self.assertIn('--no-paginate', argv)
            self.assertEqual(kwargs['env']['PYTHONIOENCODING'], 'utf-8')
            self.assertEqual(kwargs['env']['PYTHONUTF8'], '1')
            return real_run([sys.executable, '-c', "print('검사\\u00a0성공')"], **kwargs)
        with patch.object(reader.subprocess, 'run', side_effect=child):
            reply = reader.capture(self.manifest, 'synthetic')
        self.assertEqual(reply.returncode, 0)
        self.assertEqual(reply.stdout.decode('utf-8').strip(), '검사\u00a0성공')
        self.assertEqual(dict(os.environ), before)

    def test_nbsp_full_description_preserved_but_unreviewed_blocks(self):
        report = copy.deepcopy(self.report)
        report['imageScanFindings']['findings'] = [dict(name='CVE-test', severity='LOW',
            description='문자\u00a0보존', attributes=[{'key':'package_name','value':'test'},
                {'key':'package_version','value':'1'}])]
        report['imageScanFindings']['findingSeverityCounts'] = {'LOW': 1}
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)/'new'
            with self.assertRaisesRegex(ValueError, 'UNREVIEWED_FINDING'): self.invoke(report, out)
            self.assertIn('문자\u00a0보존', (out/'scan.json').read_text(encoding='utf-8'))
            self.assertFalse(json.loads((out/'result.json').read_text())['passed'])
            with self.assertRaises(FileExistsError): self.invoke(report, out)

    def test_incomplete_wrong_identity_pagination_stale_and_counts_block(self):
        variants = []
        for key, value in [('nextToken','more'), ('registryId','wrong')]:
            row = copy.deepcopy(self.report); row[key] = value; variants.append(row)
        row = copy.deepcopy(self.report); row['imageScanStatus']['status']='FAILED'; variants.append(row)
        row = copy.deepcopy(self.report); row['imageScanFindings']['findingSeverityCounts']={'HIGH':1}; variants.append(row)
        row = copy.deepcopy(self.report); row['imageScanFindings']['imageScanCompletedAt']='2000-01-01T00:00:00Z'; variants.append(row)
        with tempfile.TemporaryDirectory() as temp:
            for i, row in enumerate(variants):
                with self.subTest(i=i), self.assertRaises(ValueError):
                    self.invoke(row, Path(temp)/str(i))

    def test_success_and_failure_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            result = self.invoke(self.report, Path(temp)/'ok')
            self.assertTrue(result['passed'])
            self.assertLessEqual(datetime.fromisoformat(result['expiresAt']),
                                 datetime.now(timezone.utc)+timedelta(hours=24))
            with self.assertRaisesRegex(ValueError, 'AWS_READ_FAILED'):
                self.invoke(self.report, Path(temp)/'failed', code=1)
            out = Path(temp)/'invalid'
            with patch.object(reader, 'capture', return_value=subprocess.CompletedProcess([],0,b'\xff',b'')):
                with self.assertRaises(UnicodeDecodeError): reader.collect(self.manifest,'synthetic',out)
            self.assertEqual((out/'stdout.bin').read_bytes(), b'\xff')
            self.assertFalse(json.loads((out/'result.json').read_text())['passed'])


if __name__ == '__main__':
    unittest.main()
