"""Validated body-composition records and durable report imports."""
from runtime_config import load_env, timezone_name, data_dir
load_env()
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import uuid
from contextlib import contextmanager

ROOT = Path(os.environ.get('INBODY_STATE_DIR', os.environ.get('HABITLY_STATE_DIR', str(Path.home() / '.local/state/habitly')))) / 'inbody'
DB = ROOT / 'inbody.sqlite3'
# Bounds validate transcription and units; they are not healthy/unhealthy cutoffs.
FIELDS = [
    ('weight_kg', 'Weight', 'kg', 1, 500),
    ('skeletal_muscle_mass_kg', 'Skeletal muscle mass', 'kg', 0, 250),
    ('body_fat_percent', 'Body fat', '%', 0, 100),
    ('body_fat_mass_kg', 'Body fat mass', 'kg', 0, 400),
    ('bmi', 'BMI', 'kg/m²', 1, 150),
    ('inbody_score', 'InBody score', 'points', 0, 150),
    ('total_body_water_l', 'Total body water', 'L', 0, 300),
    ('fat_free_mass_kg', 'Fat-free mass', 'kg', 0, 400),
    ('soft_lean_mass_kg', 'Soft lean mass', 'kg', 0, 400),
    ('protein_kg', 'Protein mass', 'kg', 0, 100),
    ('minerals_kg', 'Mineral mass', 'kg', 0, 50),
    ('basal_metabolic_rate_kcal', 'Basal metabolic rate', 'kcal/day', 100, 10000),
    ('visceral_fat_level', 'Visceral fat level', 'level', 0, 100),
    ('visceral_fat_area_cm2', 'Visceral fat area', 'cm²', 0, 1000),
    ('ecw_tbw_ratio', 'ECW / TBW', 'ratio', .1, .9),
    ('waist_hip_ratio', 'Waist / hip ratio', 'ratio', .1, 3),
    ('phase_angle_deg', 'Phase angle', '°', 0, 30),
    ('height_cm', 'Height', 'cm', 30, 260),
    ('target_weight_kg', 'Report target weight', 'kg', 1, 500),
]
SEGMENTS = [('right_arm', 'Right arm'), ('left_arm', 'Left arm'), ('trunk', 'Torso'), ('right_leg', 'Right leg'), ('left_leg', 'Left leg')]
for key, label in SEGMENTS:
    FIELDS.extend([(key + '_lean_kg', label + ' lean mass', 'kg', 0, 200),
                   (key + '_fat_kg', label + ' fat mass', 'kg', 0, 200),
                   (key + '_lean_percent', label + ' lean adequacy', '% of reference', 0, 1000),
                   (key + '_fat_percent', label + ' fat adequacy', '% of reference', 0, 1000)])
FIELD_MAP = {f[0]: f for f in FIELDS}


def stamp():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def ident(value):
    return str(uuid.UUID(str(value)))


@contextmanager
def connect():
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(DB, timeout=15)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA journal_mode=WAL')
        db.executescript('''
          CREATE TABLE IF NOT EXISTS assessments (
            id TEXT PRIMARY KEY, assessed_at TEXT NOT NULL, metrics_json TEXT NOT NULL,
            device TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
            source_import_id TEXT UNIQUE, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS imports (
            id TEXT PRIMARY KEY, content_hash TEXT NOT NULL UNIQUE,
            file_name TEXT NOT NULL, file_type TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued', draft_json TEXT,
            error TEXT NOT NULL DEFAULT '', assessment_id TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        ''')
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def validate(data, partial=False):
    if not isinstance(data, dict) or set(data) - {'assessed_at', 'metrics', 'device', 'notes', 'source_import_id'}:
        raise ValueError('Invalid InBody entry fields.')
    out = dict(data)
    if 'assessed_at' in data:
        try:
            date = dt.datetime.fromisoformat(data['assessed_at'].replace('Z', '+00:00'))
            if not date.tzinfo or not 1900 <= date.year <= dt.datetime.now().year + 1:
                raise ValueError()
            out['assessed_at'] = date.isoformat()
        except (TypeError, AttributeError, ValueError):
            raise ValueError('Choose the assessment date and time.') from None
    if 'metrics' in data:
        metrics = data['metrics']
        if not isinstance(metrics, dict) or set(metrics) - set(FIELD_MAP):
            raise ValueError('Unrecognized InBody measurement.')
        for key, value in metrics.items():
            if value is None:
                continue
            field = FIELD_MAP[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not field[3] <= value <= field[4]:
                raise ValueError('Check ' + field[1].lower() + ' and its unit (' + field[2] + ').')
        out['metrics'] = {k: v for k, v in metrics.items() if v is not None}
    for key, limit in [('device', 120), ('notes', 3000)]:
        if key in data and (not isinstance(data[key], str) or len(data[key]) > limit):
            raise ValueError('Keep ' + key + ' under ' + str(limit) + ' characters.')
    if 'source_import_id' in data:
        out['source_import_id'] = ident(data['source_import_id']) if data['source_import_id'] else None
    if not partial and (not out.get('assessed_at') or not out.get('metrics')):
        raise ValueError('Add an assessment date and at least one measurement.')
    return out


def record(row):
    result = dict(row)
    result['metrics'] = json.loads(result.pop('metrics_json'))
    return result


def get(record_id):
    with connect() as db:
        row = db.execute('SELECT * FROM assessments WHERE id=?', (ident(record_id),)).fetchone()
    if not row:
        raise ValueError('This assessment is no longer available.')
    return record(row)


def save(data, record_id=None):
    updating = bool(record_id)
    changes = validate(data, partial=bool(record_id))
    if record_id and 'source_import_id' in changes:
        raise ValueError('An assessment’s original report cannot be changed.')
    record_id, now = ident(record_id) if record_id else str(uuid.uuid4()), stamp()
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT * FROM assessments WHERE id=?', (record_id,)).fetchone()
        if not row and updating:
            # A partial update must never recreate a concurrently deleted record.
            raise ValueError('This assessment is no longer available.')
        before = record(row) if row else {}
        metrics = {**before.get('metrics', {}), **data.get('metrics', {})}
        full = validate({**{k: before[k] for k in ('assessed_at', 'device', 'notes', 'source_import_id') if k in before}, **changes, 'metrics': metrics})
        source = full.get('source_import_id')
        if source:
            imp = db.execute('SELECT * FROM imports WHERE id=?', (source,)).fetchone()
            if not imp or imp['status'] == 'deleted':
                raise ValueError('The source report is no longer available.')
            if imp['assessment_id'] and imp['assessment_id'] != record_id:
                existing = db.execute('SELECT * FROM assessments WHERE id=?', (imp['assessment_id'],)).fetchone()
                if existing:
                    return record(existing)
                raise ValueError('This assessment is no longer available.')
        db.execute('''INSERT INTO assessments(id,assessed_at,metrics_json,device,notes,source_import_id,created_at,updated_at)
          VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET assessed_at=excluded.assessed_at,
          metrics_json=excluded.metrics_json,device=excluded.device,notes=excluded.notes,updated_at=excluded.updated_at''',
          (record_id, full['assessed_at'], json.dumps(full['metrics']), full.get('device', ''), full.get('notes', ''), source, before.get('created_at', now), now))
        if source:
            db.execute("UPDATE imports SET status='done',assessment_id=?,error='',updated_at=? WHERE id=?", (record_id, now, source))
    return get(record_id)


def delete(record_id):
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT * FROM assessments WHERE id=?', (ident(record_id),)).fetchone()
        if not row:
            raise ValueError('This assessment is no longer available.')
        before = record(row)
        db.execute('DELETE FROM assessments WHERE id=?', (before['id'],))
        if before['source_import_id']:
            db.execute("UPDATE imports SET status='deleted',updated_at=? WHERE id=?", (stamp(), before['source_import_id']))
            remove_report_file(db, before['source_import_id'])
    return {'ok': True}


def listing():
    with connect() as db:
        rows = db.execute('SELECT * FROM assessments ORDER BY julianday(assessed_at) DESC,created_at DESC').fetchall()
        pending = db.execute("SELECT id,file_name,file_type,status,draft_json,error,assessment_id,created_at FROM imports WHERE status NOT IN ('done','deleted') ORDER BY created_at DESC").fetchall()
    imports = []
    for row in pending:
        item = dict(row)
        item['draft'] = json.loads(item.pop('draft_json') or 'null')
        imports.append(item)
    return {'assessments': [record(r) for r in rows], 'imports': imports,
            'fields': [{'key': k, 'label': label, 'unit': unit, 'min': lo, 'max': hi} for k, label, unit, lo, hi in FIELDS]}


def upload(content, name):
    if not content or len(content) > 10 * 1024 * 1024:
        raise ValueError('Choose a report under 10 MB.')
    kind = ('pdf' if content.startswith(b'%PDF-') else 'png' if content.startswith(b'\x89PNG\r\n\x1a\n') else
            'jpg' if content.startswith(b'\xff\xd8\xff') else 'webp' if content[:4] == b'RIFF' and content[8:12] == b'WEBP' else
            'heic' if content[4:8] == b'ftyp' and content[8:12] in (b'heic', b'heix', b'mif1', b'heif', b'avif') else None)
    if not kind:
        raise ValueError('Choose a JPG, PNG, WebP, HEIC image or PDF report.')
    digest, job_id, now = hashlib.sha256(content).hexdigest(), str(uuid.uuid4()), stamp()
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        existing = db.execute("SELECT id,status FROM imports WHERE content_hash=? AND status!='deleted'", (digest,)).fetchone()
        if existing:
            return {'id': existing['id'], 'duplicate': True}
        if db.execute("SELECT COUNT(*) FROM imports WHERE status IN ('queued','working')").fetchone()[0] >= 8:
            raise ValueError('Eight reports are already queued. Wait for one to finish, then upload again.')
        db.execute("DELETE FROM imports WHERE content_hash=? AND status='deleted'", (digest,))
        folder = ROOT / 'reports'
        folder.mkdir(mode=0o700, exist_ok=True)
        file = folder / (job_id + '.' + kind)
        try:
            file.write_bytes(content)
            file.chmod(0o600)
            db.execute('INSERT INTO imports(id,content_hash,file_name,file_type,created_at,updated_at) VALUES(?,?,?,?,?,?)', (job_id, digest, Path(str(name)).name[:180], kind, now, now))
        except Exception:
            file.unlink(missing_ok=True)
            raise
    return {'id': job_id, 'duplicate': False}


def report(job_id):
    with connect() as db:
        row = db.execute("SELECT * FROM imports WHERE id=? AND status!='deleted'", (ident(job_id),)).fetchone()
    if not row:
        raise ValueError('Report not found.')
    return ROOT / 'reports' / (row['id'] + '.' + row['file_type']), row['file_type']


def retry(job_id):
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT * FROM imports WHERE id=?', (ident(job_id),)).fetchone()
        if not row or row['status'] != 'failed':
            raise ValueError('This report cannot be retried.')
        if db.execute("SELECT COUNT(*) FROM imports WHERE status IN ('queued','working')").fetchone()[0] >= 8:
            raise ValueError('Eight reports are already queued. Wait for one to finish, then retry.')
        db.execute("UPDATE imports SET status='queued',error='',updated_at=? WHERE id=?", (stamp(), job_id))


def discard(job_id):
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT * FROM imports WHERE id=?', (ident(job_id),)).fetchone()
        if not row or row['status'] not in ('review', 'failed', 'queued'):
            raise ValueError('Wait for processing to finish before removing this report.')
        db.execute("UPDATE imports SET status='deleted',updated_at=? WHERE id=?", (stamp(), job_id))
        remove_report_file(db, job_id)


def remove_report_file(db, job_id):
    """The report disappears with its saved assessment or discarded import."""
    row = db.execute('SELECT file_type FROM imports WHERE id=?', (job_id,)).fetchone()
    if row:
        (ROOT / 'reports' / (ident(job_id) + '.' + row['file_type'])).unlink(missing_ok=True)
