// Offline playback of MOCHI's original or OpenVoice neural voice. No browser speech service.
(function () {
  'use strict';
  const {name: identityName, controls: profileControls, file_format: profileFormat,
         legacy_file_format: legacyFormat, file_limit: profileLimit, excitation_size: excitationSize,
         legacy_missing_controls: legacyMissingControls, neural_defaults: neuralDefaults} = window.MochiVoiceProfile;
  const clearIdentity = neuralDefaults.clear_identity;
  const DEMO = "Hello! I'm Mochi. This is my own voice. What shall we learn today?";
  const loadNumber = (key, fallback, min, max) => {
    try {
      const stored = localStorage.getItem(key);
      const value = stored === null ? fallback : Number(stored);
      return Number.isFinite(value) && value >= min && value <= max ? value : fallback;
    } catch (_) { return fallback; }
  };

  function validateExcitation(pulse) {
    if (pulse === null) return null;
    if (!Array.isArray(pulse) || pulse.length !== excitationSize ||
        pulse.some(value => typeof value !== 'number' || !Number.isFinite(value) || value < -1 || value > 1))
      throw new Error('Invalid reference excitation pulse.');
    const mean = pulse.reduce((a, b) => a + b, 0) / excitationSize;
    const rms = Math.sqrt(pulse.reduce((a, b) => a + b * b, 0) / excitationSize);
    if (Math.abs(mean) > .03 || rms < .035 || rms > .50 || Math.max(...pulse.map(Math.abs)) < .30)
      throw new Error('Reference excitation must be a bounded, nonflat periodic pulse.');
    return pulse.slice();
  }

  function validateDocument(document) {
    if (!document || typeof document !== 'object' || Array.isArray(document) ||
        !Object.hasOwn(document, 'format') || !Object.hasOwn(document, 'settings'))
      throw new Error('Not a MOCHI voice profile.');
    const legacy = document.format === legacyFormat;
    const current = document.format === profileFormat;
    if ((!legacy && !current) || Object.keys(document).length !== (legacy ? 2 : 3) ||
        (current && !Object.hasOwn(document, 'excitation')))
      throw new Error('Not a MOCHI voice profile.');
    const excitation = legacy ? null : validateExcitation(document.excitation);
    const {settings} = document;
    const expectedLength = profileControls.length - (legacy ? legacyMissingControls.length : 0);
    if (!settings || typeof settings !== 'object' || Array.isArray(settings) ||
        Object.keys(settings).length !== expectedLength || (legacy && legacyMissingControls.some(key => Object.hasOwn(settings, key))))
      throw new Error('Profile must contain exactly the acoustic settings.');
    const checked = Object.create(null);
    for (const {key, min, max, step, default: defaultValue} of profileControls) {
      if (legacy && legacyMissingControls.includes(key)) { checked[key] = defaultValue; continue; }
      const value = settings[key];
      if (!Object.hasOwn(settings, key) || typeof value !== 'number' ||
          !Number.isFinite(value) || value < min || value > max ||
          Math.abs((value - min) / step - Math.round((value - min) / step)) > 1e-6)
        throw new Error('Invalid acoustic setting: ' + key);
      checked[key] = value;
    }
    return {settings: checked, excitation};
  }

  // Keep requests short enough to render promptly even on small CPUs. Preserve
  // punctuation and word boundaries (very long unbroken runs are split).
  function chunks(text, limit = 220) {
    const result = [];
    let rest = String(text).replace(/https?:\/\/\S+/gi, ' link ').trim();
    while (rest) {
      if (rest.length <= limit) { result.push(rest); break; }
      const window = rest.slice(0, limit);
      const sentence = Math.max(window.lastIndexOf('. '), window.lastIndexOf('? '),
        window.lastIndexOf('! '), window.lastIndexOf('\n'));
      const boundary = sentence >= 40 ? sentence + 1 : Math.max(window.lastIndexOf(' '), window.lastIndexOf('\n'));
      const cut = boundary > 0 ? boundary : limit;
      result.push(rest.slice(0, cut).trim());
      rest = rest.slice(cut).trim();
    }
    return result.filter(part => /[\p{L}\p{N}]/u.test(part));
  }

  // All three local engines return PCM WAV. A bounded envelope is extracted
  // once per clip and read against the real audio clock. No microphone, remote
  // service or fake text-paced mouth timing is involved.
  let activePlayback = null;
  function waveEnvelope(buffer) {
    if (!(buffer instanceof ArrayBuffer) || buffer.byteLength < 44 || buffer.byteLength > 4_000_000) return null;
    const view = new DataView(buffer);
    const tag = at => String.fromCharCode(...new Uint8Array(buffer, at, 4));
    if (tag(0) !== 'RIFF' || tag(8) !== 'WAVE') return null;
    let fmt = null, data = null;
    for (let at = 12; at + 8 <= view.byteLength;) {
      const id = tag(at), size = view.getUint32(at + 4, true), begin = at + 8;
      if (size > view.byteLength - begin) return null;
      if (id === 'fmt ' && size >= 16) fmt = {
        format: view.getUint16(begin, true), channels: view.getUint16(begin + 2, true),
        rate: view.getUint32(begin + 4, true), bits: view.getUint16(begin + 14, true)
      };
      if (id === 'data') data = {begin, size};
      at = begin + size + (size & 1);
    }
    if (!fmt || !data || fmt.format !== 1 || fmt.channels !== 1 || fmt.bits !== 16 ||
        fmt.rate < 8000 || fmt.rate > 96000 || data.size < 2 || data.size % 2) return null;
    const samples = data.size / 2, step = Math.max(1, Math.round(fmt.rate / 40));
    const levels = new Float32Array(Math.ceil(samples / step));
    let max = 0;
    for (let i = 0; i < levels.length; i++) {
      const end = Math.min(samples, (i + 1) * step);
      let energy = 0;
      for (let j = i * step; j < end; j++) {
        const sample = view.getInt16(data.begin + j * 2, true) / 32768;
        energy += sample * sample;
      }
      levels[i] = Math.sqrt(energy / (end - i * step));
      max = Math.max(max, levels[i]);
    }
    return {levels, max, period: step / fmt.rate};
  }

  function lipFrame() {
    const clip = activePlayback, audio = clip?.audio;
    // The HTML media clock can continue while muted, seeking or buffering.
    // Animate only when this clip is actually eligible to produce audible sound.
    if (!audio || !clip.playing || audio.paused || audio.ended || audio.seeking ||
        audio.muted || audio.volume === 0 || audio.readyState < 2) {
      return {active: false, shape: null, level: 0};
    }
    const envelope = clip.envelope;
    if (!envelope) return {active: true, shape: null, level: 0};
    const rms = envelope.levels[Math.floor(audio.currentTime / envelope.period)] || 0;
    const silence = Math.max(.004, envelope.max * .05);
    const wide = Math.max(.012, envelope.max * .32);
    return {active: true, shape: rms < silence ? null : (rms >= wide ? 'talk2' : 'talk1'), level: rms};
  }

  class Player {
    constructor(onError) {
      this.onError = onError;
      this.settings = Object.create(null);
      for (const spec of profileControls)
        this.settings[spec.key] = loadNumber('mochi_voice_' + spec.key, spec.default, spec.min, spec.max);
      this.excitation = null;
      try {
        const stored = localStorage.getItem('mochi_voice_excitation');
        if (stored !== null) this.excitation = validateExcitation(JSON.parse(stored));
      } catch (_) { this.excitation = null; }
      this.engine = 'piper';
      try {
        const savedEngine = localStorage.getItem('mochi_voice_engine');
        if (['formant', 'openvoice', 'piper'].includes(savedEngine)) this.engine = savedEngine;
      } catch (_) {}
      this.clearRate = loadNumber('mochi_clear_voice_rate', clearIdentity.rate, .75, 1.3);
      this.neuralStrength = loadNumber('mochi_openvoice_strength', neuralDefaults.strength, 0, 1);
      this.neuralNoise = loadNumber('mochi_openvoice_noise', neuralDefaults.noise, 0, .5);
      this.controller = null;
      this.current = null;
      window.addEventListener('pagehide', () => this.stop());
    }
    stop() {
      if (this.controller) this.controller.abort();
      this.controller = null;
      // Aborting synchronously finishes the currently playing clip (if any).
      if (this.current) this.current.finish();
    }
    async speak(text,locale='en') {
      this.stop();
      if(!['en','it'].includes(locale)){this.onError('No supported local voice for this language.');return;}
      const controller = new AbortController();
      this.controller = controller;
      const {signal} = controller;
      // Snapshot owner settings at the start of a reply so every chunk uses
      // one consistent identity, even if a slider is moved mid-playback.
      const {pitch, rate: legacyRate, ...profile} = this.settings;
      const excitation = this.excitation ? this.excitation.slice() : null;
      if (signal.aborted) return;
      // Italian uses only the pinned Italian Piper voice, without changing
      // the owner's separately selected English engine or acoustic profile.
      const engine = locale==='it'?'piper':this.engine;
      const rate = engine === "piper" ? this.clearRate : legacyRate;
      const strength = this.neuralStrength, noise = this.neuralNoise;
      try {
        for (const part of chunks(text, engine === 'formant' ? 220 : 120)) {
          if (signal.aborted) break;
          const response = await fetch('/speak', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            cache: 'no-store', signal,
            body: JSON.stringify(engine === 'openvoice' ? {text: part, rate, engine, strength, noise} : engine === 'piper' ? (locale==='it'?{text:part,rate,engine,locale}:{text: part, rate, engine}) : {text: part, pitch, rate, profile, excitation, engine})
          });
          if (!response.ok) {
            let message = 'Local synthesis failed (' + response.status + ').';
            try { message = (await response.json()).error || message; } catch (_) {}
            throw new Error(message);
          }
          if ((response.headers.get('Content-Type') || '').split(';')[0] !== 'audio/wav')
            throw new Error('MOCHI did not return a WAV recording.');
          const blob = await response.blob();
          if (signal.aborted) break;
          await this.play(blob, signal);
        }
      } catch (error) {
        if (!signal.aborted) this.onError(error.message);
      } finally {
        if (this.controller === controller) this.controller = null;
      }
    }
    async play(blob, signal) {
      // Decode only the PCM envelope. If an unusual WAV cannot be read,
      // playback can still proceed but the avatar will remain closed.
      let envelope = null;
      try { envelope = waveEnvelope(await blob.arrayBuffer()); } catch (_) {}
      return new Promise((resolve, reject) => {
        if (signal.aborted) return resolve();
        const url = URL.createObjectURL(blob);
        const audio = document.createElement('audio');
        audio.hidden = true;
        audio.dataset.mochiSpeech = 'true';
        audio.src = url;
        document.body.appendChild(audio);
        let done = false;
        const finish = (error) => {
          if (done) return;
          done = true;
          audio.pause();
          audio.removeAttribute('src');
          audio.load();
          audio.remove();
          URL.revokeObjectURL(url);
          signal.removeEventListener('abort', cancelled);
          if (this.current && this.current.audio === audio) this.current = null;
          if (activePlayback?.audio === audio) activePlayback = null;
          if (error) reject(error); else resolve();
        };
        const cancelled = () => finish();
        this.current = {audio, finish};
        const clip = {audio, envelope, playing: false};
        activePlayback = clip;
        audio.addEventListener('playing', () => { clip.playing = true; });
        // "stalled" means the browser stopped receiving new data, not that
        // buffered audio stopped playing. Only actual playback interruption
        // events close the gate; the readyState check handles a dry buffer.
        for (const event of ['waiting', 'pause', 'seeking'])
          audio.addEventListener(event, () => { clip.playing = false; });
        audio.addEventListener('seeked', () => { clip.playing = !audio.paused && audio.readyState >= 2; });
        signal.addEventListener('abort', cancelled, {once: true});
        audio.addEventListener('ended', () => finish(), {once: true});
        audio.addEventListener('error', () => finish(new Error('The synthesized audio could not be played.')), {once: true});
        try {
          // Some media implementations reject synchronously instead of
          // returning a rejected promise. Both paths must release the clip.
          Promise.resolve(audio.play()).catch(error => finish(error));
        } catch (error) { finish(error); }
      });
    }
  }

  function controls(parent, player, allowed, {expanded=false,onStatus=()=>{}}={}) {
    // The classic fallback does not load the illustrated HUD preference.
    const hud=window.MochiHud||{text:(node,value)=>{node.textContent=value;},attr:(node,name,value)=>node.setAttribute(name,value)};
    const add = (label, fn) => {
      const button = document.createElement('button');
      button.type = 'button';
      hud.text(button,label);
      button.addEventListener('click', fn);
      parent.appendChild(button);
    };
    add('Voice preview', () => { if (allowed()) { if(window.MochiHud?.language==='it')player.speak('Ciao! Sono Mochi. Come stai oggi?','it');else player.speak(DEMO); } });
    add('Stop speaking', () => player.stop());
    const details = document.createElement('details');
    const summary = document.createElement('summary');
    hud.text(summary,'Voice settings');
    details.appendChild(summary);
    const panel = document.createElement('div');
    if(!expanded){panel.style.maxHeight = 'min(38vh, 300px)';panel.style.overflowY = 'auto';}
    const heading = document.createElement('div');
    heading.textContent = identityName + ' · voice identity';
    panel.appendChild(heading);
    const localeNote=document.createElement('p');
    hud.text(localeNote,'These controls configure the English voice. Italian uses the local Italian Piper voice when available. The preview above follows the interface language.');
    panel.appendChild(localeNote);
    const sourceLabel = document.createElement('div');
    sourceLabel.className = 'mochi-voice-source';
    const syncSource = () => {
      sourceLabel.textContent = player.engine === 'openvoice' ? 'Voice source: local OpenVoice V2 conversion' : player.engine === 'piper' ? 'Voice source: ' + clearIdentity.name + ' v' + clearIdentity.version + ' (local, no conversion)' : player.excitation ? 'Voice source: reference-derived pulse' : 'Voice source: original oscillator';
    };
    syncSource();
    panel.appendChild(sourceLabel);
    const storeExcitation = (pulse) => {
      player.excitation = pulse;
      try {
        if (pulse) localStorage.setItem('mochi_voice_excitation', JSON.stringify(pulse));
        else localStorage.removeItem('mochi_voice_excitation');
      } catch (_) {}
      syncSource();
    };
    const rows = [];
    let editVersion = 0;
    const engineLabel = document.createElement('label');
    engineLabel.style.display = 'block';
    hud.text(engineLabel,'Speech engine: ');
    const engineSelect = document.createElement('select');
    hud.attr(engineSelect,'aria-label','Speech engine');
    for (const [id, label] of [['piper', clearIdentity.name + ' (Piper, default)'], ['formant', 'Original synthesizer (offline alternate)'], ['openvoice', 'OpenVoice V2 (local conversion alternate)']]) {
      const choice = document.createElement('option');
      choice.value = id; hud.text(choice,label);
      engineSelect.appendChild(choice);
    }
    engineSelect.value = player.engine;
    engineLabel.appendChild(engineSelect);
    panel.appendChild(engineLabel);
    const engineStatus = document.createElement('div');
    engineStatus.className = 'mochi-voice-engine-status';
    engineStatus.setAttribute('role', 'status');
    panel.appendChild(engineStatus);
    let statusGeneration = 0;
    const refreshEngineStatus = async () => {
      const version = ++statusGeneration;
      if (player.engine === 'formant') {
        hud.text(engineStatus,'Original synthesizer: no setup required.');onStatus('amber','Built-in synthesizer selected · preview to check audio');
        return;
      }
      hud.text(engineStatus,'Checking local neural voice files…');onStatus('amber','Checking local speech files…');
      try {
        const response = await fetch('/voice/status', {cache: 'no-store'});
        const value = await response.json();
        if (!response.ok) throw new Error(value.error || 'Status unavailable');
        if (version !== statusGeneration || player.engine === 'formant') return;
        const installed=player.engine==='piper'?value.piper_ready===true:value.ready===true;
        onStatus(installed?'green':'red',installed?'Selected voice installed · preview to check audio':'Selected voice not installed');
        if(player.engine === 'piper')hud.text(engineStatus,value.piper_ready ? 'Piper is installed locally. No voice conversion.' : 'Piper is not set up. Close MOCHI and run MOCHI.bat --setup-speech once while online, or explicitly choose the original synthesizer.');
        else engineStatus.textContent=value.message + (value.ready ? ' Lower conversion noise or reference strength if vocals sound rough.' : '');
      } catch (_) {
        if (version === statusGeneration){hud.text(engineStatus,'Could not check the local speech installation.');onStatus('red','Voice installation status unavailable');}
      }
    };
    const setEngine = (engine) => {
      if (!['formant','openvoice','piper'].includes(engine)) return;
      editVersion++;
      player.stop();
      player.engine = engine;
      engineSelect.value = engine;
      try { localStorage.setItem('mochi_voice_engine', engine); } catch (_) {}
      for (const sync of rows) sync();
      syncSource();
      refreshEngineStatus();
    };
    engineSelect.addEventListener('change', () => setEngine(engineSelect.value));
    refreshEngineStatus();
    const vowelPreview = document.createElement('button');
    vowelPreview.type = 'button';
    hud.text(vowelPreview,'Vowel practice preview');
    vowelPreview.addEventListener('click', () => {
      if (allowed()) player.speak(clearIdentity.preview);
    });
    panel.appendChild(vowelPreview);
    const contextualPreview = document.createElement('button');
    contextualPreview.type = 'button';
    hud.text(contextualPreview,'Vowels in sentences');
    contextualPreview.addEventListener('click', () => {
      if (allowed()) player.speak(clearIdentity.practice);
    });
    panel.appendChild(contextualPreview);
    const restoreClear = document.createElement('button');
    restoreClear.type = 'button';
    hud.text(restoreClear,'Restore approved clear voice');
    restoreClear.addEventListener('click', () => {
      player.clearRate = clearIdentity.rate;
      try { localStorage.removeItem('mochi_clear_voice_rate'); } catch (_) {}
      setEngine('piper');
    });
    panel.appendChild(restoreClear);
    const neuralRange = (label, property, key, max, step) => {
      const wrapper = document.createElement('label');
      wrapper.style.display = 'block';
      const title = document.createElement('span');
      const input = document.createElement('input');
      input.type = 'range'; input.min = 0; input.max = max; input.step = step;
      hud.attr(input,'aria-label',label);
      const sync = () => {
        input.value = player[property];
        input.disabled = player.engine !== 'openvoice';
        hud.text(title,label + ': ' + player[property] + ' ');
      };
      sync();
      input.addEventListener('input', () => {
        player[property] = Number(input.value);
        try { localStorage.setItem(key, String(player[property])); } catch (_) {}
        sync();
      });
      wrapper.append(title, input);
      panel.appendChild(wrapper);
      rows.push(sync);
    };
    neuralRange('Reference strength', 'neuralStrength', 'mochi_openvoice_strength', 1, .05);
    neuralRange('Conversion noise', 'neuralNoise', 'mochi_openvoice_noise', .5, .05);
    const range = (spec) => {
      const {label, key, min, max, step, suffix} = spec;
      const wrapper = document.createElement('label');
      wrapper.style.display = 'block';
      const value = document.createElement('span');
      const input = document.createElement('input');
      input.type = 'range';
      input.min = min; input.max = max; input.step = step;
      hud.attr(input,'aria-label',label);
      const sync = () => {
        const selectedValue = key === 'rate' && player.engine === 'piper' ? player.clearRate : player.settings[key];
        input.value = selectedValue;
        input.disabled = player.engine !== 'formant' && key !== 'rate';
        hud.text(value,label + ': ' + selectedValue + suffix + ' ');
      };
      sync();
      input.addEventListener('input', () => {
        editVersion++;
        if (key === 'rate' && player.engine === 'piper') {
          player.clearRate = Number(input.value);
          try { localStorage.setItem('mochi_clear_voice_rate', String(player.clearRate)); } catch (_) {}
        } else {
          player.settings[key] = Number(input.value);
          try { localStorage.setItem('mochi_voice_' + key, String(player.settings[key])); } catch (_) {}
        }
        sync();
      });
      wrapper.append(value, input);
      panel.appendChild(wrapper);
      rows.push(sync);
    };
    for (const spec of profileControls) range(spec);
    const reset = document.createElement('button');
    reset.type = 'button';
    hud.text(reset,'Reset voice identity');
    reset.addEventListener('click', () => {
      editVersion++;
      setEngine('formant');
      for (const spec of profileControls) {
        player.settings[spec.key] = spec.default;
        try { localStorage.removeItem('mochi_voice_' + spec.key); } catch (_) {}
      }
      storeExcitation(null);
      for (const sync of rows) sync();
    });
    panel.appendChild(reset);
    const oscillator = document.createElement('button');
    oscillator.type = 'button';
    hud.text(oscillator,'Use original oscillator');
    oscillator.addEventListener('click', () => {
      editVersion++;
      setEngine('formant');
      storeExcitation(null);
    });
    panel.appendChild(oscillator);

    // Portable settings and ONE normalized 128-point oscillator pulse only.
    // The selected file is read locally; no audio, words, original pitch track,
    // code or model checkpoint is accepted or placed into chat memory.
    const status = document.createElement('div');
    status.setAttribute('role', 'status');
    status.className = 'mochi-voice-profile-status';
    const file = document.createElement('input');
    file.type = 'file';
    file.accept = '.json,application/json';
    file.hidden = true;
    hud.attr(file,'aria-label','Voice profile file');
    panel.appendChild(file);
    const load = document.createElement('button');
    load.type = 'button';
    hud.text(load,'Load voice profile');
    load.addEventListener('click', () => { if (allowed()) file.click(); });
    file.addEventListener('change', async () => {
      const selected = file.files[0];
      file.value = '';
      if (!selected) return;
      const version = ++editVersion;
      try {
        if (selected.size > profileLimit) throw new Error('Profile file is too large.');
        const document = JSON.parse((await selected.text()).replace(/^\uFEFF/, ''));
        const checked = validateDocument(document);
        if (version !== editVersion || !allowed()) {
          hud.text(status,'Voice profile was not loaded because the voice controls changed.');
          return;
        }
        // Validate the entire document before mutating any setting.
        // Portable acoustic presets apply to the original oscillator only.
        setEngine('formant');
        for (const spec of profileControls) {
          player.settings[spec.key] = checked.settings[spec.key];
          try { localStorage.setItem('mochi_voice_' + spec.key, String(checked.settings[spec.key])); } catch (_) {}
        }
        storeExcitation(checked.excitation);
        for (const sync of rows) sync();
        hud.text(status,'Voice profile loaded. Press Voice preview to audition it.');
      } catch (error) {
        status.textContent = 'Voice profile not loaded: ' + error.message;
      }
    });
    panel.appendChild(load);
    const save = document.createElement('button');
    save.type = 'button';
    hud.text(save,'Save voice profile');
    save.addEventListener('click', () => {
      const document = {format: profileFormat, settings: {...player.settings}, excitation: player.excitation ? player.excitation.slice() : null};
      try { validateDocument(document); }
      catch (error) { status.textContent = 'Voice profile not saved: ' + error.message; return; }
      const url = URL.createObjectURL(new Blob([JSON.stringify(document, null, 2) + '\n'], {type: 'application/json'}));
      const anchor = window.document.createElement('a');
      anchor.href = url; anchor.download = 'mochi-voice-profile.json';
      window.document.body.appendChild(anchor);
      anchor.click(); anchor.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      hud.text(status,'Voice profile exported as a local JSON file.');
    });
    panel.append(save, status);
    if(expanded)parent.appendChild(panel);else{details.appendChild(panel);parent.appendChild(details);}
  }
  window.MochiSpeech = {Player, controls, lipFrame};
})();
