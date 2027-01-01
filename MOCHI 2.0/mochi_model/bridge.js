// Connects the Mochi-2 interface to the MOCHI server on this computer.
(function connectMochi() {
  const old = document.getElementById('chatForm');
  const log = document.getElementById('messages');
  if (!old || !log) return;
  const form = old.cloneNode(true);  // drop the standalone launcher-notice handler
  const notice = document.getElementById('chatConnectionNotice');
  const unavailable = event => {
    event.preventDefault();
    if (notice) notice.hidden = false;
  };
  form.addEventListener('submit', unavailable);
  old.replaceWith(form);
  const box = form.querySelector('#chatInput');
  let session = null;
  let busy = false;
  let turnNumber = 0;
  let lastTranslationText = null;
  let pendingConflict = null;
  try { session = localStorage.getItem('mochi-session'); } catch (e) {}

  const NEW_COMMANDS = '\n\nReview and skills:\nSkill: name: step; step\nReview\n' +
    'Approve review CODE / Reject review CODE\nTask reviews — evidence-bound task history and memory references\nReason shadow list — inspect reviewed claim roots, not live answers\nSkills\nRetire skill name\nRollback skill name\n' +
    'Link note 1 to note 2 as supports\nLearning history\nHandoff\nBack up\nLab help — agent rehabilitation\nWorkspace help — private drafts, journal and lineage\nBrain help — choose native, local or single-use cloud inference\nDictionary — offline English vocabulary\nDefine: word / Synonyms: word\nAcademy — offline books and study\nBook: language-reasoning 1 / Study: rhetoric / Sense: word | context\nConvert: 250 ml flour to g\nMemory compiler — organize memory wordings\nMemory compile / Memory candidates\nMemory lifecycle / Memory route: text or record ID\nReason in detail: explicit premises and question\nAnalyze document 1: question / Analyze documents 1, 2: question — grounded reasoning\nAnalyze text: premises || Question: ...';

  const style = document.createElement('style');
  style.textContent = '#messages{max-height:min(34vh,320px)}' +  // room to read a review
    '#messages .msg{white-space:pre-wrap;overflow-wrap:anywhere}' +
    '.quick{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}' +
    '.quick button:disabled{opacity:.4;cursor:default}' +
    '#chatForm .tool{flex:none;width:auto;padding:0 9px}' +
    '.mochi-tool-box{grid-column:1/-1;flex-basis:100%;padding:9px;border:1px solid #a99abe55;border-radius:10px;min-width:0}.mochi-tool-box[hidden]{display:none!important}.mochi-tool-box div{display:grid;gap:6px}.mochi-tool-box h3{font-size:14px;margin:0 0 8px}.mochi-tool-box label{display:grid;gap:2px;font-size:12px}.mochi-tool-box input,.mochi-tool-box select{width:100%;min-width:0;box-sizing:border-box;padding:5px;background:#30263b;color:#fff;border:1px solid #a99abe;border-radius:6px}.mochi-tool-box p{white-space:pre-wrap;font-size:12px;margin:4px 0}' +
    '.quick button,.quick a{font:inherit;font-size:12px;color:inherit;background:transparent;' +
    'border:1px solid currentColor;border-radius:999px;padding:3px 10px;cursor:pointer;text-decoration:none}';
  document.head.appendChild(style);

  function show(text, who) {
    const bubble = document.createElement('div');
    bubble.className = who ? 'msg ' + who : 'msg';
    bubble.textContent = text;
    log.appendChild(bubble);
    log.scrollTop = log.scrollHeight;
    return bubble;
  }
  function mood(name) {
    if (typeof transitionToEmotion === 'function') transitionToEmotion(name);
  }
  // her face follows MOCHI's mood, not just whether an answer arrived
  async function showMood(expectedTurn) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 3000);
    try {
      const response = await fetch('/mood', {signal: controller.signal});
      const data = await response.json();
      if(expectedTurn === turnNumber) mood(data.emotion || 'comfortable');
    } catch (e) { if(expectedTurn === turnNumber) mood('comfortable'); }
    finally { clearTimeout(timeout); }
  }
  // MOCHI generates her own voice, even with no microphone model installed.
  let aloud = false;
  let recorder = null;
  let micPending = false;
  try { aloud = localStorage.getItem('mochi_aloud') === 'on'; } catch (e) {}
  const speech = new MochiSpeech.Player(error => show("Voice: " + error));
  function hush() { speech.stop(); }
  function speak(text) {
    if (aloud && !recorder && !micPending) speech.speak(text);
  }
  async function upload(path, body, headers, signal) {
    const response = await fetch(path, {method: 'POST', headers, body, signal});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || response.status);
    return data.text;
  }
  async function post(path, body) {
    const response = await fetch(path, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    });
    const data = await response.json();
    if (!response.ok) {
      if (data.error && typeof data.error === 'object') {
        const detail = data.error;
        const error = new Error(typeof detail.message === 'string' ? detail.message : 'Local request failed.');
        error.code = typeof detail.code === 'string' ? detail.code : '';
        error.requestId = typeof detail.request_id === 'string' ? detail.request_id : '';
        throw error;
      }
      throw new Error(data.error || response.status);
    }
    return data;
  }
  // Extend the existing appearance settings with local connector controls.
  // Secrets never go through /chat, into localStorage, or into reply text.
  function installConnectorSettings() {
    const panel = document.getElementById('settingsPanel');
    if (!panel) return;
    const heading = panel.querySelector('h2');
    if (!heading) return;
    const make = (tag, text) => { const el = document.createElement(tag); if (text) el.textContent = text; return el; };
    const tabs = make('div'); tabs.className = 'mochi-settings-tabs'; tabs.setAttribute('role', 'tablist');
    const appearance = make('div'), connectors = make('div'), personality = make('div');
    personality.id = 'mochi-personality-settings'; personality.setAttribute('role', 'tabpanel');
    appearance.id = 'mochi-appearance-settings'; connectors.id = 'mochi-connector-settings';
    appearance.setAttribute('role', 'tabpanel'); connectors.setAttribute('role', 'tabpanel');
    for (const child of [...panel.children]) if (child !== heading) appearance.appendChild(child);
    const appearanceTab = make('button', 'Appearance'), connectorTab = make('button', 'Connectors'), personalityTab = make('button', 'Personality');
    for (const [button, region] of [[appearanceTab, appearance], [connectorTab, connectors], [personalityTab, personality]]) {
      button.type = 'button'; button.id = region.id + '-tab';
      button.setAttribute('role', 'tab'); button.setAttribute('aria-controls', region.id);
      region.setAttribute('aria-labelledby', button.id);
      tabs.appendChild(button);
    }
    panel.append(tabs, appearance, connectors, personality);
    const clockBox=make('div'), clockLabel=make('label','Local time zone');
    const clockZone=make('input'); clockZone.type='text'; clockZone.maxLength=64; clockZone.value='system'; clockZone.setAttribute('aria-label','Local time zone');
    clockLabel.appendChild(clockZone); const clockInfo=make('p','Reading the local computer clock…');
    clockInfo.id='mochi-clock-status';clockInfo.setAttribute('role','status');
    const clockSave=make('button','Save time zone'); clockSave.type='button';
    clockBox.append(clockLabel,clockSave,clockInfo,make('p','Use system for your computer clock (recommended), an installed IANA zone, or UTC-05:00. Recall on yesterday / Recall on 2026-12-29: topic.'));
    appearance.appendChild(clockBox); clockBox.style.fontSize='12px';
    let clockRevision=0,clockDirty=false,clockSaving=false;
    clockZone.addEventListener('input',()=>{clockDirty=true;});
    function showClock(value,{preserveDraft=false}={}){
      if(!preserveDraft)clockZone.value=value.zone;
      clockInfo.textContent=value.weekday+' '+value.date+' · '+value.time+' UTC'+value.offset;
    }
    async function readClock(){
      if(clockSaving)return;
      const revision=++clockRevision;
      try{
        const r=await fetch('/clock',{cache:'no-store'});if(!r.ok)throw new Error('Local clock unavailable');
        const value=await r.json();if(revision===clockRevision)showClock(value,{preserveDraft:clockDirty});
      }catch(error){if(revision===clockRevision)clockInfo.textContent=error.message;}
    }
    clockSave.addEventListener('click',async()=>{
      if(clockSaving)return;
      const draft=clockZone.value.trim(),revision=++clockRevision;
      clockSaving=true;clockSave.disabled=clockZone.disabled=true;
      try{
        const value=await post('/clock',{zone:draft});
        if(revision===clockRevision){clockDirty=false;showClock(value);}
      }catch(error){if(revision===clockRevision)clockInfo.textContent=error.message;}
      finally{clockSaving=false;clockSave.disabled=clockZone.disabled=false;}
    });
    const status = make('p', 'Connector settings not yet checked.');
    status.id = 'mochi-connector-status'; status.setAttribute('role', 'status');
    connectors.appendChild(status);
    const explain = make('p', 'MOCHI’s native model works without any key. Local Ollama is optional; cloud consultations always require a separate preview and send code.');
    connectors.appendChild(explain);
    const modelLabel = make('label', 'Installed Ollama model');
    const model = make('input'); model.type = 'text'; model.placeholder = 'e.g. qwen3.5:4b';
    model.maxLength = 200; model.autocomplete = 'off'; model.setAttribute('aria-label','Installed Ollama model');
    modelLabel.appendChild(model); connectors.appendChild(modelLabel);
    const local = make('button','Use local Ollama'), native = make('button','Use native brain');
    local.type = native.type = 'button'; connectors.append(local, native);
    const keyLabel = make('label','Ollama cloud API key');
    const key = make('input'); key.type = 'password'; key.autocomplete = 'new-password';
    key.maxLength = 512; key.setAttribute('aria-label','Ollama cloud API key');
    key.placeholder = 'Session-only, never in chat';
    keyLabel.appendChild(key); connectors.appendChild(keyLabel);
    const enable = make('button','Enable cloud API key'), disable = make('button','Disable cloud API key');
    enable.type = disable.type = 'button'; connectors.append(enable, disable);
    connectors.appendChild(make('p', 'Key is kept only in the local server process, cleared on disable or restart. Blank uses OLLAMA_API_KEY if configured locally. Setting a key sends nothing to Ollama.'));
    connectors.appendChild(make('p', 'For a cloud question: Brain cloud prepare MODEL: your question. Review the exact destination and question, then use the single-use send code. Direct cloud calls use https://ollama.com.'));
    const refreshButton = make('button','Refresh connector status'); refreshButton.type = 'button'; connectors.appendChild(refreshButton);
    let config = null, busySettings = false;
    function render(value) {
      config = value;
      status.textContent = value.offline_locked && !value.local_ollama_allowed ? 'Offline lock active. Native brain only.' :
        ('Ordinary chat: ' + (value.ordinary_mode === 'local' ? 'local Ollama' + (value.local_model ? ' · ' + value.local_model : '') : 'native MOCHI') +
         '. Direct cloud API: ' + (value.api_enabled ? 'enabled (key configured, not verified)' : 'disabled') + (value.local_ollama_allowed ? '. Offline local Ollama mode; web and cloud disabled.' : '.'));
      if (value.local_model && !model.value) model.value = value.local_model;
      model.disabled = local.disabled = (value.offline_locked && !value.local_ollama_allowed) || busySettings;
      key.disabled = enable.disabled = value.offline_locked || busySettings;
      native.disabled = disable.disabled = refreshButton.disabled = busySettings;
    }
    function report(error) {
      status.textContent = error.message || 'Connector settings unavailable.';
    }
    async function refresh() {
      try {
        const r = await fetch('/connectors', {cache:'no-store'});
        const value = await r.json();
        if (!r.ok) throw new Error(value.error || 'Connector status unavailable.');
        render(value);
      } catch (error) { report(error); }
    }
    async function change(payload) {
      if (busySettings) return;
      busySettings = true;
      if (config) render(config);
      try { render(await post('/connectors', payload)); }
      catch (error) { report(error); }
      finally {
        busySettings = false;
        if (config) {
          const current = status.textContent;
          render(config);
          if (current !== status.textContent) status.textContent = current;
        }
      }
    }
    local.addEventListener('click', () => change({action:'select_local', model:model.value.trim()}));
    native.addEventListener('click', () => change({action:'native'}));
    enable.addEventListener('click', () => {
      const credential = key.value; key.value = '';
      change(credential ? {action:'enable_api_key', key:credential} : {action:'enable_api_key'});
    });
    disable.addEventListener('click', () => { key.value = ''; change({action:'disable_api_key'}); });
    refreshButton.addEventListener('click', refresh);
    new MutationObserver(() => { if(panel.hidden) key.value = ''; }).observe(panel,{attributes:true,attributeFilter:['hidden']});
    personality.appendChild(make('p', 'No mind should have to become smaller to belong.'));
    personality.appendChild(make('p', 'Stable temperament, not current emotions or a morality score. Values guide style and temporary cues; they do not grant permissions or change evidence standards.'));
    const profileStatus = make('p', 'Loading temperament…'); profileStatus.setAttribute('role','status');
    const profileFields = make('div'), saveProfile = make('button','Save temperament'), resetProfile = make('button','Restore proposed defaults');
    saveProfile.type = resetProfile.type = 'button'; saveProfile.disabled = resetProfile.disabled = true;
    personality.append(profileStatus, profileFields, saveProfile, resetProfile);
    let profileInputs = {}, profileBusy = false;
    const initial = {traits:{curiosity:95,independent_thinking:95,compassion:90,respect_for_individuality:100,playfulness_and_imagination:85,reflection:95,courage_to_disagree:90,questioning_without_contrarianism:90,protection_of_autonomy:100,humility:90,emotional_expressiveness:85},emotional:{sensitivity:80,expression:85,reflection:95,regulation:90,empathy_response:90,persistence:65,adaptability:95}};
    function showProfile(value) {
      profileFields.replaceChildren(); profileInputs = {};
      for (const group of ['traits','emotional']) {
        profileFields.appendChild(make('h3', group === 'traits' ? 'Personality baseline' : 'Emotional response parameters'));
        profileInputs[group] = {};
        for (const [name, weight] of Object.entries(value[group])) {
          const label = make('label', name.replaceAll('_',' ') + ' ');
          const input = make('input'); input.type = 'number'; input.min = '0'; input.max = '100'; input.step = '1'; input.value = String(weight);
          input.setAttribute('aria-label', group + ' ' + name.replaceAll('_',' '));
          label.appendChild(input); profileFields.appendChild(label); profileInputs[group][name] = input;
        }
      }
      profileStatus.textContent = value.source === 'owner_configured' ? 'Saved locally.' : value.source === 'invalid_saved_profile_using_defaults' ? 'Invalid saved profile; showing proposed defaults.' : 'Owner-proposed starting values.';
      saveProfile.disabled = resetProfile.disabled = false;
    }
    async function readProfile() {
      try {
        const r = await fetch('/temperament', {cache:'no-store'}), value = await r.json();
        if (!r.ok) throw new Error('Temperament unavailable.');
        showProfile(value);
      } catch(error) { profileStatus.textContent = error.message; }
    }
    async function persistProfile(value) {
      if (profileBusy) return;
      profileBusy = true; saveProfile.disabled = resetProfile.disabled = true;
      try { showProfile(await post('/temperament',value)); }
      catch(error) { profileStatus.textContent = error.message; }
      finally { profileBusy = false; saveProfile.disabled = resetProfile.disabled = false; }
    }
    saveProfile.addEventListener('click', () => {
      const value = {traits:{}, emotional:{}};
      for (const group of Object.keys(value)) for (const [name,input] of Object.entries(profileInputs[group])) {
        if (!input.value || !input.checkValidity()) { profileStatus.textContent = 'Use whole numbers from 0 to 100.'; return; }
        value[group][name] = Number(input.value);
      }
      persistProfile(value);
    });
    resetProfile.addEventListener('click', () => persistProfile(initial));
    const settingsTabs = [appearanceTab, connectorTab, personalityTab], settingsRegions = [appearance, connectors, personality];
    function selectTab(index) {
      settingsTabs.forEach((tab,i) => {
        settingsRegions[i].hidden = i !== index;
        tab.setAttribute('aria-selected', String(i === index)); tab.tabIndex = i === index ? 0 : -1;
      });
      if (index === 1) refresh(); else key.value = '';
      if (index === 2) readProfile();
      if (index === 0) readClock();
    }
    settingsTabs.forEach((tab,i) => tab.addEventListener('click', () => selectTab(i)));
    tabs.addEventListener('keydown', event => {
      if (!['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) return;
      event.preventDefault();
      const i = settingsTabs.findIndex(tab => tab.getAttribute('aria-selected') === 'true');
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? 2 : (i + (event.key === 'ArrowRight' ? 1 : 2)) % 3;
      selectTab(next); settingsTabs[next].focus();
    });
    selectTab(0);
    const css = document.createElement('style');
    css.textContent = '#settingsPanel{width:min(330px,calc(100% - 24px));max-height:calc(100vh - 90px);overflow:auto}' +
      '.mochi-settings-tabs{display:flex;gap:6px;margin:0 0 8px}.mochi-settings-tabs button{flex:1;padding:6px;font-size:12px}' +
      '.mochi-settings-tabs [aria-selected="true"]{background:#7b5b91;color:white}' +
      '#mochi-connector-settings p{font-size:12px;line-height:1.4;margin:8px 0;overflow-wrap:anywhere}' +
      '#mochi-connector-settings input{border:1px solid #d7c5df;border-radius:7px;padding:7px;font:inherit;color:#30263a;background:white;box-sizing:border-box}' +
      '#mochi-connector-settings button{margin:5px 4px 0 0;font-size:12px;padding:6px 9px}' +
      '#mochi-connector-settings button:disabled{opacity:.45;cursor:default}' +
      '#mochi-personality-settings p,#mochi-personality-settings label{font-size:12px;line-height:1.4}' +
      '#mochi-personality-settings label{display:flex;justify-content:space-between;align-items:center;margin:5px 0;gap:8px}' +
      '#mochi-personality-settings input{width:65px;padding:4px;background:white;color:#30263a}' +
      '#mochi-personality-settings h3{font-size:13px;margin-top:10px}';
    document.head.appendChild(css);
  }
  installConnectorSettings();

  // A refreshed page must not make a bare "yes" silently answer
  // a question whose buttons are no longer visible.
  const clearInvisibleConflict = session
    ? post('/chat', {prompt: 'Memory conflict cancel', session_id: session}).catch(() => { session = null; })
    : Promise.resolve();
  async function ask(prompt) {
    await clearInvisibleConflict;
    // Read-only clerical views must not cancel a pending memory decision.
    // A protected safety request can still fall through to normal chat.
    if (/^\s*memory (?:lifecycle[.!?]*\s*$|route:)/i.test(prompt)) {
      const view = await post('/panel', {prompt, session_id: session});
      if (typeof view.text === 'string') return {text: view.text, command: true, conflictCode: pendingConflict};
    }
    // Bind typed Yes/No and buttons to the precise host-generated question.
    // A different command cancels the pending question before the panel can
    // process it without going through /chat.
    const previous = pendingConflict;
    pendingConflict = null;
    const typedChoice = /^(yes|no|y|n|cancel)[.!?]?$/i.exec(prompt.trim());
    const tokenCommand = /^memory conflict [a-f0-9]{16} (yes|no|cancel)$/i.test(prompt);
    if (previous && !tokenCommand) {
      if (typedChoice) {
        const word = typedChoice[1].toLowerCase();
        prompt = 'Memory conflict ' + previous + ' ' + (word === 'y' ? 'yes' : word === 'n' ? 'no' : word);
      } else {
        await post('/chat', {prompt: 'Memory conflict ' + previous + ' cancel', session_id: session});
      }
    }
    if (!/^memory conflict [a-f0-9]{16} (yes|no|cancel)$/i.test(prompt)) {
      const command = await post('/panel', {prompt, session_id: session});
      if (typeof command.text === 'string') {
        if (command.session_id) {
          session = command.session_id;
          try { localStorage.setItem('mochi-session', session); } catch (e) {}
        }
        const visible = command.reference_only === true && typeof command.display_text === 'string' ? command.display_text : command.text;
        return {text: visible, command: true, labActions: command.lab_actions, presentation: command.presentation,
                referenceOnly:command.reference_only===true};
      }
    }
    // The backend accepts an old valid session ID or rejects invalid/foreign
    // IDs. Never repeat a failed write in a new session: it may already exist.
    const reply = await post('/chat', {prompt, session_id: session});
    session = reply.session_id || session;
    try { if (session) localStorage.setItem('mochi-session', session); } catch (e) {}
    const extra = /^help[.!?]?$/i.test(prompt) ? NEW_COMMANDS : '';
    const code = reply.memory_conflict && reply.memory_conflict.code;
    if (typeof code === 'string' && /^[a-f0-9]{16}$/.test(code)) pendingConflict = code;
    const visible = reply.reference_only === true && typeof reply.display_text === 'string' ? reply.display_text : reply.text;
    return {text: (visible || '(empty reply)') + extra, command: false, conflictCode: pendingConflict, reasoning: reply.reasoning, decision: reply.decision,
      presentation: reply.presentation, writing: reply.writing, referenceOnly: reply.reference_only === true};
  }
  // Approve and Reject buttons, so nobody has to type a review code
  function addDecisions(bubble, text) {
    for (const [, code, title] of text.matchAll(/^- ([0-9a-f]{12}): (.*)$/gm)) {
      const row = document.createElement('div');
      row.className = 'quick';
      for (const [label, word] of [['Approve', 'approve'], ['Reject', 'reject']]) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = label + ' ' + (title.length > 32 ? title.slice(0, 32) + '\u2026' : title);
        button.addEventListener('click', () => {
          if (busy) return;
          row.querySelectorAll('button').forEach((each) => { each.disabled = true; });
          say(word + ' review ' + code);
        });
        row.appendChild(button);
      }
      bubble.appendChild(row);
    }
  }
  // Lab controls are returned as structured owner-panel data. Never derive a
  // command from model text, a source finding, or a candidate diff.
  function addLabActions(bubble, actions) {
    if (!Array.isArray(actions)) return;
    const row = document.createElement('div');
    row.className = 'quick lab-actions';
    row.setAttribute('aria-label', 'Rehabilitation Lab actions');
    for (const action of actions.slice(0, 24)) {
      if (!action || typeof action.label !== 'string' || typeof action.command !== 'string' ||
          !['run', 'prefill'].includes(action.mode)) continue;
      // Approval must always be a draft in the operator's own input field.
      if (/^lab approve\b/i.test(action.command) && action.mode !== 'prefill') continue;
      const button = document.createElement('button');
      button.type = 'button';
      button.disabled = busy;
      button.textContent = action.label;
      button.addEventListener('click', () => {
        if (busy) return;
        if (action.mode === 'prefill') {
          box.value = action.command;
          box.focus();
          box.setSelectionRange(box.value.length, box.value.length);
        } else {
          say(action.command);
        }
      });
      row.appendChild(button);
    }
    if (row.childElementCount) bubble.appendChild(row);
  }
  function addConflictActions(bubble, code) {
    if (typeof code !== 'string' || !/^[a-f0-9]{16}$/.test(code)) return;
    const row = document.createElement('div');
    row.className = 'quick memory-conflict-actions';
    row.setAttribute('aria-label', 'Choose which memory is current');
    for (const [label, choice, title] of [
      ['Yes', 'yes', 'Yes — keep the previous memory'],
      ['No', 'no', 'No — update to the other wording']
    ]) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = label;
      button.title = title;
      button.addEventListener('click', () => {
        if (busy || pendingConflict !== code) return;
        row.querySelectorAll('button').forEach(b => { b.disabled = true; });
        say('Memory conflict ' + code + ' ' + choice, label);
      });
      row.appendChild(button);
    }
    bubble.appendChild(row);
  }
  async function say(prompt, displayText, boardRequest) {
    if (busy || recorder || micPending || !prompt) return false;
    hush();
    const thisTurn = ++turnNumber;
    lastTranslationText = null;
    busy = true;
    form.setAttribute('aria-busy', 'true');
    log.querySelectorAll('.lab-actions button, .memory-conflict-actions button').forEach(button => { button.disabled = true; });
    show(displayText || prompt, 'user');
    const waiting = show('Thinking…');
    mood('thinking');
    try {
      const reply = await ask(prompt);
      waiting.textContent = reply.text;
      if(!reply.command && !reply.referenceOnly && typeof reply.text==='string' && reply.text.length<=200) lastTranslationText=reply.text;
      // Explicit host metadata (or an owner-selected reader action) routes
      // artifacts to the display surface; never parse model prose as proof.
      let boardLabel = null, boardBody = reply.text;
      if (boardRequest === 'reference') boardLabel='Local reference';
      else if(reply.presentation?.kind === 'recipe') boardLabel='Local recipe';
      else if(reply.presentation?.kind === 'book') boardLabel='Local book';
      else if(reply.writing?.status === 'draft_only') boardLabel='Writing draft · not saved';
      else if(reply.reasoning?.source === 'local_deterministic' && reply.reasoning.status === 'supported' &&
              typeof reply.reasoning.explanation === 'string' && reply.reasoning.explanation.length > 30) {
        boardLabel='Worked reasoning';boardBody=reply.text+'\n\n'+reply.reasoning.explanation;
      }
      if(boardLabel && window.MochiDesktop?.text(boardLabel, boardBody)){
        // Existing chat text remains recoverable; the mini desktop is only
        // a view and is never a second message, memory, or history stream.
        if(boardLabel !== 'Worked reasoning'){
          waiting.textContent='Displayed on the mini desktop.';
          const original=document.createElement('details');
          const summary=document.createElement('summary');summary.textContent='Show full reply here';
          const text=document.createElement('div');text.textContent=reply.text;
          const reopen=document.createElement('button');reopen.type='button';reopen.textContent='Reopen on mini desktop';
          reopen.addEventListener('click',()=>window.MochiDesktop?.text(boardLabel,boardBody));
          original.append(summary,text,reopen);waiting.appendChild(original);
        }
      }
      // re-adding the bubble is what starts her talking animation
      log.insertBefore(waiting, waiting.nextSibling);
      // never from the model's own words, only from MOCHI's review list
      if (reply.command && /^review( queue)?[.!?]*$/i.test(prompt)) addDecisions(waiting, reply.text);
      if (reply.command && /^lab(?:\s|$)/i.test(prompt)) addLabActions(waiting, reply.labActions);
      if (reply.conflictCode) addConflictActions(waiting, reply.conflictCode);
      if(reply.reasoning && ['local_deterministic','local_document_deduction'].includes(reply.reasoning.source)) {
        const trace = document.createElement('details'); trace.className = 'reasoning-trace';
        const summary = document.createElement('summary');
        summary.textContent = 'Local reasoning · ' + reply.reasoning.status;
        trace.appendChild(summary);
        const op = document.createElement('p'); op.textContent = 'Path: ' + reply.reasoning.operation.replaceAll('_',' ');
        trace.appendChild(op);
        if(typeof reply.reasoning.explanation === 'string'){ const explanation = document.createElement('p'); explanation.textContent = reply.reasoning.explanation; trace.appendChild(explanation); }
        const caption = document.createElement('p'); caption.textContent = reply.reasoning.source === 'local_document_deduction' ? 'Premises from the selected source text (not independently verified):' : 'Premises supplied in this message (not independently verified):';
        trace.appendChild(caption);
        const list = document.createElement('ul');
        for(const premise of reply.reasoning.evidence) {const item = document.createElement('li');item.textContent = premise;list.appendChild(item);}
        trace.appendChild(list); waiting.appendChild(trace);
      }

      if (reply.decision && typeof reply.decision.reason === 'string' &&
          ['possible_self_harm','possible_harm_to_others','communication_context','interpretation_conflict','conflicting_evidence','insufficient_evidence','information_gap'].includes(reply.decision.code)) {
        const note = document.createElement('details'); note.className = 'reasoning-trace';
        const summary = document.createElement('summary'); summary.textContent = reply.decision.code === 'communication_context' ? 'Communication context' : 'Why this was withheld';
        const reason = document.createElement('p'); reason.textContent = reply.decision.reason;
        note.append(summary, reason); waiting.appendChild(note);
      }
      speak(reply.text);
      // A slow or disconnected mood request may never block ordinary chat.
      void showMood(thisTurn);
    } catch (error) {
      waiting.textContent = ['MEMORY_WRITE_FAILED', 'CONVERSATION_FORGET_FAILED'].includes(error.code)
        ? error.message + (error.requestId ? ' Reference: ' + error.requestId : '')
        : "I couldn't answer (" + error.message + '). Is the MOCHI window still open?';
      mood('worried');
    }
    // open a long reply at its first line
    log.scrollTop += waiting.getBoundingClientRect().top - log.getBoundingClientRect().top;
    busy = false;
    form.setAttribute('aria-busy', 'false');
    log.querySelectorAll('.lab-actions button').forEach(button => { button.disabled = false; });
    return true;
  }
  form.removeEventListener('submit', unavailable);
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const text = box.value.trim();
    if (busy || recorder || micPending || !text) return;
    box.value = '';
    if (/^https?:\/\/\S+$/i.test(text) && window.MochiDesktop?.link(text)){
      show('Shared link','user');show('Link displayed. I have not opened it.');return;
    }
    say(text);
  });
  if (notice) notice.hidden = true;  // the real request handler is installed

  const quick = document.createElement('div');
  quick.className = 'quick';
  // Left-side tools use the existing command paths; no generic executable
  // endpoint and no duplicate model/approval path.
  const toolBox=document.createElement('section');toolBox.className='mochi-tool-box';toolBox.hidden=true;
  toolBox.setAttribute('aria-label','Tool controls');
  const toolHeading=document.createElement('h3'), toolBody=document.createElement('div');
  const dismissTool=document.createElement('button');dismissTool.textContent='Close tool';dismissTool.type='button';
  dismissTool.addEventListener('click',()=>{toolBox.hidden=true;toolBody.replaceChildren();});
  toolBox.append(toolHeading,toolBody,dismissTool);
  const element=(tag,text)=>{const el=document.createElement(tag);if(text!==undefined)el.textContent=text;return el;};
  function action(label,fn){const b=element('button',label);b.type='button';b.addEventListener('click',fn);toolBody.appendChild(b);return b;}
  function input(label,max=200){const l=element('label',label),i=element('input');i.type='text';i.maxLength=max;i.autocomplete='off';i.setAttribute('aria-label',label);l.appendChild(i);toolBody.appendChild(l);return i;}
  function group(label,fn){const b=element('button',label);b.type='button';b.addEventListener('click',()=>{toolHeading.textContent=label;toolBody.replaceChildren();toolBox.hidden=false;fn();});quick.appendChild(b);return b;}
  function direct(label,command){const b=element('button',label);b.type='button';b.addEventListener('click',()=>say(command));quick.appendChild(b);}
  function simple(label,command,inputLabel){group(label,()=>{const i=input(inputLabel);action(label==='Dictionary'?'Look up':'Calculate',()=>{if(i.value.trim())say(command+i.value.trim());});action(label==='Dictionary'?'Dictionary help':'Conversion help',()=>say(label==='Dictionary'?'dictionary':'convert'));});}
  group('Help',()=>{toolBody.appendChild(element('p','Choose a tool, or just talk to Mochi.'));action('Show command reference',()=>say('help'));});
  group('Notes',()=>{const note=input('Note to remember',500);action('Remember',()=>{if(note.value.trim())say('Remember that '+note.value.trim());});action('Show remembered notes',()=>say('what do you remember'));});
  direct('Review','review');direct('Skills','skills');direct('Handoff','handoff');
  group('Rehabilitation Lab',()=>{action('Run self-check',()=>say('lab self-check'));action('Open lab guide',()=>say('lab help'));});
  group('Workspace',()=>{action('List drafts',()=>say('workspace list'));action('List journal',()=>say('workspace journal list'));const name=input('Draft name',80);action('Read draft',()=>{if(name.value.trim())say('workspace read '+name.value.trim());});action('Workspace guide',()=>say('workspace help'));});
  const brainButton=element('button','Brain');brainButton.type='button';brainButton.addEventListener('click',()=>{const s=document.getElementById('settingsButton'),p=document.getElementById('settingsPanel');if(p?.hidden)s?.click();document.getElementById('mochi-connector-settings-tab')?.click();});quick.appendChild(brainButton);
  simple('Dictionary','Define ','Word or term');
  group('Academy',async()=>{
    const select=element('select');select.setAttribute('aria-label','Local library reference');const info=element('p','Loading verified local catalog…');
    const page=input('Reader page or chapter',40);page.value='1';const query=input('Find a topic or passage',100);
    toolBody.prepend(select,info);let items=[];
    const selected=()=>items[Number(select.value)];
    action('Open selected',()=>{const item=selected();if(!item)return;let command;
      if(item.kind==='academy') {const number=/^[1-9]\d{0,4}$/.test(page.value.trim())?page.value.trim():'1';command='Book: '+item.id+' '+number;}
      else if(item.kind==='original'){const section=/^(?:chapter|section) [1-9]\d{0,2}$/.test(page.value.trim())?page.value.trim():item.sections?'sections':'chapters';command='Book: '+item.id+' '+section;}
      else {if(item.state==='disabled'){info.textContent='This pack was disabled. Enable the selected pack first.';return;}command='Read me '+item.id;}
      say(command,'Open '+item.title,'reference');});
    action('Find or study',()=>{const item=selected(),q=query.value.trim();if(!item||!q)return;
      if(item.kind==='pack'&&item.state==='disabled'){info.textContent='Enable the selected pack first.';return;}
      const command=item.kind==='pack'?'Study '+item.id+': '+q:'Find in book: '+item.id+' | '+q;
      say(command,'Find '+q,'reference');});
    action('Next part / page',()=>{const item=selected();if(!item)return;if(item.kind==='pack'){say('next part','Next part','reference');return;}
      if(item.kind==='academy'){const n=/^[1-9]\d{0,4}$/.test(page.value.trim())?Number(page.value)+1:2;page.value=String(n);say('Book: '+item.id+' '+n,'Next page','reference');}
      else {info.textContent='Choose a chapter or section to open; original editions keep their own numbering.';}});
    action('Enable selected bundled pack',()=>{const item=selected();if(item?.kind==='pack'&&item.state==='disabled')say('Enable bundled pack '+item.id);else info.textContent='Choose a disabled bundled pack. Reopen Academy after enabling.';});
    action('Show reference catalog',()=>say('academy'));
    try{const r=await fetch('/library',{cache:'no-store'});if(!r.ok)throw Error('Local library unavailable');const data=await r.json();
      items=[...data.books,...data.packs].filter(x=>typeof x.title==='string'&&/^[a-z0-9-]{1,80}$/.test(x.id)&&['academy','original','pack'].includes(x.kind));
      items.forEach((item,index)=>{const option=element('option',item.title+(item.kind==='pack'?' · '+(item.state==='disabled'?'disabled':item.state==='local-copy'?'local copy':'bundled pack'):''));option.value=String(index);select.appendChild(option);});
      info.textContent=items.length+' local references · open in place. No extra pack copy needed.';}catch(error){info.textContent=error.message;}
  });
  simple('Convert','Convert: ','Conversion');
  group('Memory Compiler',()=>{action('Memory lifecycle',()=>say('memory lifecycle'));action('Review candidates',()=>say('memory candidates'));action('Compiler overview',()=>say('memory compiler'));});
  group('Translation',()=>{
    const select=element('select');select.setAttribute('aria-label','Translation language');
    for(const [value,name] of [['italian','Italian'],['latin','Latin'],['sumerian','Sumerian']]){const o=element('option',name);o.value=value;select.appendChild(o);}
    toolBody.append(element('p','Optional offline preview of the most recent short chat reply. English stays unchanged. Only verified supported phrases are translated.'),select);
    const status=element('p','Choose a language.');toolBody.appendChild(status);
    action('Translate latest reply',async()=>{
      const source=lastTranslationText,turn=turnNumber,target=select.value;
      if(!source||busy){status.textContent='No suitable short chat reply is available.';return;}
      try{const r=await post('/translate-display',{text:source,target});
        if(turn!==turnNumber||!status.isConnected||source!==lastTranslationText||select.value!==target)return;
        if(r.status==='meaning_preserved'&&typeof r.translation==='string'){
          window.MochiDesktop?.text('Offline translation · '+select.selectedOptions[0].textContent,r.translation+'\n\nOriginal English: '+source);
          status.textContent='Verified within the supported local phrases.';
        }else status.textContent='This reply is outside the verified translation coverage. The English remains unchanged.';
      }catch(e){if(status.isConnected)status.textContent='Translation unavailable: '+e.message;}
    });
  });
  group('Readiness',async()=>{const status=element('p','Checking local runtime…');toolBody.appendChild(status);
    try{const h=await fetch('/health',{cache:'no-store'}),v=await fetch('/voice/status',{cache:'no-store'});if(!h.ok||!v.ok)throw Error('Could not read local status');const a=await h.json(),b=await v.json();
      status.textContent='Local runtime: '+(a.status==='ready'?'ready':'not ready')+' · '+(a.offline_locked?'offline locked':'configured mode')+'\nPiper: '+(b.piper_ready?'ready':'not installed; use the prepared offline kit or explicitly run MOCHI.bat --setup-speech while online.');
      if(!status.isConnected)return;
      if(a.background_shutdown_available){
        action('Quit Mochi',async()=>{if(busy||recorder||micPending){status.textContent='Finish the current chat or recording before quitting.';return;}
          if(!window.confirm('Quit the local Mochi background process? Saved memories and files are retained.'))return;
          hush();
          try{await post('/runtime/quit',{confirm:'quit_mochi',session_id:session});status.textContent='Mochi is stopping. You can close this page and launch her again.';}
          catch(error){status.textContent='Could not quit: '+error.message;}
        });
      }else status.textContent+='\nForeground runtime: close its launcher or press Ctrl+C there.';}
    catch(error){status.textContent=error.message;}});
  quick.appendChild(toolBox);
  function addButton(label, title, parent, onClick) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = label;
    button.title = title;
    button.setAttribute('aria-label', title);
    button.addEventListener('click', () => onClick(button));
    parent.appendChild(button);
    return button;
  }
  const readLabel = () => 'Read aloud: ' + (aloud ? 'on' : 'off');
  const aloudButton = addButton(readLabel(), 'Read her replies aloud', quick, (button) => {
    aloud = !aloud;
    try { localStorage.setItem('mochi_aloud', aloud ? 'on' : 'off'); } catch (e) {}
    if (!aloud) hush();
    button.textContent = readLabel();
    button.setAttribute('aria-pressed', String(aloud));
  });
  aloudButton.setAttribute('aria-pressed', String(aloud));
  MochiSpeech.controls(quick, speech, () => !busy && !recorder && !micPending);
  addButton('Clear', 'Clear the screen and forget this conversation', quick, async () => {
    if (busy) return;
    busy = true;
    hush();
    let failure = null;
    if (session) {
      try { await post('/chat', {prompt: 'forget our conversation', session_id: session}); }
      catch (e) { failure = e; }
    }
    pendingConflict = null;
    lastTranslationText = null;
    ++turnNumber;
    log.textContent = '';
    window.MochiDesktop?.clear();
    if (failure) {
      // Retain the exact ID locally so Clear can retry this deletion.
      // Discarding the ID here strands an unconfirmed saved conversation.
      show(failure.code === 'CONVERSATION_FORGET_FAILED' ? failure.message :
        "I cleared the screen, but couldn't confirm deletion. Use Clear again when MOCHI is available.");
    } else {
      session = null;
      try { localStorage.removeItem('mochi-session'); } catch (e) {}
    }
    busy = false;
  });
  form.before(quick);

  const picker = document.createElement('input');
  picker.type = 'file';
  picker.accept = '.txt,.md,.csv,.log,.html,.htm,.docx,.pdf,.zip,.png,.jpg,.jpeg,.gif,.webp';
  picker.hidden = true;
  form.appendChild(picker);
  // Both the picker and the chat's drop zone use the same bounded, local
  // document import endpoint. Dropped content is data, never active HTML.
  async function importDocument(file) {
    if (!file) return;
    if (busy || recorder || micPending) {
      show('Wait until the current chat or recording has finished, then drop the file again.');
      return;
    }
    if (/\.(png|jpe?g|gif|webp)$/i.test(file.name)) {
      if(window.MochiDesktop?.image(file))show('Shared image: '+file.name+' (local preview only).','user');
      return;
    }
    if (!/\.(txt|md|csv|log|html?|docx|pdf|zip)$/i.test(file.name)) {
      show('Choose a supported document: HTML, text, Markdown, CSV, Word, PDF or a knowledge pack.');
      return;
    }
    if (!file.size || file.size > 5_000_000) {
      show('Choose a nonempty document under 5 MB.');
      return;
    }
    busy = true;
    form.setAttribute('aria-busy','true');
    try {
      const result=await upload('/document', file,
        {'Content-Type': 'application/octet-stream', 'X-Filename': encodeURIComponent(file.name)});
      window.MochiDesktop?.file(file.name,file.size,result);
      show(result);
    } catch (error) { show(error.message); }
    finally { busy = false; form.setAttribute('aria-busy','false'); }
  }
  picker.addEventListener('change', () => {
    const file = picker.files[0];
    picker.value = '';
    void importDocument(file);
  });
  const chatZone = form.closest('.chat') || form.parentElement;
  const dropsFiles = event => Array.from(event.dataTransfer?.types || []).includes('Files');
  const dropsLink = event => Array.from(event.dataTransfer?.types || []).includes('text/uri-list');
  // Prevent the browser from replacing MOCHI with a dropped document.
  document.addEventListener('dragover', event => { if (dropsFiles(event)) event.preventDefault(); });
  document.addEventListener('drop', event => { if (dropsFiles(event)) event.preventDefault(); });
  chatZone.addEventListener('dragover', event => {
    if (dropsFiles(event) || dropsLink(event)) {
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = dropsFiles(event) ? 'copy' : 'none';
    }
  });
  chatZone.addEventListener('drop', event => {
    if (!dropsFiles(event) && !dropsLink(event)) return;
    event.preventDefault();
    const files = event.dataTransfer?.files;
    if (!files?.length) {
      const uri=(event.dataTransfer?.getData('text/uri-list')||'').split(/\r?\n/).find(x=>x&&!x.startsWith('#'));
      if(uri && window.MochiDesktop?.link(uri))show('Shared link displayed locally. It has not been opened.'); 
      else show('Drop a saved HTML file, not a web link. Use Read: HTTPS-address only with web access explicitly enabled.');
      return;
    }
    if (files.length !== 1) { show('Drop one document at a time.'); return; }
    void importDocument(files[0]);
  });
  const send = box.nextElementSibling;
  const attach = addButton('\ud83d\udcce', 'Add or drop a document into chat', form, () => picker.click());
  attach.className = 'tool';
  form.insertBefore(attach, box);

  // The recording becomes a 16 kHz WAV here, then MOCHI reads it on this computer.
  function wav(samples, rate) {
    const view = new DataView(new ArrayBuffer(44 + samples.length * 2));
    const text = (at, s) => [...s].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
    text(0, 'RIFF'); view.setUint32(4, 36 + samples.length * 2, true); text(8, 'WAVE');
    text(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
    view.setUint32(24, rate, true); view.setUint32(28, rate * 2, true); view.setUint16(32, 2, true);
    view.setUint16(34, 16, true); text(36, 'data'); view.setUint32(40, samples.length * 2, true);
    samples.forEach((s, i) => view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, s)) * 32767, true));
    return new Blob([view], {type: 'audio/wav'});
  }
  const MAX_MIC_BYTES = 8 * 1024 * 1024;
  async function toWav(blob) {
    if (!blob.size || blob.size > MAX_MIC_BYTES) throw new Error('That recording is empty or too large.');
    const context = new AudioContext();
    let sound;
    try {
      sound = await context.decodeAudioData(await blob.arrayBuffer());
    } finally {
      // Failed decoding must release the same hardware/decoder resources as success.
      await context.close();
    }
    if (!Number.isFinite(sound.duration) || sound.duration <= 0 || sound.duration > 61)
      throw new Error('Record at most 60 seconds at a time.');
    const small = new OfflineAudioContext(1, Math.ceil(sound.duration * 16000), 16000);
    const source = small.createBufferSource();
    source.buffer = sound;
    source.connect(small.destination);
    try {
      source.start();
      return wav((await small.startRendering()).getChannelData(0), 16000);
    } finally {
      source.disconnect();
    }
  }
  let micCleanup = null;
  let micPageClosed = false, micGeneration = 0;
  window.addEventListener('pagehide', () => {
    micPageClosed = true;
    if (micCleanup) micCleanup();
    micGeneration++;
  });
  window.addEventListener('pageshow', () => { micPageClosed = false; });
  const talk = addButton('\ud83c\udfa4', 'Talk to her', form, async (button) => {
    if (recorder) {
      try { if (recorder.state !== 'inactive') recorder.stop(); }
      catch (_) { if (micCleanup) micCleanup('Microphone recording failed. Try again.'); }
      return;
    }
    if (busy || micPending || micPageClosed) return;
    hush();
    const generation = ++micGeneration;
    let stream, capture, limit, finished = false, received = 0;
    let pieces = [];
    micPending = true;
    const release = () => {
      clearTimeout(limit);
      if (stream) { stream.getTracks().forEach(track => track.stop()); stream = null; }
      if (recorder === capture) recorder = null;
      if (generation === micGeneration) button.textContent = '\ud83c\udfa4';
      if (micCleanup === cancel) micCleanup = null;
    };
    const cancel = (error) => {
      if (finished) return;
      finished = true;
      pieces = [];
      if (capture && capture.state !== 'inactive') {
        try { capture.stop(); } catch (_) {}
      }
      release();
      micPending = false;
      if (error && !micPageClosed && generation === micGeneration) show(error);
    };
    micCleanup = cancel;
    try {
      stream = await navigator.mediaDevices.getUserMedia({audio: true});
      if (finished || micPageClosed) {
        release();
        return;
      }
      capture = new MediaRecorder(stream);
      recorder = capture;
      capture.ondataavailable = event => {
        if (finished) return;
        received += event.data.size;
        if (received > MAX_MIC_BYTES) return cancel('That recording is too large.');
        pieces.push(event.data);
      };
      capture.onerror = () => cancel('Microphone recording failed. Try again.');
      capture.onstop = async () => {
        if (finished) return;
        finished = true;
        micPending = true; // don't overlap microphone decode/upload with another chat
        const blob = new Blob(pieces);
        pieces = [];
        release();
        const controller = new AbortController();
        const abort = () => controller.abort();
        micCleanup = abort;
        const timeout = setTimeout(abort, 60000);
        try {
          const wavBlob = await toWav(blob);
          if (micPageClosed || generation !== micGeneration) return;
          const heard = await upload('/listen', wavBlob, {'Content-Type': 'audio/wav'}, controller.signal);
          if (micPageClosed || generation !== micGeneration) return;
          micPending = false;
          if (heard) await say(heard);
          else show("I didn't catch any words. Try again, a bit closer to the microphone.");
        } catch (error) { if (!micPageClosed && generation === micGeneration) show(error.message); }
        finally {
          clearTimeout(timeout);
          if (micCleanup === abort) micCleanup = null;
          micPending = false;
        }
      };
      capture.start(1000); // bounded chunks, so the size cap applies during recording
      micPending = false;
      limit = setTimeout(() => {
        try { if (!finished && capture.state !== 'inactive') capture.stop(); }
        catch (_) { cancel('Microphone recording failed. Try again.'); }
      }, 60000);
      button.textContent = '\u25a0';
    } catch (error) {
      cancel("I couldn't use the microphone. Allow it for this page and check one is plugged in.");
    }
  });
  talk.className = 'tool';
  form.insertBefore(talk, send);
  void showMood(turnNumber);
})();
