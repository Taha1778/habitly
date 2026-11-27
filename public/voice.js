(() => {
  const bindings=[];let active=null;
  const mic='<svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="2.5" width="6" height="12" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3M9 22h6"/></svg>';
  const stop='<svg class="ui-icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>';
  window.HabitlyVoice={get busy(){return !!active;},isBusy:input=>bindings.some(b=>b.input===input&&b.session),bind};
  function bind({button,input,status,send}){
    const b={button,input,status,send,session:null};bindings.push(b);
    button.setAttribute('aria-pressed','false');
    const cancel=document.createElement('button');cancel.type='button';cancel.className='voice-cancel';cancel.textContent='Cancel dictation';cancel.hidden=true;status.after(cancel);b.cancel=cancel;
    cancel.onclick=()=>cancelSession(b);
    button.onclick=()=>{if(b.session){if(b.session.phase==='recording')void stopSession(b);else if(b.session.phase==='failed')void transcribe(b,true);else if(b.session.phase==='requesting')cancelSession(b);return;}void start(b);};
    send?.addEventListener('click',event=>{if(b.session){event.preventDefault();event.stopImmediatePropagation();status.textContent='Finish dictation before sending.';}},true);
    input.form?.addEventListener('submit',event=>{if(b.session){event.preventDefault();event.stopImmediatePropagation();status.textContent='Finish dictation before sending.';}},true);
    return b;
  }
  function ui(b){
    const s=b.session,phase=s?.phase;
    b.button.classList.toggle('listening',phase==='recording');
    b.button.setAttribute('aria-pressed',String(phase==='recording'));
    const label=phase==='recording'?'Stop dictation':phase==='requesting'?'Cancel microphone request':phase==='failed'?'Retry transcription':phase==='transcribing'?'Transcribing recording':b.input.id==='chat-input'?'Dictate message':'Dictate meal';
    b.button.setAttribute('aria-label',label);b.button.title=label;
    b.button.innerHTML=phase==='recording'?stop:mic;b.button.disabled=phase==='transcribing';
    b.cancel.hidden=!s;b.input.readOnly=!!s;
    if(s&&b.send)b.send.disabled=true;
    b.input.dispatchEvent(new Event('input',{bubbles:true}));
  }
  function release(s){clearInterval(s.timer);s.stream?.getTracks().forEach(t=>t.stop());s.source?.disconnect();s.node?.disconnect();if(s.context&&s.context.state!=='closed')void s.context.close().catch(()=>{});}
  function finish(b,message){const s=b.session;if(!s)return;release(s);b.session=null;if(active===b)active=null;if(b.send)b.send.disabled=s.sendWasDisabled;ui(b);b.status.textContent=message;}
  function cancelSession(b){const s=b.session;if(!s)return;s.cancelled=true;s.controller?.abort();b.input.value=s.base;finish(b,'Dictation cancelled.');}
  function errorMessage(e){return ({NotAllowedError:'Microphone access is blocked. Allow Microphone for Habitly in your browser’s site settings, then try again.',NotFoundError:'No microphone was found. Connect or enable a microphone, then try again.',NotReadableError:'Your microphone is busy or unavailable. Close other recording apps and try again.',SecurityError:'Open Habitly directly over HTTPS to use the microphone.'})[e?.name]||'The microphone could not start. Check its permission and try again.';}
  async function start(b){
    if(active){b.status.textContent='Finish the other dictation first.';return;}
    if(b.input.maxLength>0&&b.input.value.length>=b.input.maxLength){b.status.textContent='This message is full. Shorten it before adding dictation.';return;}
    if(!window.isSecureContext||!navigator.mediaDevices?.getUserMedia){b.status.textContent='Open Habitly in Safari or Chrome over HTTPS to use the microphone.';return;}
    const Context=window.AudioContext||window.webkitAudioContext;
    if(!Context){b.status.textContent='Audio recording is unavailable in this browser. Try Safari or Chrome.';return;}
    const s={phase:'requesting',base:b.input.value,chunks:[],length:0,sendWasDisabled:b.send?.disabled,cancelled:false,inflight:false,stopped:false,lastText:'',lastLength:0};b.session=s;active=b;ui(b);b.status.textContent='Allow microphone access to start…';
    try{
      // Resume inside the user gesture; Safari requires this for audio capture.
      s.context=new Context();const resumed=s.context.resume().catch(()=>{});
      const stream=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true},video:false});
      if(s.cancelled){stream.getTracks().forEach(t=>t.stop());return;}
      s.stream=stream;await resumed;
      if(s.cancelled){release(s);return;}
      s.source=s.context.createMediaStreamSource(stream);
      const collect=data=>{if(typeof data==='string'){if(data==='flushed')s.flushed?.();return;}if(s.cancelled||s.stopped)return;s.chunks.push(new Float32Array(data));s.length+=data.length;};
      if(s.context.audioWorklet&&window.AudioWorkletNode){
        try{
          await s.context.audioWorklet.addModule('/voice-worklet.js');
          if(s.cancelled)return;
          s.node=new AudioWorkletNode(s.context,'habitly-capture');s.node.port.onmessage=e=>collect(e.data);
        }catch{/* Older browsers can still capture through the compatible audio node. */}
      }
      if(!s.node){
        s.node=s.context.createScriptProcessor(4096,1,1);s.node.onaudioprocess=e=>{collect(e.inputBuffer.getChannelData(0));e.outputBuffer.getChannelData(0).fill(0);};
      }
      s.source.connect(s.node);s.node.connect(s.context.destination);
      s.phase='recording';s.started=Date.now();ui(b);
      const tick=()=>{if(s.stopped||s.cancelled)return;const secs=Math.floor((Date.now()-s.started)/1000);b.status.textContent='Listening · '+Math.floor(secs/60)+':'+String(secs%60).padStart(2,'0')+' · Tap the microphone to stop';if(secs>=60){void stopSession(b);return;}if(Date.now()-s.started>=850&&Date.now()-(s.lastRequest||0)>=1500)void transcribe(b,false);};
      tick();s.timer=setInterval(tick,150);
      stream.getAudioTracks().forEach(t=>t.onended=()=>{if(!s.stopped&&!s.cancelled)void stopSession(b);});
    }catch(e){if(!s.cancelled)finish(b,errorMessage(e));}
  }
  function wav(s){
    // Whisper consumes 16 kHz audio. Downsample before upload to cut payloads
    // to one third on a typical 48 kHz microphone, without dropping speech range.
    const rate=16000,ratio=s.context.sampleRate/rate;
    const sourceLength=Math.min(s.length,Math.floor(s.context.sampleRate*60));
    const frames=Math.floor(sourceLength/ratio),source=new Float32Array(sourceLength);
    let copied=0;for(const chunk of s.chunks){const count=Math.min(chunk.length,sourceLength-copied);source.set(chunk.subarray(0,count),copied);copied+=count;if(copied>=sourceLength)break;}
    const data=new ArrayBuffer(44+frames*2),view=new DataView(data);
    const word=(offset,text)=>{for(let i=0;i<text.length;i++)view.setUint8(offset+i,text.charCodeAt(i));};
    word(0,'RIFF');view.setUint32(4,36+frames*2,true);word(8,'WAVE');word(12,'fmt ');view.setUint32(16,16,true);view.setUint16(20,1,true);view.setUint16(22,1,true);view.setUint32(24,rate,true);view.setUint32(28,rate*2,true);view.setUint16(32,2,true);view.setUint16(34,16,true);word(36,'data');view.setUint32(40,frames*2,true);
    for(let i=0;i<frames;i++){const start=i*ratio,end=(i+1)*ratio;let sum=0;for(let j=Math.floor(start);j<Math.ceil(end);j++)sum+=source[j]*Math.max(0,Math.min(end,j+1)-Math.max(start,j));const sample=Math.max(-1,Math.min(1,sum/ratio));view.setInt16(44+2*i,sample<0?sample*32768:sample*32767,true);}
    return new Blob([data],{type:'audio/wav'});
  }
  async function stopSession(b){
    const s=b.session;if(!s||s.stopped)return;
    clearInterval(s.timer);s.phase='transcribing';ui(b);b.status.textContent='Finishing transcription…';
    // Drain the worklet before stopping the tracks so the final words survive.
    if(s.node?.port){await new Promise(resolve=>{s.flushed=resolve;s.node.port.postMessage('flush');setTimeout(resolve,150);});}
    s.stopped=true;release(s);
    if(s.inflight){s.finalRequested=true;s.controller.abort();return;}
    void transcribe(b,true);
  }
  async function transcribe(b,final){
    const s=b.session;if(!s||s.cancelled||s.inflight)return;
    if(!final&&s.length<=s.lastLength)return;
    const doneMessage=()=>s.truncated?'Text limit reached. Only the text shown was added.':s.lastText?'Dictation added. Review it, then send.':'No speech was heard. Tap the microphone and try again.';
    if(final&&s.lastMode==='final'&&s.length===s.lastLength&&s.lastSucceeded){finish(b,doneMessage());return;}
    if(s.length<100){if(final)finish(b,'No audio was recorded. Tap the microphone and try again.');return;}
    s.inflight=true;s.lastRequest=Date.now();s.lastLength=s.length;s.lastSucceeded=false;s.lastMode=final?'final':'live';s.controller=new AbortController();
    if(final){s.phase='transcribing';ui(b);b.status.textContent='Finishing transcription…';}
    const timeout=setTimeout(()=>s.controller.abort(),75000);
    try{
      const response=await fetch('/api/transcribe',{method:'POST',headers:{'Content-Type':'audio/wav','X-Voice-Mode':s.lastMode},body:wav(s),signal:s.controller.signal});
      const result=await response.json();if(!response.ok)throw Error(result.error||'Transcription could not finish.');if(s.cancelled)return;
      s.lastSucceeded=true;
      if(result.text?.trim()){
        s.lastText=result.text.trim();const prefix=s.base+(s.base&&!/\s$/.test(s.base)?' ':'');
        const text=prefix+s.lastText;s.truncated=b.input.maxLength>0&&text.length>b.input.maxLength;b.input.value=s.truncated?text.slice(0,b.input.maxLength):text;
        b.input.dispatchEvent(new Event('input',{bubbles:true}));b.input.scrollTop=b.input.scrollHeight;
      }
      if(final)finish(b,doneMessage());
    }catch(e){if(s.cancelled)return;if(final){s.phase='failed';ui(b);b.status.textContent=(e.name==='AbortError'?'Transcription timed out.':e.message)+' Tap the microphone to retry this recording, or cancel.';}}
    finally{clearTimeout(timeout);s.inflight=false;if(s.finalRequested&&!s.cancelled&&b.session===s){s.finalRequested=false;void transcribe(b,true);}}
  }
  document.addEventListener('visibilitychange',()=>{if(document.hidden&&active?.session?.phase==='recording')void stopSession(active);});
  document.querySelectorAll('.page-tab,#meal-dock-close').forEach(el=>el.addEventListener('click',()=>{if(active?.session?.phase==='recording')void stopSession(active);}));
  window.addEventListener('pagehide',()=>{if(active){active.session.cancelled=true;release(active.session);}});
  bind({button:document.querySelector('#voice'),input:document.querySelector('#description'),status:document.querySelector('#status'),send:document.querySelector('#send')});
  bind({button:document.querySelector('#chat-voice'),input:document.querySelector('#chat-input'),status:document.querySelector('#chat-voice-status'),send:document.querySelector('#chat-send')});
})();
