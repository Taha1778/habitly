class HabitlyCapture extends AudioWorkletProcessor {
  constructor(){super();this.buffer=new Float32Array(4096);this.offset=0;
    this.port.onmessage=e=>{if(e.data==='flush'&&this.offset){this.port.postMessage(this.buffer.slice(0,this.offset));this.offset=0;}if(e.data==='flush')this.port.postMessage('flushed');};}
  process(inputs){const channel=inputs[0]?.[0];if(channel){for(const sample of channel){this.buffer[this.offset++]=sample;if(this.offset===this.buffer.length){this.port.postMessage(this.buffer);this.offset=0;}}}return true;}
}
registerProcessor('habitly-capture',HabitlyCapture);
