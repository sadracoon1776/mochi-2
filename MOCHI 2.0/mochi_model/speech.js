// Offline playback of MOCHI's original formant voice. No browser speech service.
(function () {
  'use strict';
  const {name: identityName, controls: profileControls} = window.MochiVoiceProfile;
  const DEMO = "Hello! I'm Mochi. This is my own voice. What shall we learn today?";
  const loadNumber = (key, fallback, min, max) => {
    try {
      const stored = localStorage.getItem(key);
      const value = stored === null ? fallback : Number(stored);
      return Number.isFinite(value) && value >= min && value <= max ? value : fallback;
    } catch (_) { return fallback; }
  };

  // Keep requests short enough to render promptly even on small CPUs. Preserve
  // punctuation and word boundaries (very long unbroken runs are split).
  function chunks(text) {
    const result = [];
    let rest = String(text).replace(/https?:\/\/\S+/gi, ' link ').trim();
    while (rest) {
      if (rest.length <= 220) { result.push(rest); break; }
      const window = rest.slice(0, 220);
      const sentence = Math.max(window.lastIndexOf('. '), window.lastIndexOf('? '),
        window.lastIndexOf('! '), window.lastIndexOf('\n'));
      const boundary = sentence >= 40 ? sentence + 1 : Math.max(window.lastIndexOf(' '), window.lastIndexOf('\n'));
      const cut = boundary > 0 ? boundary : 220;
      result.push(rest.slice(0, cut).trim());
      rest = rest.slice(cut).trim();
    }
    return result.filter(part => /[A-Za-z0-9]/.test(part));
  }

  class Player {
    constructor(onError) {
      this.onError = onError;
      this.settings = Object.create(null);
      for (const spec of profileControls)
        this.settings[spec.key] = loadNumber('mochi_voice_' + spec.key, spec.default, spec.min, spec.max);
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
    async speak(text) {
      this.stop();
      const controller = new AbortController();
      this.controller = controller;
      const {signal} = controller;
      // Snapshot owner settings at the start of a reply so every chunk uses
      // one consistent identity, even if a slider is moved mid-playback.
      const {pitch, rate, ...profile} = this.settings;
      try {
        for (const part of chunks(text)) {
          if (signal.aborted) break;
          const response = await fetch('/speak', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            cache: 'no-store', signal,
            body: JSON.stringify({text: part, pitch, rate, profile})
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
    play(blob, signal) {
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
          if (error) reject(error); else resolve();
        };
        const cancelled = () => finish();
        this.current = {audio, finish};
        signal.addEventListener('abort', cancelled, {once: true});
        audio.addEventListener('ended', () => finish(), {once: true});
        audio.addEventListener('error', () => finish(new Error('The synthesized audio could not be played.')), {once: true});
        audio.play().catch(error => finish(error));
      });
    }
  }

  function controls(parent, player, allowed) {
    const add = (label, fn) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = label;
      button.addEventListener('click', fn);
      parent.appendChild(button);
    };
    add('Voice preview', () => { if (allowed()) player.speak(DEMO); });
    add('Stop speaking', () => player.stop());
    const details = document.createElement('details');
    const summary = document.createElement('summary');
    summary.textContent = 'Voice settings';
    details.appendChild(summary);
    const panel = document.createElement('div');
    panel.style.maxHeight = 'min(38vh, 300px)';
    panel.style.overflowY = 'auto';
    const heading = document.createElement('div');
    heading.textContent = identityName + ' · experimental warm alto';
    panel.appendChild(heading);
    const rows = [];
    const range = (spec) => {
      const {label, key, min, max, step, suffix} = spec;
      const wrapper = document.createElement('label');
      wrapper.style.display = 'block';
      const value = document.createElement('span');
      const input = document.createElement('input');
      input.type = 'range';
      input.min = min; input.max = max; input.step = step;
      input.setAttribute('aria-label', label);
      const sync = () => {
        input.value = player.settings[key];
        value.textContent = label + ': ' + player.settings[key] + suffix + ' ';
      };
      sync();
      input.addEventListener('input', () => {
        player.settings[key] = Number(input.value);
        try { localStorage.setItem('mochi_voice_' + key, String(player.settings[key])); } catch (_) {}
        sync();
      });
      wrapper.append(value, input);
      panel.appendChild(wrapper);
      rows.push(sync);
    };
    for (const spec of profileControls) range(spec);
    const reset = document.createElement('button');
    reset.type = 'button';
    reset.textContent = 'Reset voice identity';
    reset.addEventListener('click', () => {
      player.stop();
      for (const spec of profileControls) {
        player.settings[spec.key] = spec.default;
        try { localStorage.removeItem('mochi_voice_' + spec.key); } catch (_) {}
      }
      for (const sync of rows) sync();
    });
    panel.appendChild(reset);
    details.appendChild(panel);
    parent.appendChild(details);
  }
  window.MochiSpeech = {Player, controls};
})();
