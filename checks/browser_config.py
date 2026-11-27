"""Portable browser-check settings; private deployment addresses live in .env."""
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from runtime_config import load_env
load_env()
URL = os.environ.get('HABITLY_URL', 'http://127.0.0.1:18965').rstrip('/')
BROWSER_ARGS = ['--no-sandbox']
if os.environ.get('HABITLY_BROWSER_IP'):
    BROWSER_ARGS.append('--host-resolver-rules=MAP ' + str(urlsplit(URL).hostname) + ' ' + os.environ['HABITLY_BROWSER_IP'])
