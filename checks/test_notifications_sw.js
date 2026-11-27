// Service-worker push/click contract tests using mocked browser objects.
const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict'),path=require('node:path');
const handlers={},shown=[],messages=[],opened=[],focused=[],ORIGIN='https://habitly.test';let windows=[],pending;
const self={location:{origin:ORIGIN},addEventListener:(type,fn)=>handlers[type]=fn,registration:{showNotification:async(title,options)=>shown.push({title,options})},clients:{matchAll:async()=>windows,openWindow:async(url)=>opened.push(url),claim:async()=>{}},skipWaiting:()=>{}};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../public/sw.js'),'utf8'),{self,URL,caches:{},fetch:()=>{}});
async function push(data){handlers.push({data:data===null?null:{json:()=>data},waitUntil:promise=>pending=promise});await pending}
async function click(data){handlers.notificationclick({notification:{data,close:()=>{}},waitUntil:promise=>pending=promise});await pending}
const results=[];async function check(name,fn){try{await fn();results.push({name,status:'passed',kind:'service worker event fixture'})}catch(error){results.push({name,status:'failed',error:String(error)})}console.log(JSON.stringify(results.at(-1)))}
(async()=>{
 await check('notification-sw01 encrypted-push payload becomes visible notification',async()=>{await push({id:'one',title:'Weekly ranges',body:'In range 70%',url:'/#report-range',tag:'weekly'});assert.equal(shown.at(-1).title,'Weekly ranges');assert.equal(shown.at(-1).options.body,'In range 70%')});
 await check('notification-sw02 notification includes persistent id and destination',async()=>{assert.equal(shown.at(-1).options.data.id,'one');assert.equal(shown.at(-1).options.data.url,ORIGIN+'/#report-range')});
 await check('notification-sw03 external push destination is replaced by home',async()=>{await push({url:'https://evil.example/'});assert.equal(shown.at(-1).options.data.url,ORIGIN+'/')});
 await check('notification-sw04 javascript destination is rejected',async()=>{await push({url:'javascript:alert(1)'});assert.equal(shown.at(-1).options.data.url,ORIGIN+'/')});
 await check('notification-sw05 empty payload still displays useful notification',async()=>{await push(null);assert.equal(shown.at(-1).title,'Habitly');assert.equal(shown.at(-1).options.body,'You have a new reminder.')});
 await check('notification-sw06 open pages receive inbox-refresh message',async()=>{windows=[{url:ORIGIN+'/',postMessage:message=>messages.push(message)}];await push({title:'Reminder'});assert.equal(messages.at(-1).type,'habitly-notification-received')});
 await check('notification-sw07 clicking reuses and focuses existing app',async()=>{windows=[{url:ORIGIN+'/',focus:async()=>focused.push(true),postMessage:message=>messages.push(message)}];await click({id:'two',url:'/?meal=lunch'});assert.equal(focused.length,1);assert.equal(messages.at(-1).type,'habitly-notification-open');assert.equal(messages.at(-1).id,'two')});
 await check('notification-sw08 click opens installed app when no page exists',async()=>{windows=[];await click({url:'/?meal=dinner'});assert.equal(opened.at(-1),ORIGIN+'/?meal=dinner')});
 await check('notification-sw09 tampered external click cannot open external origin',async()=>{await click({url:'https://evil.example/'});assert.equal(opened.at(-1),ORIGIN+'/')});
 await check('notification-sw10 notification icons use same-origin app assets',async()=>{assert.equal(shown.at(-1).options.icon,'/icon-192.png');assert.equal(shown.at(-1).options.badge,'/icon-192.png')});
 const out=path.join(__dirname,'../.impeccable/review/notifications/sw-results.json');fs.mkdirSync(path.dirname(out),{recursive:true});fs.writeFileSync(out,JSON.stringify(results,null,2));if(results.some(item=>item.status==='failed'))process.exitCode=1;
})();
