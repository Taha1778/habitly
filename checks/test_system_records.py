"""Isolated end-to-end checks: meals, activity, chat, InBody UI and API safety."""
import atexit,contextlib,datetime as dt,io,json,os,signal,sqlite3,subprocess,sys,tempfile,time,unittest,urllib.request,urllib.error,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
WORK=Path(tempfile.mkdtemp(prefix='habitly-system-'))
ENV={**os.environ,'HABITLY_PORT':'18969','HABITLY_BACKEND_URL':'http://127.0.0.1:18967','HABITLY_STATE_DIR':str(WORK/'state'),'INBODY_STATE_DIR':str(WORK/'state'),'MEAL_DATA_DIR':str(WORK/'data'),'HABITLY_HOT_RELOAD':'0'}
BASE='http://127.0.0.1:18969';PROCS=[];RESULTS=[];TIMES={};NOW='2026-11-27T12:00:00+02:00'
def cleanup():
 for proc in reversed(PROCS):
  if proc.poll() is None:proc.terminate()
 for proc in PROCS:
  try:proc.wait(timeout=8)
  except subprocess.TimeoutExpired:proc.kill()
atexit.register(cleanup)
def api(path,method='GET',body=None,headers=None):
 data=json.dumps(body).encode() if body is not None and not isinstance(body,bytes) else body
 h={'Origin':BASE,'Content-Type':'application/json',**(headers or {})}
 req=urllib.request.Request(BASE+path,data=data,method=method,headers=h)
 try:
  with urllib.request.urlopen(req,timeout=20) as r:return r.status,json.loads(r.read() or '{}')
 except urllib.error.HTTPError as e:return e.code,json.loads(e.read() or '{}')
def wait_server(url):
 for i in range(100):
  try:urllib.request.urlopen(url,timeout=1);return
  except Exception:time.sleep(.15)
 raise RuntimeError('Test server did not start')
def setUpModule():
 (WORK/'data').mkdir(parents=True)
 for cmd in [[sys.executable,str(ROOT/'backend/app.py'),'--host','127.0.0.1','--port','18967','--data-dir',str(WORK/'data')],[sys.executable,str(ROOT/'server.py')]]:
  PROCS.append(subprocess.Popen(cmd,cwd=ROOT,env=ENV,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL))
 wait_server('http://127.0.0.1:18967/api/meals');wait_server(BASE+'/api/inbody')
 for key in ['HABITLY_STATE_DIR','INBODY_STATE_DIR','MEAL_DATA_DIR','HABITLY_BACKEND_URL']:os.environ[key]=ENV[key]
 global engine
 import chat_engine as engine
 PROCS.append(subprocess.Popen([sys.executable,str(ROOT/'chat_worker.py')],cwd=ROOT,env=ENV,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL))
def tearDownModule():cleanup()
def meal(description='Isolated test meal'):
 status,result=api('/meals/api/meals','POST',{'description':description,'eaten_at':NOW,'total_weight_g':100});assert status==201,(status,result);return result['meal_id']
def workout():return {'title':'Isolated training','started_at':NOW,'duration_minutes':30,'body_weight_kg':70,'workouts':[{'name':'Squat','sets':3,'reps':10,'weight_kg':20,'notes':'Synthetic fixture'}]}
class MealChecks(unittest.TestCase):
 def setUp(self):self.ids=[]
 def tearDown(self):
  for rid in self.ids:api('/meals/api/meals/'+rid,'DELETE')
 def new(self,description='Isolated test meal'):
  rid=meal(description);self.ids.append(rid);return rid
 def row(self,rid):return next(r for r in api('/meals/api/meals')[1]['meals'] if r['meal_id']==rid)
 def test_01_create_and_read(self):
  rid=self.new();self.assertEqual(self.row(rid)['description'],'Isolated test meal')
 def test_02_edit_description(self):
  rid=self.new();self.assertEqual(api('/meals/api/meals/'+rid,'PUT',{'description':'Updated fixture'})[0],200);self.assertEqual(self.row(rid)['description'],'Updated fixture')
 def test_03_save_label_nutrition(self):
  rid=self.new();self.assertEqual(api('/meals/api/meals/'+rid,'PUT',{'carbs_g':25,'protein_g':3,'fat_g':1,'fiber_g':1,'calories_kcal':121})[0],200);self.assertEqual(self.row(rid)['carbs_g'],25)
 def test_04_weight_scales_nutrition(self):
  rid=self.new();api('/meals/api/meals/'+rid,'PUT',{'carbs_g':25,'calories_kcal':121});api('/meals/api/meals/'+rid,'PUT',{'total_weight_g':200});self.assertEqual((self.row(rid)['carbs_g'],self.row(rid)['calories_kcal']),(50,242))
 def test_05_explicit_dose_logs(self):
  rid=self.new();self.assertEqual(api('/meals/api/meals/'+rid,'PUT',{'insulin_dose_units':2})[0],200);self.assertEqual(self.row(rid)['insulin_dose_units'],2)
 def test_06_negative_weight_rejected(self):
  rid=self.new();self.assertEqual(api('/meals/api/meals/'+rid,'PUT',{'total_weight_g':-5})[0],400);self.assertEqual(self.row(rid)['total_weight_g'],100)
 def test_07_blank_description_rejected(self):self.assertEqual(api('/meals/api/meals','POST',{'description':'','eaten_at':NOW})[0],400)
 def test_08_csv_export_reflects_changes(self):
  rid=self.new('CSV fixture');api('/meals/api/meals/'+rid,'PUT',{'description':'Updated CSV fixture'});self.assertIn('Updated CSV fixture',(WORK/'data/meal-log.csv').read_text())
 def test_09_delete_removes_meal(self):
  rid=self.new();self.assertEqual(api('/meals/api/meals/'+rid,'DELETE')[0],200);self.assertFalse(any(r['meal_id']==rid for r in api('/meals/api/meals')[1]['meals']))
 def test_10_real_antigravity_nutrition_analysis(self):
  rid=self.new('100 g cooked white rice');start=time.monotonic();result=subprocess.run([sys.executable,'/opt/meal-logger/analyze_pending.py'],env={**ENV,'MEAL_MAX_PER_RUN':'1','MEAL_FIBER_BACKFILL_MAX':'0'},capture_output=True,text=True,timeout=180);self.assertEqual(result.returncode,0,result.stderr[-300:]);row=self.row(rid);self.assertNotEqual(row['estimate_status'],'pending');self.assertGreater(row['carbs_g'],0);TIMES['meal_analysis_seconds']=round(time.monotonic()-start,2)
class ActivityChecks(unittest.TestCase):
 def setUp(self):self.ids=[]
 def tearDown(self):
  for rid in self.ids:api('/meals/api/workouts/'+rid,'DELETE')
 def new(self):
  status,out=api('/meals/api/workouts','POST',workout());self.assertEqual(status,200);rid=out['session']['session_id'];self.ids.append(rid);return rid
 def row(self,rid):return next(r for r in api('/meals/api/workouts')[1]['sessions'] if r['session_id']==rid)
 def test_01_save_and_read_session(self):self.assertEqual(self.row(self.new())['title'],'Isolated training')
 def test_02_exercises_persist(self):self.assertEqual(self.row(self.new())['workouts'][0]['sets'],3)
 def test_03_edit_title_preserves_exercises(self):
  rid=self.new();payload=workout();payload.update(session_id=rid,title='Updated training');api('/meals/api/workouts','POST',payload);self.assertEqual(self.row(rid)['title'],'Updated training');self.assertEqual(self.row(rid)['workouts'][0]['reps'],10)
 def test_04_invalid_duration_rejected(self):
  payload=workout();payload['duration_minutes']=0;self.assertEqual(api('/meals/api/workouts','POST',payload)[0],400)
 def test_05_invalid_body_weight_rejected(self):
  payload=workout();payload['body_weight_kg']=0;self.assertEqual(api('/meals/api/workouts','POST',payload)[0],400)
 def test_06_invalid_sets_rejected(self):
  payload=workout();payload['workouts'][0]['sets']=0;self.assertEqual(api('/meals/api/workouts','POST',payload)[0],400)
 def test_07_empty_exercises_rejected(self):
  payload=workout();payload['workouts']=[];self.assertEqual(api('/meals/api/workouts','POST',payload)[0],400)
 def test_08_delete_session_removes_exercises(self):
  rid=self.new();api('/meals/api/workouts/'+rid,'DELETE');self.assertFalse(any(r['session_id']==rid for r in api('/meals/api/workouts')[1]['sessions']))
 def test_09_nutrition_targets_roundtrip(self):
  old=api('/meals/api/targets')[1]['targets'];status,_=api('/meals/api/targets','POST',{'carbs_g':200,'protein_g':140,'fat_g':70,'fiber_g':28});self.assertEqual(status,200);self.assertEqual(api('/meals/api/targets')[1]['targets']['protein_g'],140);api('/meals/api/targets','POST',old)
 def test_10_invalid_targets_do_not_replace(self):
  old=api('/meals/api/targets')[1]['targets'];self.assertEqual(api('/meals/api/targets','POST',{'carbs_g':-1,'protein_g':140,'fat_g':70})[0],400);self.assertEqual(api('/meals/api/targets')[1]['targets'],old)
class ApiSafetyChecks(unittest.TestCase):
 def test_01_missing_origin_rejected(self):
  req=urllib.request.Request(BASE+'/api/inbody',data=b'{}',headers={'Content-Type':'application/json'});
  with self.assertRaises(urllib.error.HTTPError) as error:urllib.request.urlopen(req)
  self.assertEqual(error.exception.code,403)
 def test_02_foreign_origin_rejected(self):self.assertEqual(api('/api/inbody','POST',{},headers={'Origin':'https://example.com'})[0],403)
 def test_03_malformed_json_rejected(self):self.assertEqual(api('/api/inbody','POST',b'{oops')[0],400)
 def test_04_unknown_body_fields_rejected(self):self.assertEqual(api('/api/inbody','POST',{'execute':'DELETE FROM meals'})[0],400)
 def test_05_invalid_record_id_rejected(self):self.assertEqual(api('/api/inbody/not-a-uuid','DELETE')[0],400)
 def test_06_sql_writes_rejected(self):
  with self.assertRaises(sqlite3.DatabaseError):engine.read_database('DELETE FROM meals')
 def test_07_sql_attach_rejected(self):
  with self.assertRaises(sqlite3.DatabaseError):engine.read_database("ATTACH DATABASE '/tmp/evil' AS evil")
 def test_08_sql_reads_remain_bounded(self):
  result=engine.read_database('WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM n WHERE x<1000) SELECT x FROM n');self.assertEqual(len(result['rows']),100);self.assertTrue(result['truncated'])
 def test_09_api_responses_are_not_cached(self):
  with urllib.request.urlopen(BASE+'/api/inbody') as r:self.assertIn('no-store',r.headers['Cache-Control']);self.assertIn("frame-ancestors 'none'",r.headers['Content-Security-Policy'])
 def test_10_report_path_traversal_rejected(self):self.assertEqual(api('/api/inbody/reports/..%2F..%2Fetc%2Fpasswd')[0],400)
class ChatChecks(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.conv=str(uuid.uuid4());cls.body_id=None
 def done(self,text,conversation=None):
  start=time.monotonic();conv=conversation or self.conv;status,out=api('/api/chat','POST',{'conversation_id':conv,'client_id':str(uuid.uuid4()),'message':text});self.assertEqual(status,202);end=time.monotonic()+180
  while time.monotonic()<end:
   rows=api('/api/chat?conversation_id='+conv)[1]['messages'];row=next(r for r in rows if r['id']==out['id'])
   if row['status'] in ('done','failed'):
    self.assertEqual(row['status'],'done',row['reply']);TIMES[text[:45]]=round(time.monotonic()-start,2);return row
   time.sleep(.25)
  self.fail('Antigravity reply timed out')
 def test_01_real_readonly_reply(self):
  row=self.done('Reply with exactly Ready. Do not query or change any records.');self.assertEqual(row['reply'].lower().strip().rstrip('.'),'ready');self.assertEqual(row['changes'],[])
 def test_02_real_inbody_create(self):
  row=self.done('Create a new InBody assessment for 2026-11-20 at 12:00 Cairo time. Weight 80 kg, skeletal muscle mass 32 kg, body fat 20 percent. Notes: isolated Antigravity fixture. Save these exact values, no estimates.');self.assertEqual(row['changes'][0]['kind'],'create_inbody');self.__class__.body_id=row['changes'][0]['record_id'];saved=engine.inbody_store.get(self.body_id);self.assertEqual(saved['metrics']['weight_kg'],80)
 def test_03_real_inbody_update(self):
  self.assertIsNotNone(self.body_id);row=self.done('Update the InBody assessment with ID '+self.body_id+' to weight 79 kg. Keep all other measurements unchanged.');self.assertEqual(row['changes'][0]['kind'],'update_inbody');saved=engine.inbody_store.get(self.body_id);self.assertEqual(saved['metrics']['weight_kg'],79);self.assertEqual(saved['metrics']['skeletal_muscle_mass_kg'],32)
 def test_04_real_inbody_history_query(self):
  row=self.done('What weight is saved in my InBody assessment with ID '+self.body_id+'? Answer with the number and kg. Do not make any changes.');self.assertIn('79',row['reply']);self.assertEqual(row['changes'],[])
 def test_05_real_inbody_delete(self):
  row=self.done('Delete only the isolated InBody assessment with ID '+self.body_id+'.');self.assertEqual(row['changes'][0]['kind'],'delete_inbody');self.assertFalse(any(r['id']==self.body_id for r in api('/api/inbody')[1]['assessments']))
 def test_06_duplicate_submission_is_idempotent(self):
  conv,client=str(uuid.uuid4()),str(uuid.uuid4());payload={'conversation_id':conv,'client_id':client,'message':'Reply with Ready. No changes.'};a=api('/api/chat','POST',payload);b=api('/api/chat','POST',payload);self.assertEqual(a[1]['id'],b[1]['id'])
 def test_07_conversation_history_is_scoped(self):self.assertEqual(api('/api/chat?conversation_id='+str(uuid.uuid4()))[1]['messages'],[])
 def test_08_invalid_message_rejected(self):self.assertEqual(api('/api/chat','POST',{'conversation_id':self.conv,'client_id':str(uuid.uuid4()),'message':''})[0],400)
 def test_09_unsafe_mutation_retry_blocked(self):
  conv=str(uuid.uuid4());rid=str(uuid.uuid4());now=engine.stamp()
  with engine.connect() as db:db.execute("INSERT INTO chat_jobs(id,conversation_id,client_id,message,status,created_at,updated_at,mutation_started) VALUES(?,?,?,'test','failed',?,?,1)",(rid,conv,str(uuid.uuid4()),now,now))
  self.assertEqual(api('/api/chat/retry','POST',{'conversation_id':conv,'job_id':rid})[0],400)
 def test_10_changes_have_before_after_audit(self):
  with engine.connect() as db:rows=db.execute("SELECT kind,before_json,after_json FROM chat_changes WHERE record_id=?",(self.body_id,)).fetchall()
  self.assertEqual({r['kind'] for r in rows},{'create_inbody','update_inbody','delete_inbody'});updated=next(r for r in rows if r['kind']=='update_inbody');self.assertEqual(json.loads(updated['before_json'])['metrics']['weight_kg'],80);self.assertEqual(json.loads(updated['after_json'])['metrics']['weight_kg'],79)
class InBodyUiChecks(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  from playwright.sync_api import sync_playwright
  cls.p=sync_playwright().start();cls.browser=cls.p.chromium.launch(headless=True,args=['--no-sandbox']);cls.page=cls.browser.new_page(viewport={'width':390,'height':844});cls.errors=[];cls.page.on('pageerror',lambda e:cls.errors.append(str(e)));cls.page.route('**/api/app-version',lambda route:route.fulfill(status=200,content_type='application/json',body='{"files":{}}'));cls.page.goto(BASE,wait_until='networkidle');cls.page.locator('.page-tab[data-page="inbody"]').click();cls.page.locator('#body-add-manual').wait_for(state='visible');cls.page.wait_for_timeout(300)
 @classmethod
 def tearDownClass(cls):cls.browser.close();cls.p.stop()
 def until(self,fn):
  end=time.monotonic()+10
  while time.monotonic()<end:
   if fn():return
   time.sleep(.1)
  self.fail('UI state timed out')
 def test_01_empty_state_is_truthful(self):self.assertTrue(self.page.locator('#body-empty').is_visible());self.assertFalse(self.page.locator('#body-dashboard').is_visible())
 def test_02_manual_save_through_ui_and_database(self):
  p=self.page;p.locator('#body-add-manual').click();p.locator('#body-form-date').fill('2026-11-01T12:00');p.locator('#body-field-weight_kg').fill('80');p.locator('#body-field-skeletal_muscle_mass_kg').fill('32');p.locator('#body-field-body_fat_percent').fill('20');p.locator('#body-form-save').click();self.until(lambda:p.locator('#body-dashboard').is_visible());self.assertEqual(api('/api/inbody')[1]['assessments'][0]['metrics']['weight_kg'],80)
 def test_03_chart_selects_historical_point(self):
  status,out=api('/api/inbody','POST',{'assessed_at':'2026-11-15T12:00:00+02:00','metrics':{'weight_kg':79,'skeletal_muscle_mass_kg':33,'body_fat_percent':19,'left_arm_lean_kg':2.8,'right_arm_lean_kg':2.9,'trunk_lean_kg':25,'left_leg_lean_kg':9,'right_leg_lean_kg':9.1}});self.assertEqual(status,201);self.page.locator('.page-tab[data-page="inbody"]').click();self.until(lambda:self.page.locator('#body-trend circle').count()==2);self.page.locator('#body-trend circle').first.click();self.assertIn('80',self.page.locator('#body-trend-value').inner_text())
 def test_04_slider_switches_assessment(self):
  slider=self.page.locator('#body-date-slider');slider.focus();slider.press('End');self.assertIn('79',self.page.locator('#body-trend-value').inner_text())
 def test_05_metric_selector_changes_graph_units(self):
  self.page.locator('#body-trend-metric').select_option('body_fat_percent');self.assertIn('%',self.page.locator('#body-trend-value').inner_text())
 def test_06_body_segment_updates_detail(self):
  self.page.locator('#body-map [data-segment="left_arm"]').click();self.assertIn('2.8 kg',self.page.locator('#body-segment-detail').inner_text())
 def test_07_missing_segment_value_is_not_zero(self):
  self.page.locator('#body-segment-type').select_option('fat');self.assertIn('does not include fat mass',self.page.locator('#body-segment-detail').inner_text());self.assertIn('Not recorded',self.page.locator('#body-segment-list').inner_text())
 def test_08_history_expands_all_saved_metrics(self):
  self.page.locator('.body-record summary').first.evaluate('(e)=>e.scrollIntoView({block:"center",behavior:"instant"})');self.page.locator('.body-record summary').first.click();self.assertIn('Skeletal muscle mass',self.page.locator('.body-record').first.inner_text())
 def test_09_ask_antigravity_prefills_without_sending(self):
  self.page.locator('#body-ask').click();self.assertEqual(self.page.evaluate('document.body.dataset.page'),'chat');self.assertIn('InBody',self.page.locator('#chat-input').input_value());self.assertEqual(self.page.locator('.chat-message.user').count(),0)
 def test_10_mobile_desktop_layout_and_no_js_errors(self):
  self.page.locator('.page-tab[data-page="inbody"]').click();self.assertFalse(self.page.evaluate('document.documentElement.scrollWidth>innerWidth'));self.page.screenshot(path=str(ROOT/'.impeccable/review/inbody-populated-mobile.png'));self.page.set_viewport_size({'width':1280,'height':900});self.assertFalse(self.page.evaluate('document.documentElement.scrollWidth>innerWidth'));self.page.screenshot(path=str(ROOT/'.impeccable/review/inbody-populated-desktop.png'));self.assertEqual(self.errors,[])
class ReportResult(unittest.TextTestResult):
 def addSuccess(self,test):super().addSuccess(test);RESULTS.append({'test':test.id(),'status':'passed'})
 def addFailure(self,test,err):super().addFailure(test,err);RESULTS.append({'test':test.id(),'status':'failed','detail':self._exc_info_to_string(err,test)})
 def addError(self,test,err):super().addError(test,err);RESULTS.append({'test':test.id(),'status':'error','detail':self._exc_info_to_string(err,test)})
if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2,resultclass=ReportResult).run(unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__]));report=ROOT/'.impeccable/review/system';report.mkdir(parents=True,exist_ok=True);(report/'records-chat-inbody-ui-results.json').write_text(json.dumps({'results':RESULTS,'timings':TIMES,'isolated_data_dir':str(WORK)},indent=2));sys.exit(not result.wasSuccessful())
