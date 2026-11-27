"""Configuration/privacy tests use fictional values and never print environment values."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import runtime_config as config

class Configuration(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/'.env'
 def tearDown(self):self.temp.cleanup()
 def load(self,text,env=None):
  self.path.write_text(text)
  with patch.dict(os.environ,env or {},clear=True):
   names=config.load_env(self.path);return dict(os.environ),names
 def test_01_missing_env_is_optional(self):
  self.assertEqual(config.load_env(self.path),[])
 def test_02_process_environment_wins(self):
  values,names=self.load('HABITLY_PORT=1000',{'HABITLY_PORT':'2000'})
  self.assertEqual(values['HABITLY_PORT'],'2000');self.assertEqual(names,[])
 def test_03_values_with_spaces_and_comments(self):
  values,names=self.load('TITLE="Fictional test app" # ignored\nEMPTY=\n')
  self.assertEqual(values,{'TITLE':'Fictional test app','EMPTY':''})
 def test_04_export_and_blank_lines(self):
  values,names=self.load('# Test only\n\nexport TEST_VALUE=example\n');self.assertEqual(names,['TEST_VALUE'])
 def test_05_shell_substitution_is_literal(self):
  values,names=self.load("TEST_VALUE='$(touch /not-executed) `id` ${HOME}'\n")
  self.assertEqual(values['TEST_VALUE'],'$(touch /not-executed) `id` ${HOME}')
 def test_06_invalid_setting_does_not_leak_value(self):
  self.path.write_text('INVALID-KEY=FICTIONAL_PRIVATE_VALUE')
  with self.assertRaises(ValueError) as caught:config.load_env(self.path)
  self.assertNotIn('FICTIONAL_PRIVATE_VALUE',str(caught.exception))
 def test_07_bad_quoting_rejected_without_value(self):
  self.path.write_text('TEST_SECRET="FICTIONAL_PRIVATE_VALUE')
  with self.assertRaises(ValueError) as caught:config.load_env(self.path)
  self.assertNotIn('FICTIONAL_PRIVATE_VALUE',str(caught.exception))
 def test_08_timezone_defaults_to_utc(self):
  with patch.dict(os.environ,{},clear=True):self.assertEqual(config.timezone_name(),'UTC')
 def test_09_timezone_can_use_fractional_offset_region(self):
  with patch.dict(os.environ,{'HABITLY_TIMEZONE':'Asia/Kolkata'},clear=True):self.assertEqual(config.timezone_name(),'Asia/Kolkata')
 def test_10_invalid_timezone_fails_explicitly(self):
  with patch.dict(os.environ,{'HABITLY_TIMEZONE':'Invalid/Timezone'},clear=True):
   with self.assertRaises(Exception):config.timezone_name()
 def test_11_data_path_is_portable_and_overridable(self):
  with patch.dict(os.environ,{},clear=True):self.assertEqual(config.data_dir(),Path.home()/'.local/share/habitly')
  with patch.dict(os.environ,{'MEAL_DATA_DIR':self.temp.name},clear=True):self.assertEqual(config.data_dir(),Path(self.temp.name))
 def test_12_loader_has_no_secret_logging(self):
  output=io.StringIO()
  with contextlib.redirect_stdout(output),contextlib.redirect_stderr(output):self.load('TEST_SECRET=FICTIONAL_PRIVATE_VALUE')
  self.assertEqual(output.getvalue(),'')
 def test_13_git_ignores_private_runtime_artifacts(self):
  paths=['.env','.env.production','data/meals.sqlite3','state/inbody/report.jpg','photos/meal.png','.impeccable/review/screen.png','models/model.bin','.gemini/auth.json','backup.sqlite3-wal','backups/export.csv','.voice-venv/bin/python']
  # Use a throwaway repository so this check also runs before source git init.
  repo=Path(self.temp.name)/'git';repo.mkdir();subprocess.run(['git','init','-q',str(repo)],check=True)
  (repo/'.gitignore').write_text((ROOT/'.gitignore').read_text())
  result=subprocess.run(['git','check-ignore','--no-index','--stdin'],cwd=repo,input='\n'.join(paths)+'\n',text=True,capture_output=True)
  self.assertEqual(set(result.stdout.splitlines()),set(paths))
  example=subprocess.run(['git','check-ignore','--no-index','.env.example'],cwd=repo,capture_output=True);self.assertNotEqual(example.returncode,0)
 def test_14_owned_source_has_no_machine_specific_deployment_strings(self):
  files=['automation/antigravity_runner.py','chat_engine.py','inbody_store.py','inbody_worker.py','voice_server.py','checks/test_voice_navigation.py','checks/test_glucose_reports.py','checks/test_inbody_hot_reload.py']
  for name in files:
   source=(ROOT/name).read_text()
   self.assertNotIn('/home/ubuntu',source,name);self.assertNotIn('trycloudflare.com',source,name);self.assertNotIn('Africa/Cairo',source,name)

if __name__=='__main__':
 suite=unittest.defaultTestLoader.loadTestsFromTestCase(Configuration)
 class Result(unittest.TextTestResult):
  outcomes=[]
  def addSuccess(self,test):super().addSuccess(test);self.outcomes.append({'name':test._testMethodName,'status':'passed'})
  def addFailure(self,test,error):super().addFailure(test,error);self.outcomes.append({'name':test._testMethodName,'status':'failed'})
  def addError(self,test,error):super().addError(test,error);self.outcomes.append({'name':test._testMethodName,'status':'failed'})
 result=unittest.TextTestRunner(verbosity=2,resultclass=Result).run(suite)
 output=ROOT/'.impeccable/review/configuration';output.mkdir(parents=True,exist_ok=True);(output/'results.json').write_text(json.dumps(result.outcomes,indent=2))
 sys.exit(0 if result.wasSuccessful() else 1)
