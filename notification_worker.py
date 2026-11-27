#!/usr/bin/env python3
"""Durable, timezone-aware reminders and standards-based encrypted Web Push."""
import base64
import json
import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from runtime_config import load_env
load_env()
import notification_store as store


def data_connection():
    directory=Path(os.environ.get('MEAL_DATA_DIR',str(Path.home()/'.local/share/habitly')))
    db=sqlite3.connect('file:'+str(directory/'meals.sqlite3')+'?mode=ro',uri=True,timeout=10)
    db.row_factory=sqlite3.Row
    return db


def meal_present(db,kind,due,kinds,through=None):
    zone=due.tzinfo
    for row in db.execute('SELECT meal_id,eaten_at FROM meals'):
        try:
            eaten=datetime.fromisoformat(row['eaten_at'].replace('Z','+00:00'))
            if eaten.tzinfo is None: eaten=eaten.replace(tzinfo=zone)
            eaten=eaten.astimezone(zone)
            if eaten.date()!=due.date() or eaten>(through or due): continue
            label=kinds.get(row['meal_id'],'auto')
            if label=='auto': label='breakfast' if eaten.hour<12 else 'lunch' if eaten.hour<19 else 'dinner'
            if label==kind: return True
        except (ValueError,TypeError):
            continue
    return False


def weekly_body(db,due):
    start=int((due-timedelta(days=7)).timestamp()*1000); end=int(due.timestamp()*1000)
    counts=[0]*5
    for row in db.execute('SELECT glucose_mgdl FROM nightscout_readings WHERE date_ms>=? AND date_ms<?',(start,end)):
        value=row[0]
        if value is None or value<=0: continue
        index=0 if value<54 else 1 if value<70 else 2 if value<=180 else 3 if value<=250 else 4
        counts[index]+=1
    total=sum(counts)
    if not total: return 'No glucose readings were available for the past 7 days.'
    # Percentages reflect available CGM samples; missing data is never filled.
    names=['very low','low','in range','high','very high']
    values=[int(round(100*c/total)) for c in counts]
    return 'Past 7 days: '+', '.join(f'{name} {values[i]}%' for i,name in enumerate(names))+f'. Based on {total:,} readings.'


def generate(now=None):
    now=now or datetime.now(timezone.utc)
    if now.tzinfo is None: raise ValueError('Use timezone-aware time.')
    zone=ZoneInfo(os.environ.get('HABITLY_TIMEZONE','UTC')); local=now.astimezone(zone)
    epoch=int(now.timestamp()); kinds=store.labels()
    with data_connection() as health, store.connection() as db:
        devices=db.execute('SELECT * FROM devices').fetchall()
        for kind,hour in [('breakfast',12),('lunch',19),('dinner',23),('weekly',12)]:
            due=local.replace(hour=hour,minute=0,second=0,microsecond=0)
            grace=7200 if kind=='weekly' else 900
            if kind=='weekly' and due.weekday()!=5: continue
            if not 0<=epoch-int(due.timestamp())<grace: continue
            if kind!='weekly' and meal_present(health,kind,due,kinds,local): continue
            body=weekly_body(health,due) if kind=='weekly' else f'No {kind} has been logged today. Add it when you have a moment.'
            title='Your weekly glucose ranges' if kind=='weekly' else f'Time to log {kind}'
            url='/#report-range' if kind=='weekly' else '/?meal='+kind
            for device in devices:
                if not device['weekly' if kind=='weekly' else 'meals']: continue
                store.enqueue(db,device['id'],kind,str(due.date()),title,body,url,epoch,int(due.timestamp())+grace)
        # Keep inbox bounded; retain 90 days for review.
        db.execute('DELETE FROM notifications WHERE created_at<?',(epoch-90*86400,))


def ensure_keys():
    from py_vapid import Vapid
    root=Path(os.environ.get('HABITLY_STATE_DIR',str(Path.home()/'.local/state/habitly')))
    root.mkdir(parents=True,exist_ok=True)
    supplied=os.environ.get('HABITLY_VAPID_PRIVATE_KEY')
    private=root/'vapid-private.pem'; public=root/'vapid-public.txt'
    if supplied:
        # pywebpush accepts the configured PEM path or base64 DER key directly.
        key=supplied
        vapid=Vapid.from_file(supplied) if Path(supplied).is_file() else Vapid.from_string(supplied)
    else:
        if not private.exists():
            vapid=Vapid(); vapid.generate_keys(); vapid.save_key(str(private)); private.chmod(0o600)
        key=str(private); vapid=Vapid.from_file(key)
    from cryptography.hazmat.primitives import serialization
    encoded=base64.urlsafe_b64encode(vapid.public_key.public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint)).decode().rstrip('=')
    configured=os.environ.get('HABITLY_VAPID_PUBLIC_KEY')
    if configured and configured!=encoded: raise ValueError('VAPID public and private keys do not match.')
    public.write_text(encoded)
    return key


def dispatch(now=None,send=None):
    epoch=int((now or datetime.now(timezone.utc)).timestamp())
    key=None
    with store.connection() as db:
        rows=db.execute("SELECT n.*,d.subscription,d.push_enabled,d.weekly,d.meals FROM notifications n JOIN devices d ON d.id=n.device_id WHERE n.status='pending' AND n.retry_at<=?",(epoch,)).fetchall()
        for row in rows:
            status=None
            if row['expires_at']<=epoch: status='expired'
            elif row['kind']!='test' and not row['weekly' if row['kind']=='weekly' else 'meals']: status='suppressed'
            elif not row['push_enabled'] or not row['subscription']: status='inbox'
            elif row['kind'] in ('breakfast','lunch','dinner'):
                zone=ZoneInfo(os.environ.get('HABITLY_TIMEZONE','UTC'))
                due=datetime.fromisoformat(row['day']).replace(hour={'breakfast':12,'lunch':19,'dinner':23}[row['kind']],tzinfo=zone)
                with data_connection() as health:
                    if meal_present(health,row['kind'],due,store.labels(),datetime.fromtimestamp(epoch,zone)): status='suppressed'
            if status:
                db.execute('UPDATE notifications SET status=? WHERE id=?',(status,row['id'])); continue
            payload={field:row[field] for field in ('id','title','body','url')}; payload['tag']='habitly-'+row['kind']+'-'+row['day']
            try:
                if send is None:
                    from pywebpush import webpush
                    if key is None: key=ensure_keys()
                    subject=os.environ.get('HABITLY_VAPID_SUBJECT') or os.environ.get('HABITLY_PUBLIC_URL')
                    if not subject: raise ValueError('Set HABITLY_VAPID_SUBJECT to a contact HTTPS URL or mailto address.')
                    webpush(subscription_info=json.loads(row['subscription']),data=json.dumps(payload),vapid_private_key=key,vapid_claims={'sub':subject},ttl=max(1,row['expires_at']-epoch),timeout=10)
                else:
                    send(json.loads(row['subscription']),payload)
                db.execute("UPDATE notifications SET status='sent',attempts=attempts+1 WHERE id=?",(row['id'],))
            except Exception as error:
                response=getattr(error,'response',None)
                if response is not None and response.status_code in (404,410):
                    db.execute('UPDATE devices SET push_enabled=0,subscription=NULL WHERE id=?',(row['device_id'],))
                    db.execute("UPDATE notifications SET status='expired' WHERE id=?",(row['id'],))
                else:
                    attempts=row['attempts']+1
                    db.execute('UPDATE notifications SET attempts=?,retry_at=?,status=? WHERE id=?',(attempts,epoch+min(300,30*2**min(attempts,4)),'failed' if attempts>=5 else 'pending',row['id']))


def main():
    ensure_keys()
    while True:
        try:
            generate(); dispatch()
        except Exception:
            # Avoid logging subscriptions, message bodies or health data.
            print('Notification tick could not complete; retrying.',flush=True)
        time.sleep(30)

if __name__=='__main__': main()
