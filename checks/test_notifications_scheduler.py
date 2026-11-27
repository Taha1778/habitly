"""Frozen-time scheduler/delivery tests using isolated synthetic SQLite records.
No network calls or personal records; Web Push delivery is a fake callable.
"""
from datetime import datetime,timedelta,timezone
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
import uuid
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import notification_store as store
import notification_worker as worker
from test_notifications_backend import valid_sub
class Scheduler(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.saved={k:os.environ.get(k) for k in ['HABITLY_STATE_DIR','MEAL_DATA_DIR','HABITLY_TIMEZONE']};os.environ.update(HABITLY_STATE_DIR=self.temp.name,MEAL_DATA_DIR=self.temp.name,HABITLY_TIMEZONE='Africa/Cairo');self.zone=ZoneInfo('Africa/Cairo');self.id=str(uuid.uuid4());store.register({'device_id':self.id});self.now=datetime(2026,11,29,12,tzinfo=self.zone)
  with sqlite3.connect(Path(self.temp.name)/'meals.sqlite3') as db:db.executescript('CREATE TABLE meals(meal_id TEXT,eaten_at TEXT); CREATE TABLE nightscout_readings(date_ms INTEGER,glucose_mgdl REAL);')
 def tearDown(self):
  for key,value in self.saved.items():
   if value is None:os.environ.pop(key,None)
   else:os.environ[key]=value
  self.temp.cleanup()
 def meal(self,when,kind='auto'):
  ident=str(uuid.uuid4())
  with sqlite3.connect(Path(self.temp.name)/'meals.sqlite3') as db:db.execute('INSERT INTO meals VALUES (?,?)',(ident,when.isoformat()))
  if kind!='auto':store.label_meal(ident,kind)
  return ident
 def rows(self):
  with store.connection() as db:return [dict(row) for row in db.execute('SELECT * FROM notifications ORDER BY kind')]
 def generate(self,when=None):worker.generate(when or self.now);return self.rows()
 def enable(self):store.register({'device_id':self.id,'push_enabled':True,'subscription':valid_sub()})
 def test_scheduler01_no_reminder_before_due(self):self.assertEqual(self.generate(self.now-timedelta(seconds=1)),[])
 def test_scheduler02_breakfast_at_noon(self):self.assertEqual([r['kind'] for r in self.generate()],['breakfast'])
 def test_scheduler03_lunch_at_seven(self):self.assertEqual([r['kind'] for r in self.generate(self.now.replace(hour=19))],['lunch'])
 def test_scheduler04_dinner_at_eleven(self):self.assertEqual([r['kind'] for r in self.generate(self.now.replace(hour=23))],['dinner'])
 def test_scheduler05_midnight_is_not_dinner_due(self):self.assertEqual(self.generate(self.now.replace(hour=0)),[])
 def test_scheduler06_meal_logged_in_window_skips_reminder(self):self.meal(self.now-timedelta(hours=1));self.assertEqual(self.generate(),[])
 def test_scheduler07_other_meal_does_not_satisfy_breakfast(self):self.meal(self.now-timedelta(hours=1),'snack');self.assertEqual(len(self.generate()),1)
 def test_scheduler08_explicit_label_overrides_time(self):self.meal(self.now-timedelta(hours=1),'lunch');self.assertEqual(len(self.generate()),1)
 def test_scheduler09_previous_day_does_not_satisfy_today(self):self.meal(self.now-timedelta(days=1));self.assertEqual(len(self.generate()),1)
 def test_scheduler10_generation_idempotent_after_restart(self):self.generate();self.generate(self.now+timedelta(seconds=30));self.assertEqual(len(self.rows()),1)
 def test_scheduler11_daily_catchup_within_fifteen_minutes(self):self.assertEqual(len(self.generate(self.now+timedelta(minutes=14,seconds=59))),1)
 def test_scheduler12_stale_daily_reminder_is_not_generated(self):self.assertEqual(self.generate(self.now+timedelta(minutes=15)),[])
 def test_scheduler13_weekly_only_on_saturday_at_noon(self):
  saturday=self.now.replace(day=28);self.assertEqual({row['kind'] for row in self.generate(saturday)},{'breakfast','weekly'})
 def test_scheduler14_weekly_two_hour_catchup(self):self.assertEqual([r['kind'] for r in self.generate(self.now.replace(day=28,hour=13,minute=59))],['weekly'])
 def test_scheduler15_no_stale_weekly_after_two_hours(self):self.assertEqual(self.generate(self.now.replace(day=28,hour=14)),[])
 def test_scheduler16_preferences_filter_both_kinds(self):store.register({'device_id':self.id,'weekly':False,'meals':False});self.assertEqual(self.generate(self.now.replace(day=28)),[])
 def test_scheduler17_weekly_percentages_include_all_five_ranges(self):
  due=self.now.replace(day=28)
  with sqlite3.connect(Path(self.temp.name)/'meals.sqlite3') as db:
   for index,value in enumerate([53,54,70,180,181,250,251]):db.execute('INSERT INTO nightscout_readings VALUES (?,?)',(int((due-timedelta(hours=1,minutes=index)).timestamp()*1000),value))
  with worker.data_connection() as db:body=worker.weekly_body(db,due)
  for text in ['very low 14%','low 14%','in range 29%','high 29%','very high 14%','7 readings']:self.assertIn(text,body)
 def test_scheduler18_weekly_excludes_outside_trailing_seven_days(self):
  due=self.now.replace(day=28)
  with sqlite3.connect(Path(self.temp.name)/'meals.sqlite3') as db:
   for at in [due-timedelta(days=7,seconds=1),due,due+timedelta(seconds=1)]:db.execute('INSERT INTO nightscout_readings VALUES (?,120)',(int(at.timestamp()*1000),))
  with worker.data_connection() as db:self.assertIn('No glucose readings',worker.weekly_body(db,due))
 def test_scheduler19_no_readings_reports_missing_data(self):
  with worker.data_connection() as db:self.assertIn('No glucose readings',worker.weekly_body(db,self.now))
 def test_scheduler20_timezone_conversion_uses_cairo_due(self):self.assertEqual(len(self.generate(self.now.astimezone(timezone.utc))),1)
 def test_scheduler21_naive_time_rejected(self):
  with self.assertRaises(ValueError):self.generate(self.now.replace(tzinfo=None))
 def test_scheduler22_inbox_only_does_not_send_push(self):
  self.generate();sent=[];worker.dispatch(self.now,send=lambda *args:sent.append(args));self.assertFalse(sent);self.assertEqual(self.rows()[0]['status'],'inbox')
 def test_scheduler23_push_payload_and_success_state(self):
  self.enable();self.generate();sent=[];worker.dispatch(self.now,send=lambda sub,payload:sent.append(payload));self.assertEqual(len(sent),1);self.assertEqual(sent[0]['url'],'/?meal=breakfast');self.assertEqual(self.rows()[0]['status'],'sent')
 def test_scheduler24_expired_notification_is_not_sent(self):
  self.enable();self.generate();sent=[];worker.dispatch(self.now+timedelta(minutes=15),send=lambda *args:sent.append(args));self.assertFalse(sent);self.assertEqual(self.rows()[0]['status'],'expired')
 def test_scheduler25_delivery_retries_backoff_without_duplicate_rows(self):
  self.enable();self.generate()
  def fail(*_):raise RuntimeError('Synthetic provider outage')
  worker.dispatch(self.now,send=fail);row=self.rows()[0];self.assertEqual(row['attempts'],1);self.assertGreater(row['retry_at'],self.now.timestamp());worker.dispatch(self.now,send=fail);self.assertEqual(self.rows()[0]['attempts'],1)
 def test_scheduler26_provider_expired_subscription_disables_push(self):
  self.enable();self.generate()
  class Gone(Exception):response=type('Response',(),{'status_code':410})()
  def fail(*_):raise Gone()
  worker.dispatch(self.now,send=fail);self.assertFalse(store.inbox(self.id)['preferences']['push_enabled']);self.assertEqual(self.rows()[0]['status'],'expired')
 def test_scheduler27_logged_breakfast_during_grace_suppresses_new_reminder(self):self.meal(self.now+timedelta(minutes=2),'breakfast');self.assertEqual(self.generate(self.now+timedelta(minutes=3)),[])
 def test_scheduler28_logged_meal_before_retry_suppresses_delivery(self):
  self.enable();self.generate();self.meal(self.now+timedelta(minutes=2),'breakfast');sent=[];worker.dispatch(self.now+timedelta(minutes=3),send=lambda *args:sent.append(args));self.assertFalse(sent);self.assertEqual(self.rows()[0]['status'],'suppressed')
 def test_scheduler29_disabled_preferences_suppress_already_queued(self):
  self.enable();self.generate();store.register({'device_id':self.id,'push_enabled':True,'meals':False});sent=[];worker.dispatch(self.now,send=lambda *args:sent.append(args));self.assertFalse(sent);self.assertEqual(self.rows()[0]['status'],'suppressed')
 def test_scheduler30_sent_notifications_never_send_again(self):
  self.enable();self.generate();sent=[];worker.dispatch(self.now,send=lambda *args:sent.append(args));worker.dispatch(self.now+timedelta(seconds=1),send=lambda *args:sent.append(args));self.assertEqual(len(sent),1)
 def test_scheduler31_repeated_provider_failure_has_finite_retries(self):
  self.enable()
  with store.connection() as db:store.enqueue(db,self.id,'test','fixture','Fixture','Fixture body','/',self.now.timestamp(),(self.now+timedelta(hours=2)).timestamp())
  def fail(*_):raise RuntimeError('Synthetic outage')
  for minute in [0,5,10,15,20]:worker.dispatch(self.now+timedelta(minutes=minute),send=fail)
  self.assertEqual(self.rows()[0]['attempts'],5);self.assertEqual(self.rows()[0]['status'],'failed')
 def test_scheduler32_pause_after_queue_preserves_inbox_without_push(self):
  self.enable();self.generate();store.register({'device_id':self.id,'push_enabled':False});sent=[];worker.dispatch(self.now,send=lambda *args:sent.append(args));self.assertFalse(sent);self.assertEqual(self.rows()[0]['status'],'inbox');self.assertEqual(len(store.inbox(self.id)['notifications']),1)
 def test_scheduler33_weekly_push_opens_time_in_range_report(self):
  self.enable();due=self.now.replace(day=28);self.generate(due);sent=[];worker.dispatch(due,send=lambda sub,payload:sent.append(payload));weekly=[p for p in sent if 'weekly' in p['tag']];self.assertEqual(len(weekly),1);self.assertEqual(weekly[0]['url'],'/#report-range')
 def test_scheduler34_disabled_weekly_only_suppresses_weekly_delivery(self):
  self.enable();due=self.now.replace(day=28);self.generate(due);store.register({'device_id':self.id,'push_enabled':True,'weekly':False,'meals':True});sent=[];worker.dispatch(due,send=lambda sub,payload:sent.append(payload));self.assertEqual(len(sent),1);self.assertIn('breakfast',sent[0]['tag'])
if __name__=='__main__':unittest.main(verbosity=2)
