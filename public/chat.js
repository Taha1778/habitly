(() => {
  const page = document.querySelector('#chat-page');
  const log = document.querySelector('#chat-log');
  const input = document.querySelector('#chat-input');
  const send = document.querySelector('#chat-send');
  const notice = document.querySelector('#chat-notice');
  let conversation = localStorage.getItem('habitly-chat-id');
  if (!conversation || !/^[0-9a-f-]{36}$/.test(conversation)) {
    conversation = crypto.randomUUID(); localStorage.setItem('habitly-chat-id', conversation);
  }
  let pending = false, loading = false, reloadRequested = false, fingerprint = '', completed = new Set(), photos = [], mediaBusy = false;
  const photoInput=document.querySelector('#chat-photo-input'),previews=document.querySelector('#chat-photo-previews'),camera=document.querySelector('#chat-camera'),barcode=document.querySelector('#chat-barcode');
  const icon = path => '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+path+'</svg>';
  const chatIcon = icon('<path d="M21 11.5a8.4 8.4 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.4 8.4 0 0 1-3.8-.9L3 21l1.9-5.7a8.4 8.4 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6A8.4 8.4 0 0 1 12.5 3h.5a8.5 8.5 0 0 1 8 8v.5Z"/>');
  function resize(){input.style.height='auto';input.style.height=Math.min(input.scrollHeight,140)+'px';send.disabled=pending || mediaBusy || (!input.value.trim()&&!photos.length) || !!window.HabitlyVoice?.isBusy(input);camera.disabled=pending||mediaBusy;barcode.disabled=pending||mediaBusy;previews.querySelectorAll('button').forEach(button=>button.disabled=pending||mediaBusy);}
  function saveDraft(){localStorage.setItem('habitly-chat-draft',input.value);resize();}
  input.value=localStorage.getItem('habitly-chat-draft')||'';resize();
  input.addEventListener('input',saveDraft);
  input.addEventListener('keydown',event=>{if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();if(!send.disabled)document.querySelector('#chat-form').requestSubmit();}});
  function empty(){
    const el=document.createElement('div');el.className='chat-empty';
    el.innerHTML=chatIcon+'<h2>What would you like to do?</h2><p>Ask about your records or tell me what to change.</p><div class="chat-suggestions"><button type="button">Summarize my meals today</button><button type="button">Show my nutrition targets</button></div>';
    el.querySelectorAll('button').forEach(button=>button.addEventListener('click',()=>{input.value=button.textContent;saveDraft();input.focus();}));
    log.append(el);
  }
  function message(role,text){
    const el=document.createElement('article');el.className='chat-message '+role;
    if(role==='assistant'){const label=document.createElement('span');label.className='chat-speaker';label.textContent='Antigravity';el.append(label);}
    const content=document.createElement('p');content.className='chat-text';content.textContent=text;el.append(content);log.append(el);return el;
  }
  async function load(){
    if(loading){reloadRequested=true;return;}loading=true;
    try{
      const r=await fetch('/api/chat?conversation_id='+encodeURIComponent(conversation),{cache:'no-store'});
      const data=await r.json();if(!r.ok)throw Error(data.error||'Could not load chat.');
      const next=JSON.stringify(data.messages);
      pending=data.messages.some(m=>m.status==='queued'||m.status==='working');resize();
      if(next===fingerprint)return;
      const nearBottom=log.scrollHeight-log.scrollTop-log.clientHeight<100,firstRender=!fingerprint;
      fingerprint=next;log.replaceChildren();
      if(!data.messages.length)empty();
      for(const m of data.messages){
        const userMessage=message('user',m.message);
        if(m.photos?.length){const images=document.createElement('div');images.className='chat-message-photos';for(const photo of m.photos){let url;try{url=new URL(photo.url,location.origin)}catch{continue}if(url.origin!==location.origin||!url.pathname.startsWith('/api/chat/photos/'))continue;const link=document.createElement('a');link.href=url.href;link.target='_blank';link.rel='noopener';const image=document.createElement('img');image.src=url.href;image.alt='Photo sent with this message';image.loading='lazy';link.append(image);images.append(link)}userMessage.append(images);}
        const reply=message('assistant',m.reply||(m.status==='queued'?'Waiting for Antigravity…':'Working on it…'));
        if(m.status==='queued'||m.status==='working')reply.classList.add('chat-pending');
        if(m.changes.length){
          const list=document.createElement('ul');list.className='chat-changes';list.setAttribute('aria-label','Saved changes');
          for(const change of m.changes){const item=document.createElement('li');item.innerHTML=icon('<path d="m5 12 4 4L19 6"/>');const text=document.createElement('span');text.textContent=change.label;item.append(text);list.append(item);}reply.append(list);
          const changeVersion=m.id+':'+m.changes.length;
          if(!completed.has(changeVersion)){completed.add(changeVersion);window.dispatchEvent(new CustomEvent('habitly-data-changed'));}
        }
        if(m.status==='failed'&&!m.changes.length&&m.retryable!==false){
          const retry=document.createElement('button');retry.type='button';retry.className='chat-retry';retry.textContent='Try again';
          retry.addEventListener('click',async()=>{retry.disabled=true;try{await post('/api/chat/retry',{conversation_id:conversation,job_id:m.id});await load();}catch(e){notice.textContent=e.message;retry.disabled=false;}});reply.append(retry);
        }
      }
      if(nearBottom||firstRender)log.scrollTop=log.scrollHeight;
      notice.textContent='';
    }catch(e){notice.textContent=e.message||'Chat could not connect. Try again shortly.';}
    finally{loading=false;if(reloadRequested){reloadRequested=false;void load();}}
  }
  async function post(url,data){const multipart=data instanceof FormData;const r=await fetch(url,{method:'POST',...(multipart?{}:{headers:{'Content-Type':'application/json'}}),body:multipart?data:JSON.stringify(data)});const out=await r.json();if(!r.ok)throw Error(out.error||'Could not send. Try again.');return out;}
  document.querySelector('#chat-form').addEventListener('submit',async event=>{
    event.preventDefault();const text=input.value.trim()||(photos.length?'What can you tell me about this food?':'');if(!text||pending||mediaBusy||window.HabitlyVoice?.isBusy(input))return;
    pending=true;resize();notice.textContent='Sending…';
    let outbox;try{outbox=JSON.parse(localStorage.getItem('habitly-chat-outbox')||'null');}catch{}
    const photoSignature=photos.map(photo=>photo.signature).join(',');if(!outbox||outbox.message!==text||outbox.photo_signature!==photoSignature)outbox={message:text,photo_signature:photoSignature,client_id:crypto.randomUUID()};
    localStorage.setItem('habitly-chat-outbox',JSON.stringify(outbox));
    try{let body={conversation_id:conversation,client_id:outbox.client_id,message:text};if(photos.length){const form=new FormData();for(const [key,value] of Object.entries(body))form.set(key,value);for(const photo of photos)form.append('photos',photo.file,photo.file.name);body=form}await post('/api/chat',body);localStorage.removeItem('habitly-chat-outbox');input.value='';clearPhotos();saveDraft();await load();log.scrollTop=log.scrollHeight;}
    catch(e){pending=false;resize();notice.textContent=e.message;}
  });

  function renderPhotos(){previews.replaceChildren();previews.hidden=!photos.length;for(const photo of photos){const item=document.createElement('div');item.className='chat-photo-preview';const image=document.createElement('img');image.src=photo.url;image.alt=photo.file.name;const fallback=document.createElement('span');fallback.className='chat-photo-name';fallback.textContent=photo.file.name;fallback.hidden=true;image.addEventListener('error',()=>{image.hidden=true;fallback.hidden=false});const remove=document.createElement('button');remove.type='button';remove.className='chat-photo-remove';remove.setAttribute('aria-label','Remove '+photo.file.name);remove.innerHTML=icon('<path d="m6 6 12 12M18 6 6 18"/>');remove.addEventListener('click',()=>{if(pending||mediaBusy)return;URL.revokeObjectURL(photo.url);photos=photos.filter(item=>item!==photo);renderPhotos()});item.append(image,fallback,remove);previews.append(item)}resize()}
  function clearPhotos(){for(const photo of photos)URL.revokeObjectURL(photo.url);photos=[];photoInput.value='';renderPhotos()}
  camera.addEventListener('click',()=>{if(window.HabitlyVoice?.isBusy(input)){notice.textContent='Finish dictation before opening the camera.';return}photoInput.click()});
  photoInput.addEventListener('change',async()=>{const files=[...photoInput.files];photoInput.value='';if(!files.length)return;if(photos.length+files.length>4){notice.textContent='Add up to 4 photos to one message.';return}if(files.some(file=>!['image/jpeg','image/png','image/webp','image/heic','image/heif'].includes(file.type)&&!(!file.type&&/\.(heic|heif)$/i.test(file.name)))){notice.textContent='Choose JPEG, PNG, WebP, or HEIC photos.';return}if([...photos.map(photo=>photo.file),...files].reduce((sum,file)=>sum+file.size,0)>12*1024*1024-32768){notice.textContent='Photos must total less than 12 MB.';return}mediaBusy=true;resize();notice.textContent='Preparing photos…';try{for(const file of files){const digest=await crypto.subtle.digest('SHA-256',await file.arrayBuffer());const signature=Array.from(new Uint8Array(digest),byte=>byte.toString(16).padStart(2,'0')).join('');if(!photos.some(photo=>photo.signature===signature))photos.push({file,signature,url:URL.createObjectURL(file)})}notice.textContent=''}catch{notice.textContent='The photo could not be prepared. Choose it again.'}finally{mediaBusy=false;renderPhotos()}});
  const scanner=document.querySelector('#chat-barcode-dialog'),video=document.querySelector('#chat-scanner-video'),scannerStatus=document.querySelector('#chat-scanner-status'),barcodeInput=document.querySelector('#chat-barcode-value');let scannerSession=0,scannerStream=null,scannerControls=null,frameTimer=null;
  function stopScanner(){scannerSession++;clearTimeout(frameTimer);frameTimer=null;try{const stopped=scannerControls?.stop();stopped?.catch?.(()=>{})}catch{}scannerControls=null;if(scannerStream)scannerStream.getTracks().forEach(track=>track.stop());scannerStream=null;const stream=video.srcObject;if(stream?.getTracks)stream.getTracks().forEach(track=>track.stop());video.srcObject=null}
  function closeScanner(){stopScanner();if(scanner.open)scanner.close();barcode.focus()}
  function validBarcode(raw){if(!/^(?:\d{8}|\d{12}|\d{13})$/.test(raw))return false;const digits=[...raw].map(Number),check=digits.pop();return (10-digits.reverse().reduce((sum,value,index)=>sum+value*(index%2?1:3),0)%10)%10===check}
  function addBarcode(raw){const value=String(raw||'').trim();if(!validBarcode(value)){scannerStatus.textContent='Enter a valid 8, 12, or 13-digit EAN or UPC barcode, including its check digit.';return false}const prefix=input.value.trim(),text=(prefix?prefix+'\n':'Tell me about this product.\n')+'Scanned product barcode: '+value;if(text.length>6000){scannerStatus.textContent='Your draft is full. Shorten it before adding a barcode.';return false}input.value=text;saveDraft();closeScanner();notice.textContent='Barcode added to your draft. Send when you are ready.';input.focus();return true}
  function cameraError(error){scannerStatus.textContent=error?.name==='NotAllowedError'?'Camera permission is blocked. Allow camera access in your browser settings, or enter the barcode below.':error?.name==='NotFoundError'?'No camera was found. Enter the barcode below.':'The camera could not start. Try again or enter the barcode below.'}
  async function openScanner(){stopScanner();scanner.showModal();barcodeInput.value='';scannerStatus.textContent='Starting the camera…';const session=scannerSession;if(!navigator.mediaDevices?.getUserMedia){scannerStatus.textContent='Camera scanning is unavailable in this browser. Enter the barcode below.';return}try{if(window.BarcodeDetector){const supported=await BarcodeDetector.getSupportedFormats(),formats=['ean_13','ean_8','upc_a'].filter(format=>supported.includes(format));if(formats.length){const detector=new BarcodeDetector({formats});const stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'},width:{ideal:1280},height:{ideal:720}},audio:false});if(session!==scannerSession||!scanner.open){stream.getTracks().forEach(track=>track.stop());return}scannerStream=stream;video.srcObject=stream;await video.play();scannerStatus.textContent='Center the barcode in the frame. You can also enter its digits below.';const scan=async()=>{if(session!==scannerSession||!scanner.open)return;try{const codes=await detector.detect(video);for(const code of codes)if(validBarcode(code.rawValue)){addBarcode(code.rawValue);return}}catch{}if(session===scannerSession&&scanner.open)frameTimer=setTimeout(scan,180)};scan();return}}if(window.ZXingBrowser?.BrowserMultiFormatReader){const reader=new ZXingBrowser.BrowserMultiFormatReader();const controls=await reader.decodeFromConstraints({video:{facingMode:{ideal:'environment'},width:{ideal:1280},height:{ideal:720}},audio:false},video,(result,error,control)=>{if(session!==scannerSession||!scanner.open){control?.stop();return}if(result&&validBarcode(result.getText())){scannerControls=control;addBarcode(result.getText())}});if(session!==scannerSession||!scanner.open){controls.stop();video.srcObject?.getTracks?.().forEach(track=>track.stop());return}scannerControls=controls;scannerStream=video.srcObject;scannerStatus.textContent='Center the barcode in the frame. You can also enter its digits below.';return}scannerStatus.textContent='No compatible camera scanner is available. Enter the barcode below.'}catch(error){if(session===scannerSession&&scanner.open){stopScanner();cameraError(error)}}}
  barcode.addEventListener('click',()=>{if(window.HabitlyVoice?.isBusy(input)){notice.textContent='Finish dictation before opening the camera.';return}void openScanner()});
  document.querySelector('#chat-scanner-close').addEventListener('click',closeScanner);scanner.addEventListener('cancel',event=>{event.preventDefault();closeScanner()});scanner.addEventListener('close',stopScanner);document.querySelector('#chat-barcode-add').addEventListener('click',()=>addBarcode(barcodeInput.value));barcodeInput.addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();addBarcode(barcodeInput.value)}});
  document.querySelectorAll('.page-tab').forEach(tab=>tab.addEventListener('click',()=>{if(tab.dataset.page!=='chat'&&scanner.open)closeScanner()}));document.addEventListener('visibilitychange',()=>{if(document.hidden&&scanner.open)closeScanner()});window.addEventListener('pagehide',stopScanner);
  window.HabitlyChat={hasPendingAttachments:()=>photos.length>0||mediaBusy||scanner.open};

  document.querySelector('[data-page="chat"]').addEventListener('click',()=>{page.hidden=false;void load();resize();});
  setInterval(()=>{if(!document.hidden&&document.body.dataset.page==='chat'&&pending)void load();},2000);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden&&document.body.dataset.page==='chat')void load();});
  window.addEventListener('habitly-open-chat',()=>{page.hidden=false;void load();resize();});
})();
