#!/usr/bin/env python3
"""Start the pinned nutrition MCP with credentials supplied only at runtime."""
import os
from pathlib import Path
import shutil
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from runtime_config import load_env
load_env()

def main():
    node=os.environ.get('HABITLY_NODE_BIN') or shutil.which('node')
    home=Path(os.environ.get('HABITLY_NUTRI_MCP_DIR',str(ROOT/'integrations/nutri-mcp/upstream')))
    entry=home/'dist/index.js'
    if not node or not entry.is_file():
        raise SystemExit('Build the pinned Nutri-MCP integration before enabling nutrition lookups.')
    # The upstream logger may include food queries on errors; discard its file output.
    env={**os.environ,'TRANSPORT':'stdio','LOG_LEVEL':'error','LOG_FILE':os.devnull,
         'REQUEST_TIMEOUT':'10000','ENABLE_USDA':'true'}
    if env.get('NUTRITIONIX_APP_ID') and env.get('NUTRITIONIX_APP_KEY'):
        env['ENABLE_NUTRITIONIX']='true'
    else:
        env.pop('ENABLE_NUTRITIONIX',None)
    os.execve(node,[node,str(entry)],env)
if __name__=='__main__':main()
