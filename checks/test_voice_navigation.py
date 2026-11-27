"""Public HTTPS browser checks. No saved health records or Antigravity calls.
Real ASR checks use prerecorded English speech and fake Chromium microphone hardware.
Other voice edge cases explicitly use API/device fixtures.
"""
from browser_config import ROOT, URL, BROWSER_ARGS
from playwright.sync_api import sync_playwright
from pathlib import Path
import json,time,hashlib,sys,subprocess
OUT=ROOT/'.impeccable/review/system';OUT.mkdir(parents=True,exist_ok=True)
sample=ROOT/'checks/fixtures/english-voice.wav'
sample.parent.mkdir(parents=True,exist_ok=True)
if not sample.exists():
 subprocess.run(['espeak-ng','-v','en-us','-s','145','-w',str(sample),'Please reply with the word ready. Do not change any records.'],check=True)
results=[]
def check(name,fn,kind='public browser'):
 started=time.monotonic()
 try:
  detail=fn();r={'name':name,'status':'passed','kind':kind,'seconds':round(time.monotonic()-started,2),'detail':detail}
 except Exception as e:r={'name':name,'status':'failed','kind':kind,'seconds':round(time.monotonic()-started,2),'error':str(e)}
 results.append(r);print(json.dumps(r),flush=True);(OUT/'voice-navigation-results.json').write_text(json.dumps(results,indent=2))
def until(fn,timeout=30):
 end=time.monotonic()+timeout
 while time.monotonic()<end:
  if fn():return
  time.sleep(.1)
 raise AssertionError('Timed out waiting for state')
def require(value,message='Assertion failed'):
 assert value,message
with sync_playwright() as p:
 b=p.chromium.launch(headless=True,args=BROWSER_ARGS+['--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream','--use-file-for-fake-audio-capture='+str(sample)])
 c=b.new_context(permissions=['microphone'],viewport={'width':390,'height':844},color_scheme='light',service_workers='block')
 c.add_init_script("localStorage.setItem('habitly-theme','light');window.__streams=[];window.__originalGetUserMedia=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);navigator.mediaDevices.getUserMedia=async(...args)=>{const s=await window.__originalGetUserMedia(...args);window.__streams.push(s);return s;};")
 page=c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 page.goto(URL,wait_until='networkidle')
 page.locator('#meal-dock-open').click()
 timings={}
 def real_voice(button,inp,status):
  page.locator(inp).fill('Draft:');start=time.monotonic();page.locator(button).click()
  until(lambda:page.locator(inp).input_value()!='Draft:',60)
  first=round(time.monotonic()-start,2)
  require(page.locator(button).get_attribute('aria-pressed')=='true','Live text must appear before stop')
  page.wait_for_timeout(max(0,5500-(time.monotonic()-start)*1000));start=time.monotonic();page.locator(button).click()
  until(lambda:page.locator(inp).get_attribute('readonly') is None,60)
  text=page.locator(inp).input_value();require('reply' in text.lower(),text)
  require(text.startswith('Draft: '),'Original draft lost')
  require(page.evaluate('window.__streams.every(s=>s.getTracks().every(t=>t.readyState==="ended"))'),'Media tracks not released')
  return {'first_live_seconds':first,'stop_to_final_seconds':round(time.monotonic()-start,2),'text':text}
 check('voice01 meal microphone live and final English ASR',lambda:real_voice('#voice','#description','#status'),'real ASR and fake hardware')
 page.locator('#meal-dock-close').click();page.locator('[data-page="chat"]').click()
 check('voice02 chat microphone live and final English ASR',lambda:real_voice('#chat-voice','#chat-input','#chat-voice-status'),'real ASR and fake hardware')
 def denied(name,expected):
  page.evaluate('(name)=>{navigator.mediaDevices.getUserMedia=async()=>{throw new DOMException("Test device error",name)}}',name)
  for tab,button,status in [('chat','#chat-voice','#chat-voice-status'),('meals','#voice','#status')]:
   page.locator('.page-tab[data-page="'+tab+'"]').click()
   if tab=='meals' and page.locator('#meal-dock-open').is_visible():page.locator('#meal-dock-open').click()
   page.locator(button).click();until(lambda:expected in page.locator(status).inner_text())
   require(not page.evaluate('window.HabitlyVoice.busy'))
 check('voice03 permission denial releases both microphone controls',lambda:denied('NotAllowedError','blocked'),'device fixture')
 check('voice04 missing microphone feedback on both controls',lambda:denied('NotFoundError','No microphone'),'device fixture')
 check('voice05 busy microphone feedback on both controls',lambda:denied('NotReadableError','busy'),'device fixture')
 page.evaluate('()=>{navigator.mediaDevices.getUserMedia=async(...args)=>{const s=await window.__originalGetUserMedia(...args);window.__streams.push(s);return s;};window.AudioWorkletNode=undefined;}')
 failed=[True];hashes=[];modes=[]
 def intercept(route):
  hashes.append(hashlib.sha256(route.request.post_data_buffer).hexdigest());modes.append(route.request.headers.get('x-voice-mode'))
  route.fulfill(status=503 if failed[0] else 200,content_type='application/json',body=json.dumps({'error':'Test connection failure'} if failed[0] else {'text':'Recovered English recording','language':'en'}))
 page.route('**/api/transcribe',intercept)
 def retry(button,inp,status):
  page.locator(inp).fill('Existing text.');page.locator(button).click();until(lambda:page.locator(button).get_attribute('aria-pressed')=='true');page.wait_for_timeout(700);page.locator(button).click()
  until(lambda:page.locator(button).get_attribute('aria-label')=='Retry transcription')
  require(page.locator(inp).input_value()=='Existing text.');first=hashes[-1];failed[0]=False;page.locator(button).click()
  until(lambda:page.locator(inp).get_attribute('readonly') is None)
  require(hashes[-1]==first,'Retry changed retained audio');require(page.locator(inp).input_value()=='Existing text. Recovered English recording');failed[0]=True
 check('voice06 meal failure retry retains exact audio and draft',lambda:retry('#voice','#description','#status'),'ASR failure/success fixture and legacy capture')
 page.locator('#meal-dock-close').click();page.locator('.page-tab[data-page="chat"]').click()
 check('voice07 chat failure retry retains exact audio and draft',lambda:retry('#chat-voice','#chat-input','#chat-voice-status'),'ASR failure/success fixture and legacy capture')
 def cancel():
  base=page.locator('#chat-input').input_value();page.locator('#chat-voice').click();until(lambda:page.locator('#chat-voice').get_attribute('aria-pressed')=='true')
  page.locator('#chat-voice-status + .voice-cancel').click();require(page.locator('#chat-input').input_value()==base);require(not page.evaluate('window.HabitlyVoice.busy'))
 check('voice08 cancellation preserves draft and releases recording',cancel,'fake hardware')
 def send_guard():
  page.locator('#chat-input').fill('Do not submit test');page.locator('#chat-voice').click();until(lambda:page.locator('#chat-voice').get_attribute('aria-pressed')=='true')
  require(page.locator('#chat-send').is_disabled());before=page.locator('.chat-message.user').count()
  page.locator('#chat-input').press('Enter');page.wait_for_timeout(200);require(page.locator('.chat-message.user').count()==before)
  page.locator('#chat-voice-status + .voice-cancel').click()
 check('voice09 Enter and send cannot submit during dictation',send_guard,'fake hardware, no chat submitted')
 def tracks():require(page.evaluate('window.__streams.every(s=>s.getTracks().every(t=>t.readyState==="ended"))'),'Track leaked')
 check('voice10 all microphones release audio tracks after stop cancel and retry',tracks,'fake hardware')
 def max_length():
  page.locator('#chat-input').fill('a'*6000);page.locator('#chat-voice').click();require('full' in page.locator('#chat-voice-status').inner_text());require(not page.evaluate('window.HabitlyVoice.busy'));page.locator('#chat-input').fill('')
 check('voice11 full input refuses further dictation without requesting device',max_length,'public browser')
 def reload_guard():
  requests=[];page.on('request',lambda r:requests.append(r.url) if '/api/app-version' in r.url else None)
  page.locator('#chat-voice').click();until(lambda:page.locator('#chat-voice').get_attribute('aria-pressed')=='true');page.wait_for_timeout(400);requests.clear();page.wait_for_timeout(2300);require(not requests,'Hot reload polled while recording');page.locator('#chat-voice-status + .voice-cancel').click()
 check('voice12 hot reload defers while microphone is active',reload_guard,'public browser')
 # Meal composer and barcode UI use fixtures and never save health records.
 page.set_viewport_size({'width':390,'height':844});page.locator('.page-tab[data-page="meals"]').click();page.locator('#meal-dock-open').click()
 def dock_draft():
  page.locator('#description').fill('Unsaved draft');page.locator('#meal-dock-close').click();require(page.locator('#meal-dock-open').is_visible());page.locator('#meal-dock-open').click();require(page.locator('#description').input_value()=='Unsaved draft')
 check('meal01 dock close and reopen preserves unsaved draft',dock_draft)
 def photo_preview():
  page.locator('#photo').set_input_files(str(ROOT/'public/icon-192.png'));require(page.locator('#attach').is_visible());require(page.locator('#photo-name').inner_text()=='icon-192.png');require(page.locator('#preview').get_attribute('src').startswith('blob:'))
 check('meal02 photo selection shows local preview and filename',photo_preview,'local test image')
 def photo_remove():
  page.locator('#remove-photo').click();require(not page.locator('#attach').is_visible());require(page.locator('#photo').input_value()=='')
 check('meal03 remove photo clears preview and selected file',photo_remove)
 def time_now():
  page.locator('#eaten-at').fill('2020-01-01T10:00');page.locator('#use-now').click();require(not page.locator('#eaten-at').input_value().startswith('2020'))
 check('meal04 use now replaces manually entered meal time',time_now)
 def weight_total():
  page.locator('#draft-note-weight').fill('175');page.locator('#draft-note-weight').dispatch_event('input');require(page.locator('#draft-total').inner_text()=='175')
 check('meal05 text portion weight updates combined total',weight_total)
 def dose_invalid():
  page.locator('#meal-insulin-dose').fill('1.5');page.locator('#send').click();require('whole-number' in page.locator('#status').inner_text());page.locator('#meal-insulin-dose').fill('')
 check('meal06 fractional dose rejected before API submission',dose_invalid)
 page.evaluate('()=>{navigator.mediaDevices.getUserMedia=async()=>{throw new DOMException("Permission denied test","NotAllowedError")}}')
 def camera_denial():
  page.locator('#barcode-open').click();until(lambda:'could not start' in page.locator('#barcode-help').inner_text());require(page.locator('#barcode-code').is_visible())
 check('meal07 camera denial retains manual barcode fallback',camera_denial,'device permission fixture')
 def bad_code():
  page.locator('#barcode-code').fill('123');page.locator('#barcode-lookup').click();require('622' in page.locator('#barcode-help').inner_text())
 check('meal08 invalid barcode gives Egyptian EAN13 format feedback',bad_code)
 def lookup_error():
  page.route('**/meals/api/barcode/*',lambda r:r.fulfill(status=404,content_type='application/json',body=json.dumps({'error':'Test product was not found'})))
  page.locator('#barcode-code').fill('6221234567890');page.locator('#barcode-lookup').click();until(lambda:'Test product was not found' in page.locator('#barcode-help').inner_text());require(page.locator('#barcode-lookup').is_enabled());page.unroute('**/meals/api/barcode/*')
 check('meal09 barcode lookup failure restores retry control',lookup_error,'lookup 404 fixture')
 def staged():
  product={'barcode':'6221234567890','name':'Test crackers','brand':'Fixture','serving_g':30,'serving_size':'30 g','source':'Test fixture','nutrition_per_100g':{'carbs_g':60,'protein_g':10,'fat_g':15,'calories_kcal':415}}
  page.route('**/meals/api/barcode/*',lambda r:r.fulfill(status=200,content_type='application/json',body=json.dumps(product)))
  page.locator('#barcode-lookup').click();until(lambda:page.locator('#barcode-product').is_visible());require(page.locator('#barcode-weight').input_value()=='30');page.locator('#barcode-weight').fill('45');page.locator('#barcode-add-item').click();page.locator('#barcode-save').click();require('Test crackers' in page.locator('#draft-parts').inner_text());require(page.locator('#draft-total').inner_text()=='220');page.locator('[data-remove-draft-part]').click();require(page.locator('#draft-total').inner_text()=='175');page.unroute('**/meals/api/barcode/*')
 check('meal10 product serving staged edited and removed without saving',staged,'product lookup fixture')
 def camera_cleanup():
  page.evaluate('()=>{navigator.mediaDevices.getUserMedia=async(...args)=>{const s=await window.__originalGetUserMedia(...args);window.__streams.push(s);return s;}}')
  page.locator('#barcode-open').click();until(lambda:page.locator('#barcode-video').evaluate('(el)=>!!el.srcObject'),20);page.locator('#barcode-close').click();until(lambda:page.evaluate('window.__streams.every(s=>s.getTracks().every(t=>t.readyState==="ended"))'))
 check('meal11 closing scanner stops camera tracks',camera_cleanup,'fake camera hardware')
 def meal_enter_guard():
  calls=[]
  def block_save(route):
   calls.append(route.request.method);route.fulfill(status=400,content_type='application/json',body=json.dumps({'error':'Test blocked save'}))
  page.route('**/meals/api/meals',block_save);page.locator('#voice').click();until(lambda:page.locator('#voice').get_attribute('aria-pressed')=='true');page.locator('#description').press('Enter');page.wait_for_timeout(200);page.locator('#status + .voice-cancel').click();page.unroute('**/meals/api/meals');require(not calls,'Meal Enter bypasses voice guard and called '+str(calls))
 check('meal12 meal Enter cannot save incomplete voice recording',meal_enter_guard,'fake microphone, API save blocked')
 # UI/PWA checks on real public assets and data reads only.
 check('ui01 night theme remains permanent with light OS and old light preference',lambda:require(page.evaluate('getComputedStyle(document.documentElement).colorScheme==="dark" && getComputedStyle(document.body).colorScheme==="dark"'),'Expected dark data-theme'))
 check('ui02 removed theme switch and authentic app icon',lambda:(require(page.get_by_role('button',name='Light mode',exact=True).count()==0),require(page.locator('.brand img.logo').get_attribute('src')=='/icon.svg')))
 check('ui03 five labeled navigation icon buttons',lambda:require(page.locator('.page-tab').count()==5 and all(page.locator('.page-tab').nth(i).get_attribute('aria-label') for i in range(5))))
 def nav():
  widths={}
  for tab in ['meals','workouts','overall','inbody','chat']:
   page.locator('.page-tab[data-page="'+tab+'"]').click();page.wait_for_timeout(400)
   require(page.locator('.page-tab[aria-current="page"]').count()==1);require(page.evaluate('document.body.dataset.page')==tab)
   vals=page.locator('.page-tab').evaluate_all('(els)=>els.map(e=>e.getBoundingClientRect().width)');ix=['meals','workouts','overall','inbody','chat'].index(tab)
   require(vals[ix]>max(v for i,v in enumerate(vals) if i!=ix),f'{tab} active tab did not expand: {vals}');widths[tab]=vals
  return widths
 check('ui04 every tab selects and expands only active icon',nav)
 def overflow(width):
  page.set_viewport_size({'width':width,'height':900})
  for tab in ['meals','workouts','overall','inbody','chat']:
   page.locator('.page-tab[data-page="'+tab+'"]').click();page.wait_for_timeout(350)
   try: fits=page.evaluate('document.documentElement.scrollWidth<=innerWidth')
   except Exception as e:
    if 'Execution context was destroyed' not in str(e):raise
    page.wait_for_load_state('domcontentloaded');page.locator('.page-tab[data-page="'+tab+'"]').click();page.wait_for_timeout(400);fits=page.evaluate('document.documentElement.scrollWidth<=innerWidth')
   require(fits,tab+' overflow at '+str(width))
  page.screenshot(path=str(OUT/f'navigation-{width}.png'))
 check('ui05 mobile pages have no horizontal viewport overflow',lambda:overflow(390))
 check('ui06 desktop pages have no horizontal viewport overflow',lambda:overflow(1280))
 check('ui07 DM Sans font loads and is applied',lambda:(page.evaluate('()=>document.fonts.ready'),require(page.evaluate('document.fonts.check("14px DM Sans")')),require('DM Sans' in page.locator('body').evaluate('(el)=>getComputedStyle(el).fontFamily'))))
 def focus():
  page.locator('.page-tab[data-page="meals"]').focus();page.keyboard.press('Tab');require(page.evaluate('document.activeElement.matches("button,input,textarea,select,a")'))
 check('ui08 keyboard can focus and move through navigation',focus)
 def manifest():
  r=page.request.get(URL+'/manifest.webmanifest');require(r.ok);data=r.json();require(data['display']=='standalone');require(len(data['icons'])>=2)
  for icon in data['icons']:require(page.request.get(URL+icon['src']).ok)
 check('ui09 install manifest standalone and both icon sizes resolve',manifest)
 def offline():
  sc=b.new_context(viewport={'width':390,'height':844});sp=sc.new_page();sp.goto(URL,wait_until='networkidle');until(lambda:sp.evaluate('!!navigator.serviceWorker.controller'),30)
  cacheurls=sp.evaluate('async()=>{let urls=[];for(const k of await caches.keys()){for(const r of await (await caches.open(k)).keys())urls.push(new URL(r.url).pathname)}return urls}')
  require(all(not any(x in u for x in ['/api/','/photos/']) for u in cacheurls),'Sensitive API response cached')
  sc.set_offline(True);sp.goto(URL+'/offline-check-navigation',wait_until='domcontentloaded');require('offline' in sp.locator('body').inner_text().lower());sc.close();return {'cached_assets':cacheurls}
 check('ui10 service worker excludes records and serves offline fallback',offline)
 check('ui11 no uncaught JavaScript errors across pages',lambda:require(not errors,json.dumps(errors)))
 b.close()
print(json.dumps({'passed':sum(r['status']=='passed' for r in results),'failed':sum(r['status']=='failed' for r in results)},indent=2),flush=True)

sys.exit(1 if any(r["status"]=="failed" for r in results) else 0)
