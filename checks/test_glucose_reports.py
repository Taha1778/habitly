"""Browser tests with synthetic API fixtures; no live health records are written."""
import asyncio, json, math, time
from browser_config import ROOT, URL, BROWSER_ARGS
from pathlib import Path
from urllib.parse import urlparse,parse_qs
from playwright.async_api import async_playwright
BASE=URL
OUT=Path(__file__).resolve().parents[1]/'.impeccable/review/glucose';OUT.mkdir(parents=True,exist_ok=True)
async def main():
 results=[];mode='normal';requests=[];errors=[]
 now=int(time.time()*1000);start=now-14*86400000
 readings=[{'date_ms':start+i*300000,'glucose_mgdl':round(125+60*math.sin(i/17))} for i in range(14*288)]
 # More than 15 minutes below threshold, isolated from any real database.
 for i in range(100,106):readings[i]['glucose_mgdl']=50
 day_start=now-now%86400000-2*3600000
 daily=[{'date_ms':day_start+i*900000,'glucose_mgdl':110+i%30} for i in range(96) if not 24<=i<=29]
 async with async_playwright() as p:
  browser=await p.chromium.launch(headless=True,args=BROWSER_ARGS)
  page=await browser.new_page(viewport={'width':390,'height':844},device_scale_factor=1)
  page.on('pageerror',lambda e:errors.append(str(e)))
  async def fixture(route):
   requests.append(route.request.url)
   if mode=='error':await route.fulfill(status=503,json={'error':'fixture unavailable'});return
   body={'readings':readings if mode!='empty' else [],'daily_readings':daily if mode!='empty' else [],'day_start_ms':day_start,'day_end_ms':day_start+86400000,'meals':[],'workouts':[],'period_meals':[],'period_workouts':[],'stats':{}}
   await route.fulfill(json=body)
  await page.route('**/meals/api/overall?*',fixture)
  await page.goto(BASE,wait_until='networkidle')
  await page.locator('.page-tab[data-page="overall"]').click()
  await page.locator('#report-mean').get_by_text('mg/dL').wait_for()
  async def test(name,fn):
   try:await fn();results.append({'name':name,'passed':True})
   except Exception as e:results.append({'name':name,'passed':False,'error':str(e)})
  async def reports():
   assert await page.locator('.glucose-report').count()==6
   text=await page.locator('#overall-page').inner_text()
   assert 'Nadir' not in text and 'Sensor usage' not in text
  await test('01 Six reports render and excluded columns are absent',reports)
  async def daily_check():
   chart=page.locator('#daily-glucose-chart svg');await chart.focus();await page.keyboard.press('Home')
   assert 'mg/dL' in await page.locator('#daily-glucose-chart .report-inspection').inner_text()
   path=await page.locator('#daily-glucose-chart .report-trace').get_attribute('d');assert path.count('M')==2
   await page.keyboard.press('ArrowRight');assert '00:15' in await page.locator('#daily-glucose-chart .report-inspection').inner_text()
  await test('02 Daily chart keyboard inspection and gaps',daily_check)
  async def patterns_check():
   chart=page.locator('#patterns-chart svg');await chart.focus();await page.keyboard.press('Home')
   inspection=await page.locator('#patterns-chart .report-inspection').inner_text()
   assert 'Median' in inspection and int(inspection.split(' · ')[-1].split()[0])>=5
   assert await chart.locator('path[opacity]').count()>=2
  await test('03 Daily percentile fan and keyboard values',patterns_check)
  async def range_check():
   assert await page.locator('#range-chart button').count()==5
   before=await page.locator('.range-rows').inner_text();await page.locator('#report-range-mode').select_option('80')
   after=await page.locator('.range-rows').inner_text();assert '80–180' in after and before!=after
   await page.locator('#range-chart button').nth(2).click();assert 'readings' in await page.locator('#range-inspection').inner_text()
  await test('04 Standard and personal range and segment interaction',range_check)
  async def average_check():
   assert await page.locator('#average-chart .report-bar').count()==8
   await page.locator('#average-chart svg').focus();await page.keyboard.press('End')
   assert '21:00–24:00' in await page.locator('#average-chart .report-inspection').inner_text()
  await test('05 Average glucose eight time bins and inspection',average_check)
  async def low_check():
   assert await page.locator('#low-events-chart .report-bar').count()==4
   assert 'event' in await page.locator('#report-low-count').inner_text()
   await page.locator('#low-events-chart svg').focus();await page.keyboard.press('Home')
   assert 'events' in await page.locator('#low-events-chart .report-inspection').inner_text()
  await test('06 Low events four six-hour bins and inspection',low_check)
  async def gmi_check():
   assert await page.locator('.gmi-value').count()==1
   await page.locator('#analytics-range').select_option('7d')
   await page.locator('#a1c-chart').get_by_text('Not enough data to estimate A1c.').wait_for()
   await page.locator('#analytics-range').select_option('14d');await page.locator('.gmi-value').wait_for()
  await test('07 GMI appears only with adequate data',gmi_check)
  async def filters_check():
   await page.locator('#analytics-range').select_option('30d');await page.wait_for_timeout(300)
   assert any('range=3m' in u for u in requests)
   await page.locator('#pattern-date').fill('2026-11-20');await page.locator('#pattern-date').dispatch_event('change');await page.wait_for_timeout(300)
   assert any('day=2026-11-20' in u for u in requests)
  await test('08 Period and date controls request correct data',filters_check)
  await page.locator('#analytics-range').select_option('14d');await page.wait_for_timeout(400)
  await page.screenshot(path=str(OUT/'glucose-mobile.png'),full_page=True)
  for key in ['daily','patterns','range','average','lows','a1c']:
   await page.locator('#report-'+key).screenshot(path=str(OUT/('mobile-'+key+'.png')))
  async def layout_check():
   assert await page.evaluate('()=>document.documentElement.scrollWidth<=innerWidth')
   await page.set_viewport_size({'width':1280,'height':900});await page.wait_for_timeout(400)
   assert await page.evaluate('()=>document.documentElement.scrollWidth<=innerWidth')
   await page.screenshot(path=str(OUT/'glucose-desktop.png'),full_page=True)
   assert not errors,errors
  await test('09 Mobile desktop layout and no JavaScript errors',layout_check)
  async def states_check():
   nonlocal mode
   mode='empty';await page.locator('#analytics-range').select_option('7d');await page.locator('#daily-glucose-chart').get_by_text('No glucose readings for this date. Choose another day.').wait_for()
   assert await page.locator('#patterns-chart svg').count()==0
   mode='error';await page.locator('#analytics-range').select_option('14d');await page.locator('#reports-status').get_by_text('Glucose reports could not be loaded. Check your connection and retry.').wait_for()
   assert await page.locator('#daily-glucose-chart svg').count()==0
   mode='normal';await page.locator('#analytics-range').select_option('7d');await page.locator('#daily-glucose-chart svg').wait_for()
  await test('10 Empty error recovery clears stale charts',states_check)
  await browser.close()
 (OUT/'test-results.json').write_text(json.dumps({'passed':sum(r['passed'] for r in results),'total':len(results),'scope':'Synthetic browser API fixtures on published app; no live record mutations','tests':results},indent=2))
 print(json.dumps(results,indent=2));assert all(r['passed'] for r in results)
asyncio.run(main())
