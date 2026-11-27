"""Isolated HTTP gateway integration; fictional meals and notification devices only."""
import http.client,json,os,sys,tempfile,threading,unittest,uuid
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import server
import notification_store as store
class Backend(BaseHTTPRequestHandler):
 records={};fail=False
 def log_message(self,*args):pass
 def do_GET(self):self.answer({'meals':list(self.records.values())})
 def do_POST(self):
  body=self.rfile.read(int(self.headers.get('Content-Length','0')))
  if self.fail:return self.answer({'error':'Fictional backend failure'},400)
  ident=str(uuid.uuid4());record={'meal_id':ident,'description':'Fictional meal'};self.records[ident]=record;self.answer(record)
 def do_PUT(self):
  self.rfile.read(int(self.headers.get('Content-Length','0')));self.answer({'meal_id':self.path.rsplit('/',1)[1]})
 def answer(self,data,status=200):
  body=json.dumps(data).encode();self.send_response(status);self.send_header('Content-Length',str(len(body)));self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(body)
class Gateway(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.temp=tempfile.TemporaryDirectory();cls.env=patch.dict(os.environ,{'HABITLY_STATE_DIR':cls.temp.name,'HABITLY_TIMEZONE':'UTC'});cls.env.start()
  cls.backend=ThreadingHTTPServer(('127.0.0.1',0),Backend);threading.Thread(target=cls.backend.serve_forever,daemon=True).start()
  cls.target=patch.object(server,'BACKEND',urlsplit(f'http://127.0.0.1:{cls.backend.server_port}'));cls.target.start()
  cls.http=ThreadingHTTPServer(('127.0.0.1',0),server.Handler);threading.Thread(target=cls.http.serve_forever,daemon=True).start()
  cls.origin=f'http://127.0.0.1:{cls.http.server_port}'
 @classmethod
 def tearDownClass(cls):
  cls.http.shutdown();cls.http.server_close();cls.backend.shutdown();cls.backend.server_close();cls.target.stop();cls.env.stop();cls.temp.cleanup()
 def setUp(self):self.ident=str(uuid.uuid4())
 def api(self,path,method='GET',body=None,headers=None):
  default={'Origin':self.origin,'Content-Type':'application/json'};default.update(headers or {})
  raw=body if isinstance(body,bytes) else json.dumps(body).encode() if body is not None else None
  conn=http.client.HTTPConnection('127.0.0.1',self.http.server_port,timeout=5);conn.request(method,path,body=raw,headers=default);r=conn.getresponse();data=r.read();conn.close()
  try:data=json.loads(data)
  except ValueError:pass
  return r.status,data
 def register(self):return self.api('/api/notifications/device','POST',{'device_id':self.ident,'weekly':True,'meals':True,'push_enabled':False})
 def test_01_configuration_exposes_timezone_and_schedule_without_private_keys(self):
  status,data=self.api('/api/notifications/config');self.assertEqual(status,200);self.assertEqual(data['timezone'],'UTC');self.assertNotIn('private_key',data);self.assertEqual(len(data['schedule']),4)
 def test_02_register_device_preferences(self):
  status,data=self.register();self.assertEqual(status,200);self.assertTrue(data['registered']);self.assertFalse(data['preferences']['push_enabled'])
 def test_03_inbox_loads_registered_device(self):
  self.register();status,data=self.api('/api/notifications?device_id='+self.ident);self.assertEqual(status,200);self.assertTrue(data['registered'])
 def test_04_malformed_device_id_rejected(self):self.assertEqual(self.api('/api/notifications?device_id=bad')[0],400)
 def test_05_cross_origin_write_rejected(self):self.assertEqual(self.api('/api/notifications/device','POST',{'device_id':self.ident},headers={'Origin':'https://unrelated.test'})[0],403)
 def test_06_array_json_rejected(self):self.assertEqual(self.api('/api/notifications/device','POST',[])[0],400)
 def test_07_oversized_json_rejected(self):self.assertEqual(self.api('/api/notifications/device','POST',{'device_id':self.ident,'padding':'x'*12001})[0],400)
 def test_08_push_enable_requires_browser_subscription(self):self.assertEqual(self.api('/api/notifications/device','POST',{'device_id':self.ident,'push_enabled':True})[0],400)
 def test_09_test_notification_appears_in_inbox(self):
  self.register();self.assertEqual(self.api('/api/notifications/test','POST',{'device_id':self.ident})[0],200);_,data=self.api('/api/notifications?device_id='+self.ident);self.assertEqual(data['notifications'][0]['kind'],'test')
 def test_10_mark_read_updates_only_owned_inbox(self):
  self.register();self.api('/api/notifications/test','POST',{'device_id':self.ident});_,data=self.api('/api/notifications?device_id='+self.ident);ident=data['notifications'][0]['id']
  self.assertEqual(self.api('/api/notifications/read','POST',{'device_id':str(uuid.uuid4()),'ids':[ident]})[0],200)
  _,data=self.api('/api/notifications?device_id='+self.ident);self.assertIsNone(data['notifications'][0]['read_at'])
  self.api('/api/notifications/read','POST',{'device_id':self.ident,'all':True});_,data=self.api('/api/notifications?device_id='+self.ident);self.assertIsNotNone(data['notifications'][0]['read_at'])
 def test_11_test_notification_rate_limit(self):
  self.register();self.api('/api/notifications/test','POST',{'device_id':self.ident});self.assertEqual(self.api('/api/notifications/test','POST',{'device_id':self.ident})[0],400)
 def test_12_invalid_meal_category_never_reaches_backend(self):self.assertEqual(self.api('/meals/api/meals','POST',{'description':'Test','meal_type':'invalid'})[0],400)
 def test_13_json_meal_category_persists_and_merges_on_read(self):
  status,data=self.api('/meals/api/meals','POST',{'description':'Test','meal_type':'breakfast'});self.assertEqual(status,200);self.assertEqual(store.labels()[data['meal_id']],'breakfast')
  _,listing=self.api('/meals/api/meals');record=next(r for r in listing['meals'] if r['meal_id']==data['meal_id']);self.assertEqual(record['meal_type'],'breakfast')
 def test_14_multipart_meal_category_persists(self):
  body=b'--test-boundary\r\nContent-Disposition: form-data; name="meal_type"\r\n\r\nlunch\r\n--test-boundary--\r\n'
  status,data=self.api('/meals/api/meals','POST',body,{'Content-Type':'multipart/form-data; boundary=test-boundary'});self.assertEqual(status,200);self.assertEqual(store.labels()[data['meal_id']],'lunch')
 def test_15_backend_failure_does_not_create_meal_category(self):
  before=store.labels();Backend.fail=True
  try:self.assertEqual(self.api('/meals/api/meals','POST',{'meal_type':'dinner'})[0],400)
  finally:Backend.fail=False
  self.assertEqual(store.labels(),before)
if __name__=='__main__':
 class Result(unittest.TextTestResult):
  outcomes=[]
  def addSuccess(self,test):super().addSuccess(test);self.outcomes.append({'name':test._testMethodName,'status':'passed'})
  def addFailure(self,test,error):super().addFailure(test,error);self.outcomes.append({'name':test._testMethodName,'status':'failed'})
  def addError(self,test,error):super().addError(test,error);self.outcomes.append({'name':test._testMethodName,'status':'failed'})
 result=unittest.TextTestRunner(verbosity=2,resultclass=Result).run(unittest.defaultTestLoader.loadTestsFromTestCase(Gateway))
 out=ROOT/'.impeccable/review/notifications';out.mkdir(parents=True,exist_ok=True);(out/'gateway-results.json').write_text(json.dumps(result.outcomes,indent=2));sys.exit(0 if result.wasSuccessful() else 1)
