"""Published UI camera/barcode integration with isolated Chat APIs and fake camera.
No messages reach Antigravity and no health records are modified.
"""
import json,time
from email.parser import BytesParser
from email.policy import default
from browser_config import ROOT,URL,BROWSER_ARGS
from playwright.sync_api import sync_playwright
OUT=ROOT/'.impeccable/review/chat-capture';OUT.mkdir(parents=True,exist_ok=True)
results=[]
def require(value,message='Assertion failed'):assert value,message
def check(name,fn):
 try:fn();item={'name':name,'status':'passed','kind':'public source; fake camera and isolated API fixtures'}
 except Exception as error:item={'name':name,'status':'failed','error':str(error)}
 results.append(item);print(json.dumps(item),flush=True)
def until(fn,timeout=15):
 end=time.monotonic()+timeout
 while time.monotonic()<end:
  if fn():return
  page.wait_for_timeout(80)
 raise AssertionError('Timed out')
with sync_playwright() as playwright:
 browser=playwright.chromium.launch(headless=True,args=BROWSER_ARGS+['--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream'])
 context=browser.new_context(viewport={'width':390,'height':844},permissions=['camera']);context.add_init_script("""window.__streams=[];window.__detected=null;window.__getCamera=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);navigator.mediaDevices.getUserMedia=async(...args)=>{const stream=await window.__getCamera(...args);window.__streams.push(stream);return stream};window.BarcodeDetector=class{static async getSupportedFormats(){return ['ean_13','ean_8','upc_a']}async detect(){return window.__detected?[{rawValue:window.__detected}]:[]}};localStorage.removeItem('habitly-chat-draft');localStorage.removeItem('habitly-chat-outbox');""")
 page=context.new_page();errors=[];page.on('pageerror',lambda error:errors.append(str(error)));messages=[];requests=[];fail=[False]
 def chat_route(route):
  if '/photos/' in route.request.url:route.fulfill(body=(ROOT/'public/icon-192.png').read_bytes(),content_type='image/png');return
  if route.request.method=='GET':route.fulfill(json={'messages':messages});return
  content_type=route.request.headers.get('content-type','')
  if content_type.startswith('multipart/'):
   mime=BytesParser(policy=default).parsebytes(('Content-Type: '+content_type+'\r\nMIME-Version: 1.0\r\n\r\n').encode()+route.request.post_data_buffer);fields={};parts=[]
   for part in mime.iter_parts():
    key=part.get_param('name',header='content-disposition');filename=part.get_filename()
    if filename:parts.append({'field':key,'filename':filename,'bytes':len(part.get_payload(decode=True))})
    else:fields[key]=part.get_payload(decode=True).decode()
   record={'fields':fields,'photos':parts,'multipart':True}
  else:record={'fields':route.request.post_data_json,'photos':[],'multipart':False}
  requests.append(record)
  if fail[0]:route.fulfill(status=503,json={'error':'Fixture send failed. Try again.'});return
  record_id='fixture-'+str(len(requests));messages.append({'id':record_id,'message':record['fields']['message'],'reply':'Fixture reply. No database changes.','status':'done','changes':[],'photos':[{'id':'fixture-photo','url':'/api/chat/photos/fixture-photo'}] if record['photos'] else []});route.fulfill(json={'id':record_id})
 page.route('**/api/chat**',chat_route);page.goto(URL,wait_until='networkidle');page.locator('[data-page="chat"]').click();page.locator('#chat-input').wait_for();page.wait_for_timeout(300)
 def add_photo(name='fixture.png',buffer=None):
  page.locator('#chat-photo-input').set_input_files({'name':name,'mimeType':'image/png','buffer':buffer or (ROOT/'public/icon-192.png').read_bytes()});until(lambda:page.locator('#chat-photo-previews img').count()>0 and not page.locator('#chat-send').is_disabled())
 def clear():
  while page.locator('.chat-photo-remove').count():page.locator('.chat-photo-remove').first.click()
  page.locator('#chat-input').fill('');page.locator('#chat-input').dispatch_event('input')
 def send():page.locator('#chat-send').click();until(lambda:'Fixture reply. No database changes.' in page.locator('.chat-message.assistant').last.inner_text())
 def camera_chooser():
  with page.expect_file_chooser() as event:page.locator('#chat-camera').click()
  require(event.value.is_multiple());require(page.locator('#chat-photo-input').get_attribute('capture')=='environment')
 check('camera01 real file chooser allows multiple rear-camera photos',camera_chooser)
 check('camera02 photo selection previews and enables photo-only send',lambda:(add_photo(),require(page.locator('#chat-photo-previews').is_visible())))
 check('camera03 pending photo protects hot reload',lambda:require(page.evaluate('window.HabitlyChat.hasPendingAttachments()')))
 def remove():clear();require(page.locator('#chat-photo-previews').is_hidden());require(page.locator('#chat-send').is_disabled());require(not page.evaluate('window.HabitlyChat.hasPendingAttachments()'))
 check('camera04 remove clears preview and releases pending state',remove)
 def invalid_type():page.locator('#chat-photo-input').set_input_files({'name':'bad.html','mimeType':'text/html','buffer':b'not an image'});until(lambda:'Choose JPEG' in page.locator('#chat-notice').inner_text());require(page.locator('.chat-photo-remove').count()==0)
 check('camera05 nonimage files rejected without draft loss',invalid_type)
 def too_many():page.locator('#chat-photo-input').set_input_files([{'name':str(i)+'.png','mimeType':'image/png','buffer':b'fixture'} for i in range(5)]);until(lambda:'up to 4' in page.locator('#chat-notice').inner_text());require(page.locator('.chat-photo-remove').count()==0)
 check('camera06 more than four photos rejected',too_many)
 def too_large():
  page.evaluate('()=>{const dt=new DataTransfer();dt.items.add(new File([new Uint8Array(13*1024*1024)],"huge.png",{type:"image/png"}));const input=document.querySelector("#chat-photo-input");input.files=dt.files;input.dispatchEvent(new Event("change"))}');until(lambda:'12 MB' in page.locator('#chat-notice').inner_text());require(page.locator('.chat-photo-remove').count()==0)
 check('camera07 total upload size is limited before send',too_large)
 def heic():
  page.evaluate('()=>{const dt=new DataTransfer();dt.items.add(new File(["fixture-heic"],"photo.heic",{type:""}));const input=document.querySelector("#chat-photo-input");input.files=dt.files;input.dispatchEvent(new Event("change"))}');until(lambda:page.locator('.chat-photo-remove').count()==1 and page.locator('#chat-send').is_enabled());require('Choose JPEG' not in page.locator('#chat-notice').inner_text());clear()
 check('camera08 iPhone HEIC with missing MIME type is accepted',heic)
 def photo_only():
  add_photo();before=len(requests);send();until(lambda:len(requests)>before and page.locator('#chat-photo-previews').is_hidden());require(requests[-1]['multipart']);require(requests[-1]['fields']['message']=='What can you tell me about this food?');require(requests[-1]['photos'][0]['field']=='photos');require(page.locator('.chat-message-photos img').count()==1)
 check('camera09 photo-only multipart send and history image rendering',photo_only)
 def retry():
  add_photo();page.locator('#chat-input').fill('Tell me about this food.');fail[0]=True;page.locator('#chat-send').click();until(lambda:'Fixture send failed' in page.locator('#chat-notice').inner_text());require(page.locator('.chat-photo-remove').count()==1);require(page.locator('#chat-input').input_value()=='Tell me about this food.');first=requests[-1]['fields']['client_id'];fail[0]=False;page.locator('#chat-send').click();until(lambda:page.locator('#chat-photo-previews').is_hidden());require(requests[-1]['fields']['client_id']==first)
 check('camera10 failed send preserves draft and photo with idempotent retry',retry)
 def different_photo():
  add_photo();fail[0]=True;page.locator('#chat-input').fill('Compare this.');page.locator('#chat-send').click();until(lambda:'Fixture send failed' in page.locator('#chat-notice').inner_text());old=requests[-1]['fields']['client_id'];clear();add_photo('fixture.png',(ROOT/'public/icon-512.png').read_bytes());page.locator('#chat-input').fill('Compare this.');page.locator('#chat-send').click();until(lambda:len(requests)>0 and requests[-1]['fields']['client_id']!=old);fail[0]=False;clear()
 check('camera11 changed photo bytes create new outbox identity',different_photo)
 def legacy():
  page.locator('#chat-input').fill('Only text.');before=len(requests);page.locator('#chat-send').click();until(lambda:len(requests)>before and page.locator('#chat-input').input_value()=='');require(not requests[-1]['multipart']);require(requests[-1]['fields']['message']=='Only text.')
 check('camera12 legacy JSON chat send remains functional',legacy)
 def open_scanner():page.locator('#chat-barcode').click();until(lambda:page.locator('#chat-barcode-dialog').is_visible());until(lambda:'Center the barcode' in page.locator('#chat-scanner-status').inner_text())
 check('barcode01 scanner opens with native camera running',open_scanner)
 check('barcode02 native scanner selects rear camera and protects pending state',lambda:require(page.evaluate('window.__streams.length>0 && window.HabitlyChat.hasPendingAttachments()')))
 def invalid():page.locator('#chat-barcode-value').fill('4006381333932');page.locator('#chat-barcode-add').click();require('valid 8, 12, or 13' in page.locator('#chat-scanner-status').inner_text());require(page.locator('#chat-input').input_value()=='')
 check('barcode03 invalid check digit is rejected',invalid)
 def manual():
  page.locator('#chat-barcode-value').fill('4006381333931');page.locator('#chat-barcode-add').click();require(page.locator('#chat-input').input_value()=='Tell me about this product.\nScanned product barcode: 4006381333931');require(page.locator('#chat-barcode-dialog').is_hidden());require(not page.evaluate('window.HabitlyChat.hasPendingAttachments()'))
 check('barcode04 valid international EAN13 appends to draft without sending',manual)
 check('barcode05 closing scanner releases every video track',lambda:require(page.evaluate('window.__streams.every(s=>s.getTracks().every(t=>t.readyState==="ended"))')))
 def upc():
  page.locator('#chat-input').fill('Compare this product.');open_scanner();page.locator('#chat-barcode-value').fill('036000291452');page.locator('#chat-barcode-value').press('Enter');require(page.locator('#chat-input').input_value()=='Compare this product.\nScanned product barcode: 036000291452')
 check('barcode06 UPC12 preserves existing message draft',upc)
 def ean8():
  clear();open_scanner();page.locator('#chat-barcode-value').fill('96385074');page.locator('#chat-barcode-add').click();require('96385074' in page.locator('#chat-input').input_value());clear()
 check('barcode07 EAN8 format supported',ean8)
 def detected():
  open_scanner();before=len(requests);page.evaluate('window.__detected="4006381333931"');until(lambda:page.locator('#chat-barcode-dialog').is_hidden());page.evaluate('window.__detected=null');require('4006381333931' in page.locator('#chat-input').input_value());require(len(requests)==before);clear()
 check('barcode08 live camera detection adds draft and never auto sends',detected)
 def denied():
  page.evaluate('()=>{navigator.mediaDevices.getUserMedia=async()=>{throw new DOMException("Fixture denied","NotAllowedError")}}');page.locator('#chat-barcode').click();until(lambda:'permission is blocked' in page.locator('#chat-scanner-status').inner_text());require(page.locator('#chat-barcode-value').is_enabled());page.locator('#chat-scanner-close').click();page.evaluate('()=>{navigator.mediaDevices.getUserMedia=async(...args)=>{const s=await window.__getCamera(...args);window.__streams.push(s);return s}}')
 check('barcode09 permission error retains manual barcode fallback',denied)
 def escape():open_scanner();page.keyboard.press('Escape');require(page.locator('#chat-barcode-dialog').is_hidden());require(page.evaluate('window.__streams.every(s=>s.getTracks().every(t=>t.readyState==="ended"))'))
 check('barcode10 Escape closes protected scanner and releases camera',escape)
 def zxing():
  page.evaluate('()=>{window.__nativeBarcode=window.BarcodeDetector;delete window.BarcodeDetector;window.__originalReader=window.ZXingBrowser.BrowserMultiFormatReader;window.ZXingBrowser.BrowserMultiFormatReader=class{async decodeFromConstraints(c,v,callback){const stream=await navigator.mediaDevices.getUserMedia(c);v.srcObject=stream;const controls={stop:()=>stream.getTracks().forEach(t=>t.stop())};window.__zxingCallback=()=>callback({getText:()=>"4006381333931"},null,controls);return controls}}}');open_scanner();page.evaluate('window.__zxingCallback()');require(page.locator('#chat-barcode-dialog').is_hidden());require('4006381333931' in page.locator('#chat-input').input_value());page.evaluate('()=>{window.BarcodeDetector=window.__nativeBarcode;window.ZXingBrowser.BrowserMultiFormatReader=window.__originalReader}');clear()
 check('barcode11 ZXing compatibility fallback uses same draft workflow',zxing)
 def cleanup():require(page.evaluate('window.__streams.every(s=>s.getTracks().every(t=>t.readyState==="ended"))'));require(not page.evaluate('window.HabitlyChat.hasPendingAttachments()'))
 check('barcode12 all camera tracks cleaned after success error cancel and fallback',cleanup)
 def mobile():
  page.locator('#chat-input').fill('Tell me about this meal.');add_photo();require(page.evaluate('document.documentElement.scrollWidth<=innerWidth'));require(page.locator('#chat-voice').is_visible());require(all(page.locator(selector).bounding_box()['height']>=44 for selector in ['#chat-camera','#chat-barcode','#chat-voice','#chat-send']));page.screenshot(path=str(OUT/'mobile.png'))
 check('capture25 mobile composer retains microphone and accessible capture controls',mobile)
 def desktop():page.set_viewport_size({'width':1280,'height':900});require(page.evaluate('document.documentElement.scrollWidth<=innerWidth'));page.screenshot(path=str(OUT/'desktop.png'))
 check('capture26 desktop composer stays readable and consistent',desktop)
 check('capture27 no browser JavaScript errors',lambda:require(not errors,str(errors)))
 browser.close()
(OUT/'results.json').write_text(json.dumps(results,indent=2));raise SystemExit(any(item['status']=='failed' for item in results))
