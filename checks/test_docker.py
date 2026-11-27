#!/usr/bin/env python3
"""Isolated Docker integration checks; never uses a deployment's .env or volumes."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import time
import tempfile
import urllib.error
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[1]
DOCKER = ['docker'] if os.geteuid() == 0 else ['sudo', '-n', 'docker']
PROJECT = 'habitly-check-' + uuid.uuid4().hex[:10]
with socket.socket() as free:
    free.bind(('127.0.0.1', 0))
    port = free.getsockname()[1]
env = {**os.environ, 'HABITLY_HTTP_PORT': str(port), 'HABITLY_BIND': '127.0.0.1', 'HABITLY_PUBLIC_URL': 'http://127.0.0.1:' + str(port)}
configuration = tempfile.TemporaryDirectory(prefix='habitly-docker-check-')
settings = Path(configuration.name) / '.env'
settings.write_text((ROOT / '.env.example').read_text() + f'\nHABITLY_HTTP_PORT={port}\nHABITLY_BIND=127.0.0.1\nHABITLY_PUBLIC_URL=http://127.0.0.1:{port}\n')
COMPOSE = DOCKER + ['compose', '--env-file', str(settings), '-p', PROJECT, '-f', str(ROOT / 'compose.yaml')]
passed = []

def run(args, **kwargs):
    result = subprocess.run(args, cwd=ROOT, env=env, capture_output=True, text=True, **kwargs)
    if result.returncode:
        raise RuntimeError(result.stderr or result.stdout)
    return result.stdout

def check(name, condition):
    assert condition, name
    passed.append(name)
    print('PASS ' + name, flush=True)

def api(path, body=None, method=None, origin=True):
    base = 'http://127.0.0.1:' + str(port)
    headers = {'Content-Type': 'application/json'}
    if origin:
        headers['Origin'] = base
    request = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None, headers=headers, method=method)
    try:
        response = urllib.request.urlopen(request, timeout=10)
    except urllib.error.HTTPError as error:
        response = error
    raw = response.read()
    return response.status, response.headers, json.loads(raw) if 'application/json' in response.headers.get('Content-Type', '') else raw

try:
    run(COMPOSE + ['config', '--quiet'])
    check('Compose configuration validates', True)
    image = json.loads(run(DOCKER + ['image', 'inspect', 'habitly:local']))[0]
    check('Runtime defaults to non-root user', image['Config']['User'] == 'habitly')
    absent = run(DOCKER + ['run', '--rm', 'habitly:local', 'python', '-c', "from pathlib import Path; assert not Path('/app/.env').exists(); assert not Path('/app/models').exists(); assert not list(Path('/app').rglob('*.sqlite3')); print('clean')"])
    check('Image excludes .env, models and SQLite records', absent.strip() == 'clean')
    run(COMPOSE + ['up', '-d', '--no-build', '--wait', '--wait-timeout', '90', 'backend', 'web'])
    check('Record API and gateway become healthy', True)
    status, headers, page = api('/')
    check('Gateway serves Habitly UI', status == 200 and b'Habitly' in page)
    check('Security headers and CSP survive packaging', headers.get('X-Content-Type-Options') == 'nosniff' and "frame-ancestors 'none'" in headers.get('Content-Security-Policy', ''))
    status, _, manifest = api('/manifest.webmanifest')
    check('PWA manifest is served', status == 200 and bool(manifest))
    status, _, records = api('/meals/api/meals')
    check('Fresh isolated record store is empty', status == 200 and records.get('meals') == [])
    status, _, result = api('/meals/api/meals', {'description': 'Synthetic container check', 'eaten_at': '2026-01-01T12:00:00+00:00', 'total_weight_g': 100})
    check('Meal creation crosses gateway to backend', status == 201 and bool(result.get('meal_id')))
    meal_id = result['meal_id']
    status, _, records = api('/meals/api/meals')
    check('Created record is readable', status == 200 and any(row['meal_id'] == meal_id for row in records['meals']))
    run(COMPOSE + ['up', '-d', '--no-build', '--force-recreate', '--wait', '--wait-timeout', '90', 'backend'])
    status, _, records = api('/meals/api/meals')
    check('Named volume persists records after backend recreation', status == 200 and any(row['meal_id'] == meal_id for row in records['meals']))
    status, _, _ = api('/meals/api/meals', {'description': 'Rejected write'}, origin=False)
    check('Missing-origin writes are rejected', status == 403)
    status, _, _ = api('/meals/api/meals/' + meal_id, method='DELETE')
    check('Meal delete crosses gateway and cleans records', status == 200 and api('/meals/api/meals')[2]['meals'] == [])
    status, _, _ = api('/meals/api/targets')
    check('Targets API is available through container network', status == 200)
    source = run(DOCKER + ['run', '--rm', 'habitly:local', 'python', '-c', "import app, antigravity_runner; from pathlib import Path; compile(Path('/app/backend/generate_workout.py').read_text(), 'workout', 'exec'); print('ready')"])
    check('Bundled backend and Antigravity helpers import', source.strip() == 'ready')
    run(COMPOSE + ['up', '-d', '--no-build', 'notifications'])
    time.sleep(3)
    key_check = run(COMPOSE + ['exec', '-T', 'notifications', 'python', '-c', "from pathlib import Path; import notification_worker; p=Path('/data/state/vapid-private.pem'); assert p.is_file() and p.stat().st_mode & 0o777 == 0o600; assert Path('/data/state/vapid-public.txt').is_file(); print('ready')"])
    check('Notification worker generates protected persistent VAPID keys', key_check.strip() == 'ready')
    process = json.loads(run(DOCKER + ['inspect', PROJECT + '-notifications-1']))[0]
    check('Notification scheduler remains running', process['State']['Running'] and process['RestartCount'] == 0)
    license_check = run(DOCKER + ['run', '--rm', 'habitly:local', 'python', '-c', "from pathlib import Path; assert Path('/app/public/fonts/OFL.txt').is_file(); assert Path('/app/backend/vendor/LICENSE-zxing-browser-0.1.5.txt').is_file(); print('licensed')"])
    check('Redistributed font and barcode licenses are present', license_check.strip() == 'licensed')
    print(f'{len(passed)}/{len(passed)} Docker checks passed', flush=True)
except Exception:
    print(subprocess.run(COMPOSE + ['logs', '--tail', '30'], cwd=ROOT, env=env, capture_output=True, text=True).stdout, flush=True)
    raise
finally:
    subprocess.run(COMPOSE + ['down', '-v', '--remove-orphans'], cwd=ROOT, env=env, capture_output=True, text=True)
    configuration.cleanup()
