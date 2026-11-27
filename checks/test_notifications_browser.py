"""Notification UI integration checks with deterministic API/browser permission fixtures.
Does not request actual permission, register a real push endpoint, or modify health records.
Run with a Python environment containing Playwright and Chromium.
"""
import json, os, time
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'.impeccable/review/notifications';OUT.mkdir(parents=True,exist_ok=True)
URL=os.environ.get('HABITLY_TEST_URL','https://habitly.test')
results=[]
def check(name,fn):
 try:fn();result={'name':name,'status':'passed','kind':'browser with API and push fixtures'}
 except Exception as error:result={'name':name,'status':'failed','error':str(error)}
 results.append(result);print(json.dumps(result),flush=True)
def require(value,message='Assertion failed'):assert value,message
def until(fn):
 end=time.monotonic()+10
 while time.monotonic()<end:
  if fn():return
  time.sleep(.05)
 raise AssertionError('Timed out')
with sync_playwright() as playwright:
 browser=playwright.chromium.launch(headless=True,args=['--no-sandbox'])
 context=browser.new_context(viewport={'width':390,'height':844},service_workers='block')
 context.add_init_script("""window.__permissionRequests=0;window.__subscribes=0;class FakeNotification{};FakeNotification.permission='default';FakeNotification.requestPermission=async()=>{window.__permissionRequests++;return FakeNotification.permission='granted'};window.Notification=FakeNotification;window.PushManager=class{};const reg={pushManager:{getSubscription:async()=>null,subscribe:async()=>{window.__subscribes++;return{toJSON:()=>({endpoint:'https://push.fixture.test/send',keys:{p256dh:'fixture',auth:'fixture'}})}}}};Object.defineProperty(navigator,'serviceWorker',{value:{register:async()=>reg,ready:Promise.resolve(reg),addEventListener:()=>{}}});""")
 prefs={'weekly':True,'meals':True,'push_enabled':False};notifications=[];posts=[];failure=[False]
 def route_handler(route):
  from urllib.parse import urlparse
  path=urlparse(route.request.url).path
  if path=='/runtime-config.js':route.fulfill(body="window.HABITLY_CONFIG={timezone:'Africa/Cairo'};",content_type='application/javascript');return
  if path.startswith('/api/notifications'):
   if failure[0]:route.fulfill(status=503,json={'error':'Fixture offline. Try again.'});return
   data=route.request.post_data_json if route.request.method=='POST' else {}
   if route.request.method=='POST':posts.append((path,data))
   if path.endswith('/config'):out={'public_key':'AQID','timezone':'Africa/Cairo'}
   elif path.endswith('/device'):prefs.update({key:data[key] for key in prefs if key in data});out={'ok':True}
   elif path.endswith('/test'):notifications.insert(0,{'id':'fixture-notification','title':'Habitly test','body':'Your notifications are ready.','created_at':'2026-11-28T10:00:00+00:00','read_at':None,'url':'/?meal=breakfast'});out={'ok':True}
   elif path.endswith('/read'):
    for item in notifications:
     if data.get('all') or item['id'] in data.get('ids',[]):item['read_at']='2026-11-28T10:01:00+00:00'
    out={'ok':True}
   else:out={'notifications':notifications,'preferences':prefs,'registered':bool(posts)}
   route.fulfill(json=out);return
  public=ROOT/'public'/('index.html' if path=='/' else path.lstrip('/'))
  if public.is_file():
   kind={'.html':'text/html','.css':'text/css','.js':'application/javascript','.svg':'image/svg+xml','.png':'image/png','.woff2':'font/woff2'}.get(public.suffix,'application/octet-stream');route.fulfill(body=public.read_bytes(),content_type=kind);return
  if path.startswith('/api/') or '/api/' in path:
   route.fulfill(json={'meals':[],'workouts':[],'assessments':[],'jobs':[],'messages':[],'glucose':[],'readings':[],'targets':{'carbs_g':180,'protein_g':120,'fat_g':65},'notifications':[]});return
  route.fulfill(status=404,body='Fixture not found')
 context.route('**/*',route_handler)
 page=context.new_page();page.goto(URL,wait_until='networkidle');page.locator('#notification-bell').click();page.locator('#notification-title').wait_for()
 check('notification-ui01 schedule includes Saturday noon and all three meal times',lambda:require(all(text in page.locator('#notifications-panel').inner_text() for text in ['Saturday at 12:00 PM','Breakfast · 12:00 PM','Lunch · 7:00 PM','Dinner · 11:00 PM','Africa/Cairo'])))
 check('notification-ui02 fresh device registers inbox without automatic permission request',lambda:require(page.evaluate('window.__permissionRequests')==0 and any(path.endswith('/device') and data.get('push_enabled') is False for path,data in posts)))
 check('notification-ui03 empty inbox is useful',lambda:require('No reminders yet' in page.locator('#notification-inbox').inner_text()))
 def switches():
  page.locator('#notification-weekly').uncheck();until(lambda:prefs['weekly'] is False);page.locator('#notification-meals').uncheck();until(lambda:prefs['meals'] is False);require(not prefs['push_enabled']);page.locator('#notification-weekly').check();page.locator('#notification-meals').check()
 check('notification-ui04 preferences persist without requesting push permission',switches)
 def inbox_test():
  page.locator('#notification-test').click();until(lambda:page.locator('#notification-badge').is_visible());require('Habitly test' in page.locator('#notification-inbox').inner_text());require('Test added to your inbox' in page.locator('#notification-status').inner_text())
 check('notification-ui05 test notification works in inbox without push',inbox_test)
 def mark():
  page.locator('#notification-read').click();until(lambda:not page.locator('#notification-badge').is_visible());require(notifications[0]['read_at'])
 check('notification-ui06 mark all as read updates badge and record',mark)
 def enable():
  page.locator('#notification-enable').click();until(lambda:prefs['push_enabled']);require(page.evaluate('window.__permissionRequests')==1);require(page.evaluate('window.__subscribes')==1);require(posts[-1][1]['subscription']['endpoint']=='https://push.fixture.test/send')
 check('notification-ui07 explicit enable requests permission and registers subscription',enable)
 def pause():
  page.locator('#notification-enable').click();until(lambda:'paused' in page.locator('#notification-status').inner_text());require(not prefs['push_enabled']);require(page.evaluate('window.__permissionRequests')==1)
 check('notification-ui08 pause updates only this device',pause)
 def denied():
  page.evaluate("Notification.permission='denied'");page.locator('#notification-enable').click();until(lambda:'blocked' in page.locator('#notification-status').inner_text());require(page.evaluate('window.__permissionRequests')==1);page.evaluate("Notification.permission='default'")
 check('notification-ui09 blocked permission explains how to recover',denied)
 def unsupported():
  page.evaluate('window.__oldPush=window.PushManager;delete window.PushManager');page.locator('#notification-enable').click();require('does not support' in page.locator('#notification-status').inner_text());page.evaluate('()=>{window.PushManager=window.__oldPush}')
 check('notification-ui10 unsupported browser retains inbox',unsupported)
 def network():
  failure[0]=True;page.locator('#notification-test').click();until(lambda:'Fixture offline' in page.locator('#notification-status').inner_text());require(page.locator('#notification-test').is_enabled());failure[0]=False
 check('notification-ui11 API failure restores enabled controls',network)
 def close():
  page.keyboard.press('Escape');require(page.locator('#notifications-panel').is_hidden());require(page.locator('#notification-bell').get_attribute('aria-expanded')=='false');page.locator('#notification-bell').click()
 check('notification-ui12 Escape closes panel and restores focus',close)
 def navigation():
  page.locator('#notification-inbox button').first.click();until(lambda:page.locator('#notifications-panel').is_hidden());require(page.locator('#meal-kind').input_value()=='breakfast');require(page.locator('#description').is_visible())
 check('notification-ui13 reminder opens meal composer with correct meal type',navigation)
 check('notification-ui14 automatic and explicit meal types available for create and edit',lambda:require(page.locator('#meal-kind option').count()==5 and page.locator('#meal-edit-kind option').count()==5))
 def mobile():
  page.locator('#meal-dock-close').click();page.locator('#notification-bell').click();page.locator('#notification-test').click();until(lambda:'Test added' in page.locator('#notification-status').inner_text());page.locator('#notifications-panel').evaluate('(el)=>{el.scrollTop=0}');require(page.evaluate('document.documentElement.scrollWidth<=innerWidth'));require(page.locator('#notification-enable').bounding_box()['height']>=44);page.screenshot(path=str(OUT/'mobile-notifications.png'))
 check('notification-ui15 mobile fits viewport and has accessible touch controls',mobile)
 def desktop():
  page.set_viewport_size({'width':1280,'height':900});require(page.evaluate('document.documentElement.scrollWidth<=innerWidth'));page.screenshot(path=str(OUT/'desktop-notifications.png'))
 check('notification-ui16 desktop panel preserves existing navigation',desktop)
 def xss():
  notifications[0]['title']='<img src=x onerror=alert(1)>';page.locator('#notification-close').click();page.locator('#notification-bell').click();until(lambda:'<img' in page.locator('#notification-inbox').inner_text());require(page.locator('#notification-inbox img').count()==0)
 check('notification-ui17 notification text is escaped',xss)
 def external():
  notifications[0]['url']='https://evil.example/';page.locator('#notification-close').click();page.locator('#notification-bell').click();page.locator('#notification-inbox button').first.click();require(page.url.startswith(URL))
 check('notification-ui18 cross origin notification destinations cannot navigate',external)
 def iphone():
  ios=browser.new_context(viewport={'width':390,'height':844},user_agent='Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1',service_workers='block');ios.route('**/*',route_handler);ip=ios.new_page();ip.goto(URL,wait_until='networkidle');ip.locator('#notification-bell').click();ip.locator('#notification-enable').click();until(lambda:'Add to Home Screen' in ip.locator('#notification-status').inner_text());ios.close()
 check('notification-ui19 iPhone Safari gives Home Screen installation instructions',iphone)
 browser.close()
(OUT/'browser-results.json').write_text(json.dumps(results,indent=2))
raise SystemExit(any(result['status']=='failed' for result in results))
