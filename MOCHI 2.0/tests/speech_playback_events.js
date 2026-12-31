// Test the actual local speech Player with a controllable browser media clock.
// The optional WAV path exercises the exact same envelope parser on real speech.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

global.window = global;
window.MochiVoiceProfile = {controls: [], neural_defaults: {clear_identity: {rate: .95}, strength: .5, noise: .1}};
window.addEventListener = () => {};
global.localStorage = {getItem: () => null};
let elements = [], playMode = 'success', released = 0;
global.URL = {createObjectURL: () => 'blob:mock', revokeObjectURL: () => {released++;}};
class Media extends EventTarget {
  constructor() {
    super();
    this.dataset = {};
    this.paused = true;
    this.ended = false;
    this.muted = false;
    this.volume = 1;
    this.seeking = false;
    this.readyState = 4;
    this.currentTime = 0;
  }
  fire(event) { this.dispatchEvent(new Event(event)); }
  play() {
    if (playMode === 'throw') throw new Error('sync play error');
    if (playMode === 'reject') return Promise.reject(new Error('async play error'));
    this.paused = false;
    this.fire('playing');
    return Promise.resolve();
  }
  pause() { this.paused = true; this.fire('pause'); }
  load() {}
  removeAttribute() {}
  remove() { elements = elements.filter(el => el !== this); }
}
global.document = {
  createElement: tag => {assert.equal(tag, 'audio'); return new Media();},
  body: {appendChild(el) {elements.push(el);}}
};
vm.runInThisContext(fs.readFileSync(path.join(__dirname, '../mochi_model/speech.js'), 'utf8'));
const frame = () => window.MochiSpeech.lipFrame();
const closed = () => assert.deepEqual(frame(), {active: false, shape: null, level: 0});
const player = new window.MochiSpeech.Player(error => {throw new Error(error);});

function fixture() {
  // Four exact 25ms bins at 8 kHz: silence, quiet, wide, silence.
  const data = Buffer.alloc(44 + 4*200*2);
  data.write('RIFF'); data.writeUInt32LE(data.length-8, 4); data.write('WAVE', 8);
  data.write('fmt ',12); data.writeUInt32LE(16,16); data.writeUInt16LE(1,20);
  data.writeUInt16LE(1,22); data.writeUInt32LE(8000,24); data.writeUInt32LE(16000,28);
  data.writeUInt16LE(2,32); data.writeUInt16LE(16,34); data.write('data',36);
  data.writeUInt32LE(data.length-44,40);
  for (let i=200; i<600; i++) data.writeInt16LE((i%2?1:-1)*(i<400?2700:12000),44+2*i);
  return new Blob([data], {type: 'audio/wav'});
}

async function start(blob, controller = new AbortController()) {
  const playing = player.play(blob, controller.signal);
  for(let i=0; elements.length===0 && i<100; i++) await new Promise(setImmediate);
  assert.equal(elements.length, 1);
  return {audio: elements[0], playing, controller};
}

async function main() {
  closed();
  const {audio, playing, controller} = await start(fixture());
  audio.currentTime = .013;
  assert.equal(frame().shape, null);
  assert.equal(frame().active, true);
  audio.currentTime = .038; assert.equal(frame().shape, 'talk1');
  audio.currentTime = .063; assert.equal(frame().shape, 'talk2');
  audio.currentTime = .088; assert.equal(frame().shape, null);
  audio.currentTime = .063;
  audio.muted = true; closed();
  audio.muted = false; assert.equal(frame().shape, 'talk2');
  audio.volume = 0; closed();
  audio.volume = .5; assert.equal(frame().shape, 'talk2');

  // A network/storage stall with a full media buffer is not an audio pause.
  audio.fire('stalled'); assert.equal(frame().shape, 'talk2');
  audio.readyState = 1; closed();
  audio.fire('waiting'); closed();
  audio.readyState = 4; closed(); // wait for actual resumed playing event
  audio.fire('playing'); assert.equal(frame().shape, 'talk2');
  audio.seeking = true; closed(); audio.fire('seeking');
  audio.currentTime = .038; audio.seeking = false; audio.fire('seeked');
  assert.equal(frame().shape, 'talk1');
  audio.pause(); closed();
  await audio.play(); assert.equal(frame().shape, 'talk1');
  controller.abort(); await playing; closed(); assert.equal(elements.length, 0); assert.equal(released, 1);

  for (const mode of ['throw','reject']) {
    playMode = mode;
    await assert.rejects(player.play(fixture(), new AbortController().signal), /play error/);
    closed(); assert.equal(elements.length,0);
  }
  playMode = 'success';
  const failed = await start(fixture());
  failed.audio.fire('error');
  await assert.rejects(failed.playing,/could not be played/); closed(); assert.equal(elements.length,0);
  const ended = await start(fixture());
  ended.audio.ended = true; ended.audio.fire('ended');
  await ended.playing; closed(); assert.equal(elements.length,0);

  // Unsupported media gets no synthetic mouth shape.
  const undecodable = await start(new Blob(['not a WAV'],{type:'audio/wav'}));
  assert.equal(frame().shape,null); player.stop(); await undecodable.playing; closed();
  assert.equal(released,6);

  // Continuous completion and interruption must release every blob and
  // hidden audio element, rather than accumulating historical recordings.
  const beforeBurst = released;
  for (let i=0; i<300; i++) {
    const item = await start(fixture());
    if (i % 2) item.controller.abort();
    else { item.audio.ended = true; item.audio.fire('ended'); }
    await item.playing;
    closed(); assert.equal(elements.length, 0);
  }
  assert.equal(released-beforeBurst, 300);

  if (process.argv[2]) {
    const bytes = fs.readFileSync(process.argv[2]);
    assert.equal(bytes.toString('ascii',0,4),'RIFF');
    assert.equal(bytes.toString('ascii',8,12),'WAVE');
    const clip = await start(new Blob([bytes],{type:'audio/wav'}));
    // Independent PCM calculation verifies the mouth reads the exact audio
    // bin associated with currentTime, including the last partial bin.
    let rate, data = null;
    for(let pos=12;pos+8<=bytes.length;) {
      const tag=bytes.toString('ascii',pos,pos+4), size=bytes.readUInt32LE(pos+4);
      if(tag==='fmt ') {assert.equal(bytes.readUInt16LE(pos+8),1); assert.equal(bytes.readUInt16LE(pos+10),1); rate=bytes.readUInt32LE(pos+12); assert.equal(bytes.readUInt16LE(pos+22),16);}
      if(tag==='data') data=bytes.subarray(pos+8,pos+8+size);
      pos+=8+size+(size%2);
    }
    assert(rate && data);
    const n=data.length/2, step=Math.max(1,Math.round(rate/40));
    const levels=[];
    for(let i=0;i<n;i+=step) {
      let sum=0, end=Math.min(i+step,n);
      for(let j=i;j<end;j++) sum+=(data.readInt16LE(2*j)/32768)**2;
      levels.push(Math.sqrt(sum/(end-i)));
    }
    const peak=Math.max(...levels), counts={closed:0,talk1:0,talk2:0};
    for(let i=0;i<levels.length;i++) {
      // Sample each bin from its true timeline, not clock elapsed since fetch.
      clip.audio.currentTime=(i*step+.5*Math.min(step,n-i*step))/rate;
      const expected=levels[i]<Math.max(.004,peak*.05)?null:levels[i]>=Math.max(.012,peak*.32)?'talk2':'talk1';
      const measured=frame();
      assert.equal(measured.active,true);
      assert(Math.abs(measured.level-levels[i])<1e-6);
      assert.equal(measured.shape,expected);
      counts[expected||'closed']++;
    }
    assert(counts.closed>0 && counts.talk1>0 && counts.talk2>0);
    clip.controller.abort(); await clip.playing; closed();
    console.log(JSON.stringify({seconds:n/rate,rate,window_ms:1000*step/rate,bins:levels.length,...counts}));
  }
  console.log('Speech playback event and audio clock checks passed.');
}
main().catch(error=>{ console.error(error); process.exitCode=1; });
