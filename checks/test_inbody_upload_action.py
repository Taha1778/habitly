"""Published-source compact upload checks; all InBody APIs use synthetic fixtures."""
import json,time
from browser_config import ROOT,URL,BROWSER_ARGS
from playwright.sync_api import sync_playwright
OUT=ROOT/'.impeccable/review/inbody-upload';OUT.mkdir(parents=True,exist_ok=True)
results=[]
def check(name,fn):
 try:fn();result={'name':name,'status':'passed','kind':'public source with isolated InBody API fixtures'}
 except Exception as error:result={'name':name,'status':'failed','error':str(error)}
 results.append(result);print(json.dumps(result),flush=True)
def require(value,message='Assertion failed'):assert value,message
def until(fn,timeout=15):
 end=time.monotonic()+timeout
 while time.monotonic()<end:
  if fn():return
  page.wait_for_timeout(100)
 raise AssertionError('Timed out')
with sync_playwright() as playwright:
 browser=playwright.chromium.launch(headless=True,args=BROWSER_ARGS);page=browser.new_page(viewport={'width':390,'height':844});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));uploads=[];fail=[False]
 def route_api(route):
  if route.request.method=='POST':
   require(route.request.url.endswith('/import'),'Unexpected assessment mutation blocked');uploads.append(route.request.headers.get('x-report-name'));route.fulfill(status=503 if fail[0] else 200,json={'error':'Fixture upload error. Try again.'} if fail[0] else {'id':'fixture-upload','duplicate':False});return
  route.fulfill(json={'assessments':[],'imports':[],'fields':[{'key':'weight_kg','label':'Weight','unit':'kg','min':1,'max':500}]})
 page.route('**/api/inbody**',route_api);page.goto(URL,wait_until='networkidle');page.get_by_role('button',name='InBody',exact=True).click();until(lambda:page.locator('#body-add-manual').is_enabled())
 check('inbody-upload01 large upload card removed',lambda:require(page.locator('.body-upload').count()==0 and 'Your report becomes your history.' not in page.locator('#inbody-page').inner_text()))
 check('inbody-upload02 compact Upload text and icon beside manual action',lambda:require(page.locator('.body-heading-actions #body-upload-button span').inner_text()=='Upload' and page.locator('.body-heading-actions #body-upload-button svg').count()==1 and page.locator('.body-heading-actions #body-add-manual').count()==1))
 def chooser():
  with page.expect_file_chooser() as event:page.locator('#body-upload-button').click()
  require(event.value.is_multiple());require(page.locator('#body-file').get_attribute('accept')=='image/*,application/pdf')
 check('inbody-upload03 button opens real multiple-file chooser',chooser)
 def upload():
  png=(ROOT/'public/icon-192.png').read_bytes()
  page.locator('#body-file').set_input_files([{'name':'synthetic-one.png','mimeType':'image/png','buffer':png},{'name':'synthetic-two.png','mimeType':'image/png','buffer':png}]);until(lambda:len(uploads)==2 and page.locator('#body-upload-button').is_enabled());require('Uploaded.' in page.locator('#body-status').inner_text());require(page.locator('#body-file').input_value()=='')
 check('inbody-upload04 multiple upload handler and status remain functional',upload)
 def error():
  fail[0]=True;page.locator('#body-file').set_input_files({'name':'synthetic-error.png','mimeType':'image/png','buffer':(ROOT/'public/icon-192.png').read_bytes()});until(lambda:'Fixture upload error' in page.locator('#body-status').inner_text());require(page.locator('#body-upload-button').is_enabled());fail[0]=False
 check('inbody-upload05 failed upload reports error and restores compact button',error)
 def manual():
  page.locator('#body-add-manual').click();require(page.locator('#body-form').is_visible());page.locator('#body-field-weight_kg').fill('80');require(page.locator('#body-field-weight_kg').input_value()=='80');page.locator('#body-form-cancel').click();require(page.locator('#body-form').is_hidden())
 check('inbody-upload06 manual action still opens editable form and cancels without save',manual)
 def mobile():
  page.locator('#body-status').evaluate('(el)=>{el.textContent=""}');page.locator('#inbody-page').evaluate('(el)=>{el.scrollTop=0}');require(page.evaluate('document.documentElement.scrollWidth<=innerWidth'));rect=page.locator('#body-upload-button').bounding_box();require(rect['height']>=44 and rect['width']<120);page.screenshot(path=str(OUT/'mobile.png'))
 check('inbody-upload07 mobile layout has compact touch target without overflow',mobile)
 def desktop():
  page.set_viewport_size({'width':1280,'height':900});require(page.evaluate('document.documentElement.scrollWidth<=innerWidth'));a=page.locator('#body-upload-button').bounding_box();b=page.locator('#body-add-manual').bounding_box();require(abs(a['y']-b['y'])<4);page.screenshot(path=str(OUT/'desktop.png'))
 check('inbody-upload08 desktop actions remain aligned in header',desktop)
 def blue():
  color=page.locator('#body-upload-button').evaluate('(el)=>getComputedStyle(el).color');require(color==page.evaluate('()=>{const el=document.createElement("span");el.style.color="var(--green)";document.body.append(el);const color=getComputedStyle(el).color;el.remove();return color}'));require(page.locator('#body-upload-button').evaluate('(el)=>getComputedStyle(el).backgroundColor')=='rgba(0, 0, 0, 0)')
 check('inbody-upload09 upload uses existing blue text accent and transparent surface',blue)
 def reload_css():
  source=ROOT/'public/inbody.css';original=source.read_text();page.evaluate('window.__compactUploadMarker=true')
  try:
   source.write_text(original+'\n/* compact upload hot reload check */\n');until(lambda:page.locator('link[href*="inbody.css?v="]').count()>0);require(page.evaluate('window.__compactUploadMarker') is True);require(page.locator('#body-upload-button span').inner_text()=='Upload')
  finally:source.write_text(original)
 check('inbody-upload10 source CSS hot reload updates published page without navigation',reload_css)
 check('inbody-upload11 no browser JavaScript errors',lambda:require(not errors,str(errors)))
 browser.close()
(OUT/'results.json').write_text(json.dumps(results,indent=2));raise SystemExit(any(item['status']=='failed' for item in results))
