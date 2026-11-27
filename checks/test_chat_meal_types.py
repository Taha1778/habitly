"""Meal category integration checks: isolated real metadata DB and mocked meal API."""
import json,os,sqlite3,sys,tempfile,unittest,uuid
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import chat_engine as engine
import notification_store as notifications
class MealTypes(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.records={};self.calls=[]
  self.env=patch.dict(os.environ,{'HABITLY_STATE_DIR':str(self.root)});self.env.start()
  self.state=patch.object(engine,'STATE',self.root);self.state.start()
  self.api=patch.object(engine,'api',self.backend);self.api.start()
 def tearDown(self):self.api.stop();self.state.stop();self.env.stop();self.temp.cleanup()
 def backend(self,method,path,body=None):
  self.calls.append((method,path,body))
  if method=='GET':return {'meals':list(self.records.values())}
  if method=='POST':
   ident=str(uuid.uuid4());self.records[ident]={'meal_id':ident,**body};return dict(self.records[ident])
  ident=path.rsplit('/',1)[1]
  if method=='PUT':self.records[ident].update(body);return dict(self.records[ident])
  if method=='DELETE':self.records.pop(ident);return {'deleted':True}
 def action(self,kind='create_meal',ident='',**changes):
  if kind=='create_meal':changes={'description':'Fictional oatmeal','eaten_at':'2026-01-01T12:00:00Z',**changes}
  return engine.apply(engine.prepare({'kind':kind,'record_id':ident,'changes_json':json.dumps(changes)}),'test-job')
 def test_01_chat_created_breakfast_labels_real_metadata(self):
  record=self.action(meal_type='breakfast');self.assertEqual(notifications.labels()[record['record_id']],'breakfast')
 def test_02_chat_created_lunch_labels_real_metadata(self):
  record=self.action(meal_type='lunch');self.assertEqual(notifications.labels()[record['record_id']],'lunch')
 def test_03_chat_created_dinner_labels_real_metadata(self):
  record=self.action(meal_type='dinner');self.assertEqual(notifications.labels()[record['record_id']],'dinner')
 def test_04_missing_meal_category_defaults_auto(self):
  record=self.action();self.assertEqual(notifications.labels()[record['record_id']],'auto')
 def test_05_category_only_edit_skips_unsupported_backend_field(self):
  record=self.action();self.calls.clear();self.action('update_meal',record['record_id'],meal_type='snack')
  self.assertEqual(notifications.labels()[record['record_id']],'snack');self.assertFalse(any(method=='PUT' for method,_,_ in self.calls))
 def test_06_regular_edit_preserves_meal_category(self):
  record=self.action(meal_type='breakfast');self.action('update_meal',record['record_id'],description='Fictional toast');self.assertEqual(notifications.labels()[record['record_id']],'breakfast')
 def test_07_delete_removes_category_after_meal_deleted(self):
  record=self.action(meal_type='lunch');self.action('delete_meal',record['record_id']);self.assertNotIn(record['record_id'],notifications.labels())
 def test_08_invalid_categories_rejected_before_api_write(self):
  for value in ['unknown',None,True,42]:
   with self.assertRaises(ValueError):self.action(meal_type=value)
  self.assertEqual(self.calls,[])
 def test_09_metadata_does_not_reach_meal_backend(self):
  self.action(meal_type='breakfast',carbs_g=25)
  self.assertTrue(all('meal_type' not in (body or {}) for _,_,body in self.calls))
 def test_10_chat_audit_includes_saved_meal_category(self):
  record=self.action(meal_type='dinner')
  with engine.connect() as db:after=json.loads(db.execute('SELECT after_json FROM chat_changes WHERE record_id=?',(record['record_id'],)).fetchone()[0])
  self.assertEqual(after['meal_type'],'dinner')
 def test_11_snapshot_includes_meal_category(self):
  record=self.action(meal_type='breakfast');path=self.root/'meals.sqlite3'
  with sqlite3.connect(path) as db:
   db.executescript('CREATE TABLE meals(meal_id,description,eaten_at,total_weight_g,carbs_g,protein_g,fat_g,fiber_g,calories_kcal,estimate_status,insulin_dose_units);CREATE TABLE workout_sessions(session_id,title,started_at,duration_minutes,body_weight_kg,calories_burned_kcal);CREATE TABLE daily_targets(id,carbs_g);')
   db.execute('INSERT INTO meals(meal_id,description,eaten_at) VALUES(?,?,?)',(record['record_id'],'Fictional oatmeal','2026-01-01T12:00:00Z'))
  with patch.object(engine,'DATA',path),patch.object(engine.inbody_store,'listing',return_value={'assessments':[],'fields':[],'imports':[]}):result=engine.snapshot()
  self.assertEqual(result['recent_meals'][0]['meal_type'],'breakfast')
if __name__=='__main__':
 class Result(unittest.TextTestResult):
  outcomes=[]
  def addSuccess(self,test):super().addSuccess(test);self.outcomes.append({'name':test._testMethodName,'status':'passed'})
  def addFailure(self,test,error):super().addFailure(test,error);self.outcomes.append({'name':test._testMethodName,'status':'failed'})
  def addError(self,test,error):super().addError(test,error);self.outcomes.append({'name':test._testMethodName,'status':'failed'})
 result=unittest.TextTestRunner(verbosity=2,resultclass=Result).run(unittest.defaultTestLoader.loadTestsFromTestCase(MealTypes))
 out=ROOT/'.impeccable/review/notifications';out.mkdir(parents=True,exist_ok=True);(out/'chat-meal-types-results.json').write_text(json.dumps(result.outcomes,indent=2));sys.exit(0 if result.wasSuccessful() else 1)
