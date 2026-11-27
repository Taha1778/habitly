"""Isolated HTTP record/import checks, with optional real Antigravity OCR.
Run .inbody-venv/bin/python checks/test_inbody_backend.py --real-ocr
Every record is synthetic and the live state directories are never used.
"""
import concurrent.futures
import contextlib
import http.client
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TEST_STATE = tempfile.TemporaryDirectory(prefix='habitly-inbody-checks-')
os.environ['INBODY_STATE_DIR'] = TEST_STATE.name
os.environ['HABITLY_STATE_DIR'] = TEST_STATE.name
import inbody_store as store
import inbody_worker as worker
import server
from PIL import Image, ImageDraw, ImageFont

FIXTURES = ROOT / 'checks' / 'fixtures'
FIXTURES.mkdir(exist_ok=True)

def make_report(name, lines):
    image = Image.new('RGB', (1500, 1500), 'white')
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 36)
    y = 70
    for line in lines:
        draw.text((70, y), line, fill='black', font=font)
        y += 75
    path = FIXTURES / name
    image.save(path)
    return path

VALID_REPORT = make_report('synthetic-inbody-report.png', [
    'FICTIONAL TEST REPORT - NOT A REAL PERSON', 'InBody 270 - Body Composition Analysis',
    'Assessment date: 20 November 2026 10:30 (UTC+02:00)',
    'Weight: 72.4 kg', 'Skeletal Muscle Mass: 31.2 kg',
    'Percent Body Fat: 22.5 %', 'Body Fat Mass: 16.3 kg',
    'BMI: 24.1 kg/m2', 'Total Body Water: 41.0 L',
    'Basal Metabolic Rate: 1580 kcal/day', 'Height: 173.0 cm',
    'InBody Score: 78 points', 'ECW/TBW: 0.380',
    'Body Composition History (OLD - DO NOT IMPORT):', '10 October 2026: Weight 99.0 kg'])
AMBIGUOUS_REPORT = make_report('synthetic-ambiguous-report.png', [
    'FICTIONAL TEST IMAGE - NOT A REAL REPORT', 'InBody test only',
    'Date: unreadable', 'Weight: [missing]', 'Muscle mass: [missing]',
    'There are no numerical measurements in this image.'])

HTTP = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
HTTP.generation = time.time_ns()
threading.Thread(target=HTTP.serve_forever, daemon=True).start()
PORT = HTTP.server_address[1]

def request(method, route='/api/inbody', data=None, *, raw=False, origin=True):
    body = data if raw else json.dumps(data).encode() if data is not None else None
    headers = {'Content-Type': 'application/octet-stream' if raw else 'application/json'}
    if origin:
        headers['Origin'] = f'http://127.0.0.1:{PORT}'
    connection = http.client.HTTPConnection('127.0.0.1', PORT, timeout=20)
    connection.request(method, route, body, headers)
    response = connection.getresponse()
    content = response.read()
    result = content if response.getheader('Content-Type', '').startswith(('image/', 'application/pdf')) else json.loads(content or '{}')
    status = response.status
    connection.close()
    return status, result


def entry(**values):
    return {'assessed_at': '2026-11-20T10:30:00+02:00', 'metrics': {'weight_kg': 72.4, 'body_fat_percent': 22.5}, **values}


class Isolated(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(dir=TEST_STATE.name)
        store.ROOT = Path(self.folder.name) / 'inbody'
        store.DB = store.ROOT / 'inbody.sqlite3'
    def tearDown(self):
        self.folder.cleanup()
    def add(self, **values):
        status, result = request('POST', data=entry(**values))
        self.assertEqual(status, 201, result)
        return result
    def upload(self, content=None):
        status, result = request('POST', '/api/inbody/import', content or VALID_REPORT.read_bytes(), raw=True)
        self.assertEqual(status, 202, result)
        return result
    def state(self, job_id):
        with store.connect() as db:
            return dict(db.execute('SELECT * FROM imports WHERE id=?', (job_id,)).fetchone())
    def set_status(self, job_id, status):
        with store.connect() as db:
            db.execute('UPDATE imports SET status=? WHERE id=?', (status, job_id))


class RecordChecks(Isolated):
    def test_record_01_create_list_units(self):
        item = self.add()
        status, result = request('GET')
        self.assertEqual(status, 200)
        self.assertEqual(result['assessments'][0]['id'], item['id'])
        self.assertEqual(next(f['unit'] for f in result['fields'] if f['key'] == 'weight_kg'), 'kg')
    def test_record_02_partial_update_preserves_fields(self):
        item = self.add(device='InBody 270', notes='Synthetic')
        status, updated = request('PUT', '/api/inbody/' + item['id'], {'metrics': {'weight_kg': 73}})
        self.assertEqual(status, 200)
        self.assertEqual(updated['metrics'], {'weight_kg': 73, 'body_fat_percent': 22.5})
        self.assertEqual(updated['device'], 'InBody 270')
        self.assertEqual(updated['created_at'], item['created_at'])
    def test_record_03_null_removes_only_requested_metric(self):
        item = self.add()
        status, updated = request('PUT', '/api/inbody/' + item['id'], {'metrics': {'body_fat_percent': None}})
        self.assertEqual(status, 200)
        self.assertEqual(updated['metrics'], {'weight_kg': 72.4})
    def test_record_04_reject_bad_types_ranges_and_nan(self):
        for value in [True, '72', -1, 501, float('nan'), float('inf')]:
            with self.subTest(value=repr(value)):
                status, _ = request('POST', data=entry(metrics={'weight_kg': value}))
                self.assertEqual(status, 400)
        self.assertEqual(len(store.listing()['assessments']), 0)
    def test_record_05_require_timezone_and_valid_date(self):
        for date in [None, 123, 'yesterday', '2026-13-20T10:00:00+02:00', '2026-11-20', '2026-11-20T10:00:00', '1899-01-01T00:00:00Z']:
            with self.subTest(date=date):
                self.assertEqual(request('POST', data=entry(assessed_at=date))[0], 400)
    def test_record_06_chronological_order_uses_timezones(self):
        old = self.add(assessed_at='2026-11-20T10:00:00+03:00')
        new = self.add(assessed_at='2026-11-20T09:30:00+02:00')
        self.assertEqual([x['id'] for x in request('GET')[1]['assessments']], [new['id'], old['id']])
    def test_record_07_required_and_unknown_fields(self):
        for data in [{}, entry(metrics={}), entry(metrics={'pounds': 160}), entry(other='x'), entry(notes=123)]:
            with self.subTest(data=data):
                self.assertEqual(request('POST', data=data)[0], 400)
    def test_record_08_delete_and_missing_update(self):
        item = self.add()
        self.assertEqual(request('DELETE', '/api/inbody/' + item['id'])[0], 200)
        self.assertEqual(request('PUT', '/api/inbody/' + item['id'], entry())[0], 400)
        self.assertEqual(store.listing()['assessments'], [])
    def test_record_09_atomic_invalid_update_rolls_back(self):
        item = self.add()
        self.assertEqual(request('PUT', '/api/inbody/' + item['id'], {'notes': 'changed', 'metrics': {'weight_kg': 900}})[0], 400)
        self.assertEqual(store.get(item['id']), item)
    def test_record_10_concurrent_partial_edits_are_merged(self):
        item = self.add()
        barrier = threading.Barrier(2)
        def edit(metrics):
            barrier.wait()
            return request('PUT', '/api/inbody/' + item['id'], {'metrics': metrics})
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(edit, [{'weight_kg': 74}, {'body_fat_percent': 23}]))
        self.assertTrue(all(status == 200 for status, _ in outcomes), outcomes)
        self.assertEqual(store.get(item['id'])['metrics'], {'weight_kg': 74, 'body_fat_percent': 23})
    def test_record_11_cross_origin_write_rejected(self):
        self.assertEqual(request('POST', data=entry(), origin=False)[0], 403)
        self.assertEqual(store.listing()['assessments'], [])
    def test_record_12_persist_and_segment_units(self):
        item = self.add(metrics={'weight_kg': 72.4, 'left_arm_lean_kg': 3.1, 'left_arm_lean_percent': 102.3, 'ecw_tbw_ratio': .38})
        self.assertEqual(store.get(item['id'])['metrics'], item['metrics'])
        for value in [38, -.2]:
            self.assertEqual(request('PUT', '/api/inbody/' + item['id'], {'metrics': {'ecw_tbw_ratio': value}})[0], 400)


class ImportChecks(Isolated):
    def test_import_01_upload_bytes_and_private_mode(self):
        job = self.upload()
        self.assertEqual(self.state(job['id'])['status'], 'queued')
        path, kind = store.report(job['id'])
        self.assertEqual(kind, 'png')
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(request('GET', '/api/inbody/reports/' + job['id']), (200, VALID_REPORT.read_bytes()))
    def test_import_02_duplicate_upload_idempotent(self):
        job = self.upload()
        other = self.upload()
        self.assertEqual(other, {'id': job['id'], 'duplicate': True})
        self.assertEqual(len(store.listing()['imports']), 1)
    def test_import_03_concurrent_duplicates_single_job(self):
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda _: self.upload(), range(4)))
        self.assertEqual(len({j['id'] for j in results}), 1)
        self.assertEqual(len(list((store.ROOT / 'reports').iterdir())), 1)
    def test_import_04_unsupported_empty_and_oversized(self):
        for content in [b'', b'not an image', b'%PDF-' + b'x' * (10 * 1024 * 1024)]:
            self.assertEqual(request('POST', '/api/inbody/import', content, raw=True)[0], 400)
        self.assertEqual(store.listing()['imports'], [])
    def test_import_05_failed_retry_and_illegal_retry(self):
        job = self.upload()
        self.assertEqual(request('POST', '/api/inbody/imports/' + job['id'] + '/retry', {})[0], 400)
        self.set_status(job['id'], 'failed')
        self.assertEqual(request('POST', '/api/inbody/imports/' + job['id'] + '/retry', {})[0], 200)
        self.assertEqual(self.state(job['id'])['status'], 'queued')
    def test_import_06_discard_erases_file_and_access(self):
        job = self.upload()
        path, _ = store.report(job['id'])
        self.assertEqual(request('DELETE', '/api/inbody/imports/' + job['id'])[0], 200)
        self.assertFalse(path.exists())
        self.assertEqual(request('GET', '/api/inbody/reports/' + job['id'])[0], 400)
        self.assertEqual(store.listing()['imports'], [])
    def test_import_07_save_source_delete_and_reupload(self):
        job = self.upload()
        path, _ = store.report(job['id'])
        item = self.add(source_import_id=job['id'])
        self.assertEqual(self.state(job['id'])['status'], 'done')
        self.assertEqual(request('DELETE', '/api/inbody/' + item['id'])[0], 200)
        self.assertFalse(path.exists())
        again = self.upload()
        self.assertNotEqual(again['id'], job['id'])
        self.assertFalse(again['duplicate'])
    def test_import_08_duplicate_confirmation_preserves_edits(self):
        job = self.upload()
        item = self.add(source_import_id=job['id'])
        request('PUT', '/api/inbody/' + item['id'], {'metrics': {'weight_kg': 80}})
        duplicate = self.add(source_import_id=job['id'])
        self.assertEqual(duplicate['id'], item['id'])
        self.assertEqual(duplicate['metrics']['weight_kg'], 80)
        self.assertEqual(len(store.listing()['assessments']), 1)
        self.assertEqual(request('PUT', '/api/inbody/' + item['id'], {'source_import_id': str(uuid.uuid4())})[0], 400)
    def test_import_09_ambiguity_requires_review(self):
        job = self.upload()
        result = {'assessed_at': None, 'device': '', 'metrics': {}, 'notes': '', 'uncertainties': ['Unclear date.']}
        with patch.object(worker, 'extract', return_value=result):
            worker.process(job)
        self.assertEqual(self.state(job['id'])['status'], 'review')
        self.assertEqual(store.listing()['assessments'], [])
        self.assertIn('assessment date', self.state(job['id'])['error'])
    def test_import_10_worker_saves_validated_measurements(self):
        job = self.upload()
        result = {**entry(), 'device': 'InBody 270', 'notes': '', 'uncertainties': []}
        with patch.object(worker, 'extract', return_value=result):
            worker.process(job)
        self.assertEqual(self.state(job['id'])['status'], 'done')
        self.assertEqual(store.listing()['assessments'][0]['metrics'], result['metrics'])
    def test_import_11_corrupt_image_fails_without_record(self):
        job = self.upload(b'\x89PNG\r\n\x1a\ncorrupt')
        worker.process(job)
        self.assertEqual(self.state(job['id'])['status'], 'failed')
        self.assertEqual(store.listing()['assessments'], [])
    def test_import_12_interrupted_worker_recovers_only_pending(self):
        job = self.upload()
        self.set_status(job['id'], 'working')
        worker.recover_interrupted()
        self.assertEqual(self.state(job['id'])['status'], 'queued')
        self.set_status(job['id'], 'review')
        worker.recover_interrupted()
        self.assertEqual(self.state(job['id'])['status'], 'review')
    def test_import_13_deleted_or_done_job_not_overwritten(self):
        job = self.upload()
        request('DELETE', '/api/inbody/imports/' + job['id'])
        worker.process(job)
        self.assertEqual(self.state(job['id'])['status'], 'deleted')
    def test_import_14_pdf_page_limit_without_model(self):
        import fitz
        document = fitz.open()
        for _ in range(5):
            document.new_page()
        job = self.upload(document.tobytes())
        worker.process(job)
        self.assertEqual(self.state(job['id'])['status'], 'failed')
        self.assertIn('four pages', self.state(job['id'])['error'])
    def test_import_15_queue_limit_and_retry_limit(self):
        for index in range(8):
            self.upload(VALID_REPORT.read_bytes() + str(index).encode())
        self.assertEqual(request('POST', '/api/inbody/import', AMBIGUOUS_REPORT.read_bytes(), raw=True)[0], 400)
        with store.connect() as db:
            row = db.execute('SELECT id FROM imports LIMIT 1').fetchone()
            db.execute("UPDATE imports SET status='failed' WHERE id=?", (row['id'],))
        ninth = self.upload(AMBIGUOUS_REPORT.read_bytes())
        self.assertEqual(request('POST', '/api/inbody/imports/' + row['id'] + '/retry', {})[0], 400)
    def test_import_16_jpg_webp_heic_pdf_normalize_before_ocr(self):
        import fitz
        samples = []
        for format in ['JPEG', 'WEBP', 'HEIF']:
            with Image.open(VALID_REPORT) as image:
                buffer = io.BytesIO()
                image.save(buffer, format=format)
                samples.append((format, buffer.getvalue()))
        document = fitz.open()
        document.new_page().insert_text((40, 50), 'FICTIONAL TEST REPORT')
        samples.append(('PDF', document.tobytes()))
        calls = []
        def inspect_images(prompt, schema, photos):
            self.assertIn('current assessment', prompt)
            self.assertEqual(len(photos), 1)
            with Image.open(photos[0]) as image:
                self.assertGreater(image.width, 0)
                self.assertGreater(image.height, 0)
                self.assertIn(image.format, ('JPEG', 'PNG'))
            calls.append(True)
            return {**entry(), 'device': '', 'notes': '', 'uncertainties': []}
        for format, content in samples:
            with self.subTest(format=format):
                job = self.upload(content)
                with patch.object(worker, 'run_antigravity', side_effect=inspect_images):
                    worker.process(job)
                self.assertEqual(self.state(job['id'])['status'], 'done', self.state(job['id'])['error'])
        self.assertEqual(len(calls), 4)
    def test_import_17_missing_source_rejected_without_orphan(self):
        self.assertEqual(request('POST', data=entry(source_import_id=str(uuid.uuid4())))[0], 400)
        self.assertEqual(store.listing()['assessments'], [])


class ActualAntigravityChecks(Isolated):
    def test_real_ocr_01_fictional_english_report_current_values(self):
        job = self.upload()
        started = time.monotonic()
        worker.process(job)
        row = self.state(job['id'])
        self.assertIn(row['status'], ('done', 'review'), row['error'])
        if row['status'] == 'done':
            data = store.get(row['assessment_id'])
        else:
            data = json.loads(row['draft_json'])
        self.assertAlmostEqual(data['metrics']['weight_kg'], 72.4)
        self.assertAlmostEqual(data['metrics']['skeletal_muscle_mass_kg'], 31.2)
        self.assertAlmostEqual(data['metrics']['body_fat_percent'], 22.5)
        self.assertAlmostEqual(data['metrics']['ecw_tbw_ratio'], .380)
        self.assertTrue(data['assessed_at'].startswith('2026-11-20'))
        self.assertLessEqual(len(store.listing()['assessments']), 1)
        OCR_TIMINGS['fictional_report_seconds'] = round(time.monotonic() - started, 2)
        OCR_TIMINGS['fictional_report_status'] = row['status']
    def test_real_ocr_02_ambiguous_image_requires_manual_review(self):
        job = self.upload(AMBIGUOUS_REPORT.read_bytes())
        started = time.monotonic()
        worker.process(job)
        row = self.state(job['id'])
        self.assertEqual(row['status'], 'review', row['error'])
        self.assertEqual(store.listing()['assessments'], [])
        draft = json.loads(row['draft_json'])
        self.assertEqual(draft['metrics'], {})
        self.assertIsNone(draft['assessed_at'])
        OCR_TIMINGS['ambiguous_report_seconds'] = round(time.monotonic() - started, 2)

OCR_TIMINGS = {}
class Results(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.checks = []
    def addSuccess(self, test):
        super().addSuccess(test)
        self.checks.append({'name': test.id().split('.')[-1], 'status': 'PASS'})
    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.checks.append({'name': test.id().split('.')[-1], 'status': 'FAIL', 'error': str(err[1])})
    def addError(self, test, err):
        super().addError(test, err)
        self.checks.append({'name': test.id().split('.')[-1], 'status': 'ERROR', 'error': str(err[1])})

if __name__ == '__main__':
    classes = [RecordChecks, ImportChecks]
    if '--real-ocr' in sys.argv:
        classes.append(ActualAntigravityChecks)
    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(cls) for cls in classes)
    result = unittest.TextTestRunner(verbosity=2, resultclass=Results).run(suite)
    artifact = ROOT / '.impeccable/review/inbody/backend-checks.json'
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_text(json.dumps({'scope': 'Isolated HTTP gateway, synthetic body records and report fixtures; no live record mutations.', 'passed': len([r for r in result.checks if r['status'] == 'PASS']), 'total': result.testsRun, 'checks': result.checks, 'real_antigravity': OCR_TIMINGS}, indent=2))
    HTTP.shutdown()
    TEST_STATE.cleanup()
    sys.exit(0 if result.wasSuccessful() else 1)
