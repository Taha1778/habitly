(() => {
  let versions=null,source=null,busy=false;
  const draftKey='habitly-hot-reload-draft';
  const editable='input:not([type=file]):not([type=hidden]),textarea,select';
  function remember(){
    const fields={};document.querySelectorAll(editable).forEach(e=>{if(e.id)fields[e.id]={value:e.value,checked:e.checked};});
    sessionStorage.setItem(draftKey,JSON.stringify({page:document.body.dataset.page||'meals',fields,dock:!document.querySelector('#meal-dock').classList.contains('collapsed')}));
  }
  const saved=sessionStorage.getItem(draftKey);
  if(saved){
    sessionStorage.removeItem(draftKey);
    try{const draft=JSON.parse(saved);for(const [id,state]of Object.entries(draft.fields)){const e=document.getElementById(id);if(e){e.value=state.value;if(e.type==='checkbox')e.checked=state.checked;e.dispatchEvent(new Event('input',{bubbles:true}));}}
      const tab=document.querySelector('.page-tab[data-page="'+draft.page+'"]');if(tab)tab.click();if(draft.dock&&draft.page==='meals')document.querySelector('#meal-dock-open').click();
    }catch{}
  }
  async function check(){
    if(document.hidden||busy||window.HabitlyVoice?.busy)return;busy=true;
    try{
      const r=await fetch('/api/app-version',{cache:'no-store'});if(!r.ok)return;
      const next=(await r.json()).files;
      if(!versions){versions=next;source=await fetch('/',{cache:'no-store'}).then(r=>r.text());return;}
      if(JSON.stringify(versions)===JSON.stringify(next))return;
      const changed=Object.keys(next).filter(key=>versions[key]!==next[key]);
      if(changed.every(key=>key.endsWith('.css'))){
        const swaps=[];
        for(const name of changed)document.querySelectorAll('link[rel=stylesheet]').forEach(link=>{if(new URL(link.href).pathname==='/'+name)swaps.push(new Promise((resolve,reject)=>{const fresh=link.cloneNode();fresh.href='/'+name+'?v='+next[name];fresh.onload=()=>{link.remove();resolve();};fresh.onerror=()=>{fresh.remove();reject(Error('Styles could not reload'));};link.after(fresh);}));});
        await Promise.all(swaps);versions=next;return;
      }
      if(changed.length===1&&changed[0]==='index.html'&&source){
        const html=await fetch('/',{cache:'no-store'}).then(r=>r.text());
        const before=new DOMParser().parseFromString(source,'text/html'),after=new DOMParser().parseFromString(html,'text/html');
        before.querySelectorAll('style').forEach(el=>el.remove());after.querySelectorAll('style').forEach(el=>el.remove());
        if(before.documentElement.outerHTML===after.documentElement.outerHTML){
          const updated=new DOMParser().parseFromString(html,'text/html');
          const current=[...document.querySelectorAll('head>style')],styles=[...updated.querySelectorAll('head>style')];
          styles.forEach((el,i)=>{if(current[i])current[i].textContent=el.textContent;else document.head.insertBefore(el.cloneNode(true),document.querySelector('link[rel=stylesheet]'));});
          current.slice(styles.length).forEach(el=>el.remove());
          versions=next;source=html;return;
        }
      }
      // Never discard selected photos or an in-flight form submission.
      if(window.HabitlyChat?.hasPendingAttachments?.())return;
      const bodyForm=document.querySelector('#body-form');
      if(bodyForm&&!bodyForm.hidden)return;
      if(document.querySelector('#body-upload-button')?.disabled)return;
      if(document.querySelector('input[type=file]')&&[...document.querySelectorAll('input[type=file]')].some(e=>e.files.length))return;
      if(typeof draftBarcodeParts!=='undefined'&&draftBarcodeParts.length)return;
      if(typeof barcodeMealItems!=='undefined'&&barcodeMealItems.length)return;
      if(document.querySelector('#send')?.disabled&&document.querySelector('#description')?.value.trim())return;
      remember();location.reload();
    }catch{}finally{busy=false;}
  }
  setInterval(check,2000);void check();
})();
