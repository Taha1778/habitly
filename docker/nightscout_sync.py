"""Optional read-only Nightscout bridge. Source credentials stay in environment."""
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from app import capture_nightscout_readings

root = Path(os.environ.get('MEAL_DATA_DIR', '/data/meals'))
source = os.environ.get('NIGHTSCOUT_URL', '').rstrip('/')
token = os.environ.get('NIGHTSCOUT_API_TOKEN', '')
interval = max(30, int(os.environ.get('NIGHTSCOUT_SYNC_SECONDS', '300')))
if not source or urllib.parse.urlsplit(source).scheme != 'https':
    raise SystemExit('NIGHTSCOUT_URL must be an HTTPS Nightscout instance URL.')
while True:
    try:
        params = {'count': '10000'}
        if token:
            params['token'] = token
        url = source + '/api/v1/entries.json?' + urllib.parse.urlencode(params)
        request = urllib.request.Request(url, headers={'Accept': 'application/json', 'User-Agent': 'Habitly/1'})
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024:
            raise ValueError('Oversized source response')
        entries = json.loads(raw)
        if not isinstance(entries, list):
            raise ValueError('Invalid source response')
        capture_nightscout_readings(root / 'meals.sqlite3', root / 'meal-log.csv', entries)
        print('Nightscout synchronization completed.', flush=True)
    except Exception:
        # Never log URLs, tokens, records or source HTTP exception messages.
        print('Nightscout synchronization failed; retrying after interval.', file=sys.stderr, flush=True)
    time.sleep(interval)
