"""Private notification inbox, preferences and meal categories. No network side effects."""
import base64
import json
import os
import re
import sqlite3
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

KINDS = ('auto', 'breakfast', 'lunch', 'dinner', 'snack')

def connection():
    root = Path(os.environ.get('HABITLY_STATE_DIR', str(Path.home()/'.local/state/habitly')))
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root/'notifications.sqlite3', timeout=15)
    db.row_factory = sqlite3.Row
    db.executescript('''
    CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY, subscription TEXT, weekly INTEGER NOT NULL DEFAULT 1, meals INTEGER NOT NULL DEFAULT 1, push_enabled INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS notifications(id TEXT PRIMARY KEY, device_id TEXT NOT NULL, kind TEXT NOT NULL, day TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL, url TEXT NOT NULL, created_at INTEGER NOT NULL, read_at INTEGER, status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0, retry_at INTEGER NOT NULL DEFAULT 0, expires_at INTEGER NOT NULL, UNIQUE(device_id,kind,day));
    CREATE TABLE IF NOT EXISTS meal_types(meal_id TEXT PRIMARY KEY, kind TEXT NOT NULL);
    ''')
    return db

def device_id(value):
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, AttributeError):
        raise ValueError('Invalid device ID.') from None

def category(value):
    if value not in KINDS:
        raise ValueError('Choose a meal type.')
    return value

def label_meal(meal_id, value):
    with connection() as db:
        db.execute('INSERT OR REPLACE INTO meal_types VALUES (?,?)', (str(meal_id),category(value)))

def labels():
    with connection() as db:
        return dict(db.execute('SELECT meal_id,kind FROM meal_types'))

def subscription(value):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError('Invalid push subscription.')
    parsed = urlsplit(str(value.get('endpoint', '')))
    host = parsed.hostname or ''
    allowed = (host in ('fcm.googleapis.com','web.push.apple.com','updates.push.services.mozilla.com') or host.endswith('.push.apple.com') or host.endswith('.notify.windows.com') or host.endswith('.push.services.mozilla.com'))
    if not allowed or parsed.scheme != 'https' or parsed.username or parsed.password or parsed.port not in (None,443) or parsed.fragment or len(parsed.geturl())>4096:
        raise ValueError('Unsupported push service.')
    keys = value.get('keys', {})
    for key, size in (('p256dh',65), ('auth',16)):
        encoded = keys.get(key,'')
        if not isinstance(encoded,str) or not re.fullmatch(r'[A-Za-z0-9_-]+={0,2}', encoded):
            raise ValueError('Invalid subscription keys.')
        try:
            decoded = base64.urlsafe_b64decode(encoded+'='*(-len(encoded)%4))
        except Exception:
            raise ValueError('Invalid subscription keys.') from None
        if len(decoded)!=size or (key=='p256dh' and decoded[0]!=4):
            raise ValueError('Invalid subscription keys.')
    return {'endpoint':parsed.geturl(),'keys':{k:keys[k] for k in ('p256dh','auth')}}

def register(data):
    ident = device_id(data.get('device_id'))
    if 'subscription' in data:
        sub = subscription(data['subscription'])
    else:
        with connection() as db:
            existing = db.execute('SELECT subscription FROM devices WHERE id=?',(ident,)).fetchone()
        sub = json.loads(existing['subscription']) if existing and existing['subscription'] else None
    for key in ('weekly','meals','push_enabled'):
        if not isinstance(data.get(key,True if key!='push_enabled' else False),bool):
            raise ValueError('Invalid preferences.')
    enabled = bool(data.get('push_enabled',False))
    if enabled and sub is None:
        raise ValueError('Enable notifications on this device first.')
    with connection() as db:
        db.execute('INSERT OR REPLACE INTO devices VALUES (?,?,?,?,?)', (ident,json.dumps(sub) if sub else None,int(data.get('weekly',True)),int(data.get('meals',True)),int(enabled)))
    return inbox(ident)

def inbox(ident):
    ident = device_id(ident)
    with connection() as db:
        device = db.execute('SELECT * FROM devices WHERE id=?',(ident,)).fetchone()
        rows = db.execute('SELECT id,kind,title,body,url,created_at,read_at FROM notifications WHERE device_id=? ORDER BY created_at DESC LIMIT 100',(ident,)).fetchall()
    # Browser dates use standard ISO strings.
    from datetime import datetime, timezone
    items=[]
    for row in rows:
        item=dict(row)
        for field in ('created_at','read_at'):
            if item[field] is not None:
                item[field]=datetime.fromtimestamp(item[field],timezone.utc).isoformat()
        items.append(item)
    return {'registered':bool(device),'notifications':items,'preferences':{'weekly':bool(device['weekly']) if device else True,'meals':bool(device['meals']) if device else True,'push_enabled':bool(device['push_enabled']) if device else False}}

def mark_read(data):
    ident=device_id(data.get('device_id'))
    with connection() as db:
        if data.get('all') is True:
            db.execute('UPDATE notifications SET read_at=? WHERE device_id=? AND read_at IS NULL',(int(time.time()),ident))
        else:
            ids=data.get('ids',[])
            if not isinstance(ids,list) or len(ids)>100:
                raise ValueError('Invalid notification selection.')
            for item in ids:
                db.execute('UPDATE notifications SET read_at=? WHERE device_id=? AND id=? AND read_at IS NULL',(int(time.time()),ident,str(item)))
    return {'ok':True}

def enqueue(db, ident, kind, day, title, body, url, now, expires):
    db.execute('INSERT OR IGNORE INTO notifications(id,device_id,kind,day,title,body,url,created_at,expires_at) VALUES (?,?,?,?,?,?,?,?,?)',(str(uuid.uuid4()),ident,kind,day,title,body,url,int(now),int(expires)))

def test(data):
    ident=device_id(data.get('device_id')); now=int(time.time())
    with connection() as db:
        if not db.execute('SELECT 1 FROM devices WHERE id=?',(ident,)).fetchone():
            raise ValueError('Save notification preferences first.')
        if db.execute("SELECT 1 FROM notifications WHERE device_id=? AND kind='test' AND created_at>?",(ident,now-60)).fetchone():
            raise ValueError('Please wait a minute before testing again.')
        enqueue(db,ident,'test',str(now),'Habitly notifications','Your reminders are ready.','/',now,now+120)
    return {'ok':True}

def config():
    public=os.environ.get('HABITLY_VAPID_PUBLIC_KEY','')
    if not public:
        keyfile=Path(os.environ.get('HABITLY_STATE_DIR',str(Path.home()/'.local/state/habitly')))/'vapid-public.txt'
        if keyfile.exists(): public=keyfile.read_text().strip()
    return {'public_key':public,'timezone':os.environ.get('HABITLY_TIMEZONE','UTC'),'schedule':[{'kind':kind,'label':label,'at':at} for kind,label,at in [('weekly','Saturday weekly summary','12:00'),('breakfast','Breakfast','12:00'),('lunch','Lunch','19:00'),('dinner','Dinner','23:00')]],'meal_windows':{'breakfast':'00:00–12:00','lunch':'12:00–19:00','dinner':'19:00–24:00'}}
