"""Isolated notification storage validation. No public pushes or saved health data."""
import base64
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import uuid
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import notification_store as store

def b64(data):return base64.urlsafe_b64encode(data).decode().rstrip('=')
def valid_sub():return {'endpoint':'https://fcm.googleapis.com/fcm/send/fixture','keys':{'p256dh':b64(bytes([4])+bytes(64)),'auth':b64(bytes(16))}}
class Storage(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.old=os.environ.get('HABITLY_STATE_DIR');os.environ['HABITLY_STATE_DIR']=self.temp.name;self.id=str(uuid.uuid4());self.other=str(uuid.uuid4())
 def tearDown(self):
  if self.old is None:os.environ.pop('HABITLY_STATE_DIR',None)
  else:os.environ['HABITLY_STATE_DIR']=self.old
  self.temp.cleanup()
 def register(self,**kwargs):return store.register({'device_id':self.id,**kwargs})
 def add(self,ident=None,kind='breakfast',day='2026-11-28'):
  with store.connection() as db:store.enqueue(db,ident or self.id,kind,day,'Fixture reminder','Fixture body','/?meal=breakfast',1800000000,1800000900)
 def test_storage01_invalid_device_rejected(self):
  for value in ['',None,'../../database','not-a-uuid']:
   with self.subTest(value=value),self.assertRaises(ValueError):store.device_id(value)
 def test_storage02_new_inbox_defaults_without_registration(self):
  result=store.inbox(self.id);self.assertFalse(result['registered']);self.assertEqual(result['notifications'],[]);self.assertEqual(result['preferences'],{'weekly':True,'meals':True,'push_enabled':False})
 def test_storage03_register_inbox_only_no_subscription(self):
  result=self.register();self.assertTrue(result['registered']);self.assertFalse(result['preferences']['push_enabled'])
 def test_storage04_preferences_boolean_validation(self):
  for field in ('weekly','meals','push_enabled'):
   with self.subTest(field=field),self.assertRaises(ValueError):self.register(**{field:'false'})
 def test_storage05_push_cannot_enable_without_subscription(self):
  with self.assertRaises(ValueError):self.register(push_enabled=True)
 def test_storage06_valid_push_subscription_and_preferences(self):
  result=self.register(push_enabled=True,subscription=valid_sub(),weekly=False);self.assertTrue(result['preferences']['push_enabled']);self.assertFalse(result['preferences']['weekly'])
 def test_storage07_disallow_local_and_untrusted_push_endpoints(self):
  for endpoint in ('http://fcm.googleapis.com/a','https://localhost/a','https://127.0.0.1/a','https://fcm.googleapis.com.evil.test/a','https://fcm.googleapis.com:444/a','https://user:pass@fcm.googleapis.com/a','https://fcm.googleapis.com/a#x'):
   sub=valid_sub();sub['endpoint']=endpoint
   with self.subTest(endpoint=endpoint),self.assertRaises(ValueError):store.subscription(sub)
 def test_storage08_subscription_key_size_validation(self):
  for field,value in [('p256dh',b64(bytes(65))),('p256dh','abc'),('auth',b64(bytes(15))),('auth','!!!!')]:
   sub=valid_sub();sub['keys'][field]=value
   with self.subTest(field=field,value=value),self.assertRaises(ValueError):store.subscription(sub)
 def test_storage09_enqueue_is_idempotent_per_device_kind_day(self):
  self.register();self.add();self.add();self.assertEqual(len(store.inbox(self.id)['notifications']),1)
 def test_storage10_inboxes_are_device_scoped(self):
  self.add();self.add(self.other);self.assertEqual(len(store.inbox(self.id)['notifications']),1);self.assertEqual(len(store.inbox(self.other)['notifications']),1)
 def test_storage11_mark_read_does_not_touch_other_device(self):
  self.add();self.add(self.other);foreign=store.inbox(self.other)['notifications'][0]['id'];store.mark_read({'device_id':self.id,'ids':[foreign]});self.assertIsNone(store.inbox(self.other)['notifications'][0]['read_at']);store.mark_read({'device_id':self.id,'all':True});self.assertIsNotNone(store.inbox(self.id)['notifications'][0]['read_at'])
 def test_storage12_empty_or_oversized_mark_selection_validation(self):
  for ids in ['bad',list(range(101))]:
   with self.subTest(ids_type=type(ids).__name__),self.assertRaises(ValueError):store.mark_read({'device_id':self.id,'ids':ids})
 def test_storage13_test_notification_requires_registered_device(self):
  with self.assertRaises(ValueError):store.test({'device_id':self.id})
 def test_storage14_test_notification_rate_limited(self):
  self.register();store.test({'device_id':self.id});self.assertEqual(len(store.inbox(self.id)['notifications']),1)
  with self.assertRaises(ValueError):store.test({'device_id':self.id})
 def test_storage15_explicit_meal_labels_update_and_validate(self):
  store.label_meal('meal-fixture','breakfast');self.assertEqual(store.labels()['meal-fixture'],'breakfast');store.label_meal('meal-fixture','snack');self.assertEqual(store.labels()['meal-fixture'],'snack')
  with self.assertRaises(ValueError):store.label_meal('meal-fixture','invalid')
 def test_storage16_preferences_preserve_subscription_when_omitted(self):
  self.register(push_enabled=True,subscription=valid_sub());self.register(push_enabled=True,weekly=False,meals=True)
  with store.connection() as db:sub=json.loads(db.execute('SELECT subscription FROM devices WHERE id=?',(self.id,)).fetchone()[0])
  self.assertEqual(sub,valid_sub());self.assertTrue(store.inbox(self.id)['preferences']['push_enabled'])
 def test_storage17_pause_keeps_subscription_for_resume(self):
  self.register(push_enabled=True,subscription=valid_sub());self.register(push_enabled=False)
  with store.connection() as db:self.assertIsNotNone(db.execute('SELECT subscription FROM devices WHERE id=?',(self.id,)).fetchone()[0])
 def test_storage18_schedule_uses_configured_timezone(self):
  old=os.environ.get('HABITLY_TIMEZONE');os.environ['HABITLY_TIMEZONE']='Africa/Cairo'
  try:self.assertEqual(store.config()['timezone'],'Africa/Cairo');self.assertEqual([item['at'] for item in store.config()['schedule']],['12:00','12:00','19:00','23:00'])
  finally:
   if old is None:os.environ.pop('HABITLY_TIMEZONE',None)
   else:os.environ['HABITLY_TIMEZONE']=old
if __name__=='__main__':unittest.main(verbosity=2)
