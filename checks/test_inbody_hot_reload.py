"""Published browser checks for preserving active InBody work during hot reload."""
import json,time
from browser_config import ROOT, URL, BROWSER_ARGS
from pathlib import Path
from playwright.sync_api import sync_playwright
results=[]
def until(fn,timeout=15):
 end=time.monotonic()+timeout
 while time.monotonic()<end:
  try:
   if fn():return
  except Exception:pass
  time.sleep(.1)
 raise AssertionError('Hot reload did not settle')
with sync_playwright() as p:
 b=p.chromium.launch(headless=True,args=BROWSER_ARGS);page=b.new_page(viewport={'width':390,'height':844});version=['initial']
 page.route('**/api/app-version',lambda r:r.fulfill(content_type='application/json',body=json.dumps({'files':{'chat.js':version[0]}})))
 page.goto(URL,wait_until='networkidle');page.get_by_role('button',name='InBody',exact=True).click();until(lambda:page.locator('#body-add-manual').is_enabled());page.wait_for_timeout(2400);page.locator('#body-add-manual').click();page.locator('#body-field-weight_kg').fill('80');page.evaluate('window.__draftMarker="retained"');version[0]='new-script';page.wait_for_timeout(3200);assert page.evaluate('window.__draftMarker')=='retained';assert page.locator('#body-field-weight_kg').input_value()=='80';page.locator('#body-form-cancel').click();until(lambda:page.evaluate('()=>window.__draftMarker===undefined'));results.append({'name':'Open InBody form and unsaved values survive a pending script update; reload resumes after cancel','passed':True});print('PASS: InBody form hot reload guard.',flush=True)
 page.wait_for_timeout(2500);page.evaluate('window.__uploadMarker="retained";document.querySelector("#body-upload-button").disabled=true');version[0]='another-script';page.wait_for_timeout(3200);assert page.evaluate('window.__uploadMarker')=='retained';page.evaluate('document.querySelector("#body-upload-button").disabled=false');until(lambda:page.evaluate('()=>window.__uploadMarker===undefined'));results.append({'name':'Active InBody upload defers full reload; reload resumes when upload is finished','passed':True});print('PASS: InBody upload hot reload guard.',flush=True);b.close()
(ROOT/'.impeccable/review/system/inbody-hot-reload-results.json').write_text(json.dumps(results,indent=2))
