"""Isolated nutrition runner/launcher checks, without provider calls or health records."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'automation'))
import antigravity_runner as runner
import nutri_mcp_launcher as launcher
SCHEMA={'type':'object','additionalProperties':False,'required':['ok'],'properties':{'ok':{'type':'boolean'}}}
class Nutrition(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.folder=Path(self.temp.name)
  self.env=patch.dict(os.environ,{'MEAL_DATA_DIR':self.temp.name,'HABITLY_NUTRI_MCP_ENABLED':'1','HABITLY_NUTRI_SKILL_PATH':str(ROOT/'.agents/skills/nutri-mcp/SKILL.md')});self.env.start()
  self.home=patch.object(Path,'home',return_value=self.folder);self.home.start();self.commands=[]
 def tearDown(self):self.home.stop();self.env.stop();self.temp.cleanup()
 def process(self,*args,**kwargs):
  self.commands.append((args,kwargs))
  parent=self
  class Process:
   returncode=0
   def communicate(self,message,timeout):
    parent.message=json.loads(message)['message']['content'];parent.workspace=json.loads((Path(kwargs['cwd'])/'.agents/mcp_config.json').read_text()) if (Path(kwargs['cwd'])/'.agents/mcp_config.json').exists() else None
    return json.dumps({'event':'result','result':{'status':'SUCCESS','structured_output':{'ok':True}}}),' '
  return Process()
 def run_job(self,nutrition=True):
  with patch.object(runner.subprocess,'Popen',side_effect=self.process):return runner.run_antigravity('Synthetic food',SCHEMA,nutrition=nutrition)
 def settings(self):
  args=self.commands[-1][0][0];return json.loads(args[args.index('--settings')+1])
 def test_01_non_nutrition_keeps_all_mcp_denied(self):self.run_job(False);self.assertIn('mcp(*)',self.settings()['permissions']['deny']);self.assertIsNone(self.workspace)
 def test_02_nutrition_allows_only_verified_tools(self):self.run_job();self.assertEqual(self.settings()['permissions']['allow'],['mcp(nutri-mcp/'+name+')' for name in ['searchFoods','getFoodNutrition','analyzeRecipe','lookupProductBarcode']])
 def test_03_other_global_servers_remain_denied(self):
  config=self.folder/'.gemini/config';config.mkdir(parents=True);(config/'mcp_config.json').write_text(json.dumps({'mcpServers':{'other':{},'nutri-mcp':{}}}));self.run_job();self.assertIn('mcp(other/*)',self.settings()['permissions']['deny'])
 def test_04_workspace_discovery_exposes_food_and_barcode_tools(self):self.run_job();self.assertEqual(self.workspace['mcpServers']['nutri-mcp']['enabledTools'],['searchFoods','getFoodNutrition','analyzeRecipe','lookupProductBarcode'])
 def test_05_food_tools_eager_without_outside_file_access(self):
  self.run_job();self.assertFalse(self.settings()['allowNonWorkspaceAccess']);self.assertTrue(all(v['eager'] for v in self.workspace['mcpServers']['nutri-mcp']['tools'].values()))
 def test_06_unapproved_tools_require_review(self):self.run_job();self.assertEqual(self.settings()['toolPermission'],'request-review')
 def test_07_commands_files_and_browsing_stay_denied(self):self.run_job();self.assertTrue({'command(*)','write_file(*)','read_url(*)','execute_url(*)'}<=set(self.settings()['permissions']['deny']))
 def test_08_missing_skill_fails_before_agent_start(self):
  with patch.dict(os.environ,{'HABITLY_NUTRI_SKILL_PATH':str(self.folder/'absent')}),patch.object(runner.subprocess,'Popen') as start:
   with self.assertRaises(FileNotFoundError):runner.run_antigravity('Synthetic',SCHEMA,nutrition=True)
   start.assert_not_called()
 def test_09_environment_switch_disables_nutrition_tools(self):
  with patch.dict(os.environ,{'HABITLY_NUTRI_MCP_ENABLED':'0'}):self.run_job();self.assertIn('mcp(*)',self.settings()['permissions']['deny'])
 def test_10_schema_validation_preserved(self):
  with self.assertRaises(ValueError):runner.validate({'ok':'fabricated'},SCHEMA)
 def test_11_prompt_uses_stdin_not_process_arguments(self):self.run_job();self.assertNotIn('Synthetic food',str(self.commands));self.assertIn('Synthetic food',self.message)
 def test_12_launcher_fails_when_build_missing(self):
  with patch.dict(os.environ,{'HABITLY_NUTRI_MCP_DIR':self.temp.name}):
   with self.assertRaises(SystemExit):launcher.main()
 def test_13_launcher_keeps_secrets_runtime_only_and_discards_logs(self):
  (self.folder/'dist').mkdir();(self.folder/'dist/index.js').touch()
  with patch.dict(os.environ,{'HABITLY_NUTRI_MCP_DIR':self.temp.name,'HABITLY_NODE_BIN':'/usr/bin/node','NUTRITIONIX_APP_ID':'fictional-id','NUTRITIONIX_APP_KEY':'fictional-key'}),patch.object(launcher.os,'execve') as execute:
   launcher.main();args=execute.call_args.args;self.assertEqual(args[2]['LOG_FILE'],os.devnull);self.assertNotIn('fictional-key',str(args[:2]));self.assertEqual(args[2]['ENABLE_NUTRITIONIX'],'true')
if __name__=='__main__':unittest.main(verbosity=2)
