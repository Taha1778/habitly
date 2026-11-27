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
  let pending = false, loading = false, reloadRequested = false, fingerprint = '', completed = new Set();
  const icon = path => '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+path+'</svg>';
  const chatIcon = icon('<path d="M21 11.5a8.4 8.4 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.4 8.4 0 0 1-3.8-.9L3 21l1.9-5.7a8.4 8.4 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6A8.4 8.4 0 0 1 12.5 3h.5a8.5 8.5 0 0 1 8 8v.5Z"/>');
  function resize(){input.style.height='auto';input.style.height=Math.min(input.scrollHeight,140)+'px';send.disabled=pending || !input.value.trim() || !!window.HabitlyVoice?.isBusy(input);}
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
        message('user',m.message);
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
  async function post(url,data){const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});const out=await r.json();if(!r.ok)throw Error(out.error||'Could not send. Try again.');return out;}
  document.querySelector('#chat-form').addEventListener('submit',async event=>{
    event.preventDefault();const text=input.value.trim();if(!text||pending)return;
    pending=true;resize();notice.textContent='Sending…';
    let outbox;try{outbox=JSON.parse(localStorage.getItem('habitly-chat-outbox')||'null');}catch{}
    if(!outbox||outbox.message!==text)outbox={message:text,client_id:crypto.randomUUID()};
    localStorage.setItem('habitly-chat-outbox',JSON.stringify(outbox));
    try{await post('/api/chat',{conversation_id:conversation,...outbox});localStorage.removeItem('habitly-chat-outbox');input.value='';saveDraft();await load();log.scrollTop=log.scrollHeight;}
    catch(e){pending=false;resize();notice.textContent=e.message;}
  });
  document.querySelector('[data-page="chat"]').addEventListener('click',()=>{page.hidden=false;void load();resize();});
  setInterval(()=>{if(!document.hidden&&document.body.dataset.page==='chat'&&pending)void load();},2000);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden&&document.body.dataset.page==='chat')void load();});
  window.addEventListener('habitly-open-chat',()=>{page.hidden=false;void load();resize();});
})();
