"""Small, literal .env loader: process environment always takes precedence."""
import os
from pathlib import Path
import re
import shlex
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent


def load_env(path=None):
    source = Path(path) if path is not None else ROOT / '.env'
    if not source.is_file():
        return []
    loaded = []
    for number, line in enumerate(source.read_text(encoding='utf-8').splitlines(), 1):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('export '):
            line = line[7:].lstrip()
        key, separator, raw = line.partition('=')
        key = key.strip()
        if not separator or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', key):
            raise ValueError(f'Invalid environment setting at line {number}')
        try:
            value = ' '.join(shlex.split(raw, comments=True, posix=True))
        except ValueError:
            raise ValueError(f'Invalid environment quoting at line {number}') from None
        if key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded


def timezone_name():
    name = os.environ.get('HABITLY_TIMEZONE', 'UTC')
    ZoneInfo(name)  # Fail explicitly rather than silently shifting saved dates.
    return name


def data_dir():
    return Path(os.environ.get('MEAL_DATA_DIR', str(Path.home() / '.local/share/habitly'))).expanduser()
