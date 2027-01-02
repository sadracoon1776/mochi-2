// Connects the Mochi-2 interface to the MOCHI server on this computer.
(function connectMochi() {
  const hud=window.MochiHud;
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
  let lastTranslationText = null, lastTranslationModelAllowed = false;
  // Local display preference only. English remains primary, and the
  // verified display endpoint is never treated as a model or memory route.
  let translationTarget='italian',autoTranslate=false,translationRevision=0,translationStatus=null;
  // Optional local-model drafts are explicitly enabled for this page only.
  let fluentItalian=false;
  let translationStatusText='Automatic translation is off.';
  try{
    const saved=JSON.parse(localStorage.getItem('mochi_display_translation')||'null');
    if(saved&&['english','italian','latin','sumerian'].includes(saved.target)){
      translationTarget=saved.target;autoTranslate=saved.enabled===true&&['italian','latin'].includes(saved.target);
    }
  }catch(_){}
  // Display language is an owner UI choice, never inferred from chat text.
  let primaryHudLanguage=window.MochiHud?.language==='it'?'it':'en',replyLanguageControls=null;
  if(primaryHudLanguage==='it'){translationTarget='italian';autoTranslate=true;}
  const translationName=target=>({english:'English',italian:'Italian',latin:'Latin',sumerian:'Sumerian'})[target];
  function setTranslationStatus(text){translationStatusText=text;if(translationStatus?.isConnected)translationStatus.textContent=text;}
  function translationBody(text,target,useModel){
    return useModel?{text,target,local_model:true}:{text,target};
  }
  function ordinaryTranslationSource(reply){
    return !reply.command&&!reply.referenceOnly&&!reply.privateTurn&&!reply.conflictCode&&
      !reply.reasoning&&!reply.writing&&typeof reply.text==='string'&&reply.text.length<=800;
  }
  function localModelTranslationSource(reply){
    return ordinaryTranslationSource(reply)&&!reply.presentation;
  }
  function clearAutomaticTranslation(){
    window.MochiDesktop?.clearTranslation();
  }
  function saveTranslationPreference(target,enabled){
    if(!['english','italian','latin','sumerian'].includes(target))return;
    translationTarget=target;autoTranslate=enabled===true&&['italian','latin'].includes(target);
    if(!['italian','english'].includes(target))fluentItalian=false;
    translationRevision++;clearAutomaticTranslation();
    try{localStorage.setItem('mochi_display_translation',JSON.stringify({target,enabled:autoTranslate}));}catch(_){}
    setTranslationStatus(target==='english'?'English original selected. No translation is needed.':target==='sumerian'?'Automatic Sumerian sentence translation is unavailable. Manual checks only.':
      autoTranslate?'Automatic '+translationName(target)+' preview is on. '+(primaryHudLanguage==='it'&&target==='italian'?'Italian reply preferred; original English retained.':'English stays primary.'):'Automatic translation is off.');
  }
  window.addEventListener('mochi-hud-language',event=>{
    const language=event.detail?.language;if(!['en','it'].includes(language))return;
    primaryHudLanguage=language;hush();
    saveTranslationPreference(language==='it'?'italian':'english',language==='it');
    if(replyLanguageControls){replyLanguageControls.select.value=translationTarget;replyLanguageControls.auto.checked=autoTranslate;replyLanguageControls.auto.disabled=language==='en';replyLanguageControls.fluent.checked=fluentItalian;replyLanguageControls.fluent.disabled=language==='en';}
  });
  function primaryItalianReply(bubble,reply,result){
    if(primaryHudLanguage!=='it'||translationTarget!=='italian'||!localModelTranslationSource(reply)||!bubble.firstChild||bubble.firstChild.nodeType!==Node.TEXT_NODE)return false;
    bubble.dataset.originalText=reply.text; // existing screen persistence stores the source, not a draft
    bubble.firstChild.textContent=result.translation;
    bubble.lang='it';
    const marker=document.createElement('small');
    marker.className='mochi-translation-provenance';
    marker.textContent=result.status==='meaning_preserved'?'Traduzione locale verificata (frasi supportate).':'Bozza automatica locale non verificata.';
    const original=document.createElement('details'),summary=document.createElement('summary'),text=document.createElement('div');
    summary.textContent='Originale inglese / Original English';text.textContent=reply.text;text.lang='en';
    original.append(summary,text);bubble.append(marker,original);
    return true;
  }
  async function translateOrdinaryReply(bubble,reply,turn){
    if(!autoTranslate||!['italian','latin'].includes(translationTarget))return;
    const target=translationTarget,revision=translationRevision,deskToken=window.MochiDesktop?.translationToken();
    const useModel=fluentItalian&&target==='italian'&&localModelTranslationSource(reply);
    if(!ordinaryTranslationSource(reply)||reply.text.length>(useModel?800:200)){
      setTranslationStatus('Automatic '+translationName(target)+': skipped this nonordinary or protected reply. English remains unchanged.');
      return;
    }
    const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),useModel?65000:2000);
    try{
      const result=await post('/translate-display',translationBody(reply.text,target,useModel),controller.signal);
      if(turn!==turnNumber||revision!==translationRevision||!autoTranslate||target!==translationTarget||!bubble.isConnected)return;
      if(result.status==='meaning_preserved'&&typeof result.translation==='string'){
        window.MochiDesktop?.showTranslation(translationName(target)+' · verified local preview',result.translation,deskToken);
        setTranslationStatus('Automatic '+translationName(target)+' preview: verified within local phrase coverage.');
        if(primaryItalianReply(bubble,reply,result))return result.translation;
      }else if(result.status==='unverified_local_model'&&typeof result.translation==='string'){
        window.MochiDesktop?.showTranslation('Italian · unverified local model draft',result.translation,deskToken);
        setTranslationStatus('Automatic Italian draft from the selected local model. Review before relying on it.');
        if(primaryItalianReply(bubble,reply,result))return result.translation;
      }else{
        window.MochiDesktop?.showTranslation(translationName(target)+' · preview unavailable','This reply is outside the verified coverage. English remains unchanged.',deskToken);
        setTranslationStatus('This reply is outside the verified '+translationName(target)+' coverage. English remains unchanged.');
      }
    }catch(error){
      if(revision===translationRevision&&turn===turnNumber&&autoTranslate)
        setTranslationStatus('Automatic '+translationName(target)+' preview unavailable. English remains unchanged.');
    }finally{clearTimeout(timeout);}
  }

  if(translationTarget==='english')translationStatusText='English original selected. No translation is needed.';
  else if(translationTarget==='sumerian')translationStatusText='Automatic Sumerian sentence translation is unavailable. Manual checks only.';
  else if(autoTranslate)translationStatusText='Automatic '+translationName(translationTarget)+' preview is on. '+(primaryHudLanguage==='it'&&translationTarget==='italian'?'Italian reply preferred; original English retained.':'English stays primary.');
  let pendingConflict = null;
  let currentTool=null, toolRunning=false, toolConflict=null;
  try { session = localStorage.getItem('mochi-session'); } catch (e) {}

  const NEW_COMMANDS = '\n\nReview and skills:\nSkill: name: step; step\nReview\n' +
    'Approve review CODE / Reject review CODE\nTask reviews — evidence-bound task history and memory references\nReason shadow list — inspect reviewed claim roots, not live answers\nSkills\nRetire skill name\nRollback skill name\n' +
    'Link note 1 to note 2 as supports\nLearning history\nHandoff\nBack up\nLab help — agent rehabilitation\nWorkspace help — private drafts, journal and lineage\nBrain help — choose native, local or single-use cloud inference\nDictionary — offline English vocabulary\nDefine: word / Synonyms: word\nAcademy — offline books and study\nBook: language-reasoning 1 / Study: rhetoric / Sense: word | context\nConvert: 250 ml flour to g\nMemory compiler — organize memory wordings\nMemory compile / Memory candidates\nMemory lifecycle / Memory route: text or record ID\nReason in detail: explicit premises and question\nAnalyze document 1: question / Analyze documents 1, 2: question — grounded reasoning\nAnalyze text: premises || Question: ...';

  const style = document.createElement('style');
  style.textContent = '#messages{max-height:min(34vh,320px)}' +  // room to read a review
    '#messages .msg{white-space:pre-wrap;overflow-wrap:anywhere}' +
    '.quick{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}' +
    '.quick button:disabled{opacity:.4;cursor:default}' +
    '.mochi-passage-controls{grid-column:1/-1}.mochi-passage-controls summary{cursor:pointer;font-size:13px}.mochi-passage-controls textarea{width:100%;box-sizing:border-box;resize:vertical;margin:7px 0;background:#392e47;color:#fff;border:1px solid #a99abe;border-radius:6px;padding:7px}.mochi-passage-unit{margin:0 0 10px;padding:10px;border:1px solid #bcabce55;border-radius:8px;overflow-wrap:anywhere}.mochi-passage-unit h3{font-size:13px;margin:0 0 7px}.mochi-passage-unit strong{font-size:12px}.mochi-passage-unit div{white-space:pre-wrap;margin:3px 0 8px}.mochi-passage-unit[data-passage-status=unavailable] h3,.mochi-passage-unit[data-passage-status=lexical_reference] h3{color:#ffda83}' +
    '.mochi-capability-map p{margin:0 0 9px;font-size:12px;line-height:1.4;font-weight:400}.mochi-capability-map summary{cursor:pointer;font-size:13px;margin:0 0 8px}.mochi-capability-map strong{font-weight:600}' +
    '.mochi-tool-light{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:5px;vertical-align:middle;background:#ffd36a;box-shadow:0 0 0 1px #0004}.mochi-tool-light[data-signal=green]{background:#85e5a5}.mochi-tool-light[data-signal=red]{background:#ff8f95}.mochi-tool-signal{display:block;font-weight:600}.mochi-tool-summary{color:#e5d2ef}.mochi-tool-signal[data-signal=green]{color:#b2f3c6}.mochi-tool-signal[data-signal=red]{color:#ffb5b9}.mochi-tool-signal[data-signal=amber]{color:#ffda83}' +
    '#chatForm .tool{flex:none;width:auto;padding:0 9px}' +
    '.mochi-tool-box{grid-column:1/-1;flex-basis:100%;padding:9px;border:1px solid #a99abe55;border-radius:10px;min-width:0}.mochi-tool-box[hidden]{display:none!important}.mochi-tool-box div{display:grid;gap:6px}.mochi-tool-box h3{font-size:14px;margin:0 0 8px}.mochi-tool-box label{display:grid;gap:2px;font-size:12px}.mochi-tool-box input,.mochi-tool-box select{width:100%;min-width:0;box-sizing:border-box;padding:5px;background:#30263b;color:#fff;border:1px solid #a99abe;border-radius:6px}.mochi-tool-box p{white-space:pre-wrap;font-size:12px;margin:4px 0}' +
    '.quick button,.quick a{font:inherit;font-size:12px;color:inherit;background:transparent;' +
    'border:1px solid currentColor;border-radius:999px;padding:3px 10px;cursor:pointer;text-decoration:none}';
  document.head.appendChild(style);

  function show(text, who, retention) {
    const bubble = document.createElement('div');
    bubble.className = who ? 'msg ' + who : 'msg';
    if (retention) bubble.dataset.screenRetention = retention;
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
  const speech = new MochiSpeech.Player(error => {
    if(currentTool?.label==='Voice settings'&&window.MochiDesktop?.active(currentTool.id))
      window.MochiDesktop.toolResult(currentTool.id,'Voice status',"Voice: "+error);
    else show("Voice: " + error);
  });
  function hush() { speech.stop(); }
  function speak(text,locale='en') {
    if (aloud && !recorder && !micPending) speech.speak(text,locale);
  }
  async function upload(path, body, headers, signal) {
    const response = await fetch(path, {method: 'POST', headers, body, signal});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || response.status);
    return data.text;
  }
  async function post(path, body, signal) {
    const response = await fetch(path, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body), signal,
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
  function startToolJob(){
    if(busy||recorder||micPending)return false;
    busy=toolRunning=true;form.setAttribute('aria-busy','true');
    return true;
  }
  function finishToolJob(){
    busy=toolRunning=false;form.setAttribute('aria-busy','false');
  }
  function capabilitySignal(entry){
    return entry?.state==='ready'?'green':['disabled','unavailable'].includes(entry?.state)?'red':'amber';
  }
  function capabilityLabel(entry){
    return ({ready:'Ready',available:'Available',disabled:'Disabled',limited:'Limited',unavailable:'Unavailable',unknown:'Unknown'})[entry?.state]||'Unknown';
  }
  // Extend the existing appearance settings with local connector controls.
  // Secrets never go through /chat, into localStorage, or into reply text.
  function installConnectorSettings() {
    const panel = document.getElementById('settingsPanel');
    if (!panel) return;
    const heading = panel.querySelector('h2');
    if (!heading) return;
    const make = (tag, text) => { const el = document.createElement(tag); if (text) hud.text(el,text); return el; };
    const tabs = make('div'); tabs.className = 'mochi-settings-tabs'; tabs.setAttribute('role', 'tablist');
    const appearance = make('div'), weather = make('div'), connectors = make('div'), personality = make('div');
    personality.id = 'mochi-personality-settings'; personality.setAttribute('role', 'tabpanel');
    appearance.id = 'mochi-appearance-settings'; weather.id='mochi-weather-settings'; connectors.id = 'mochi-connector-settings';
    appearance.setAttribute('role', 'tabpanel'); weather.setAttribute('role','tabpanel');connectors.setAttribute('role', 'tabpanel');
    // Move the original controls as nodes, not replacements. Canonical
    // petal/sakura handlers and saved per-style settings remain attached.
    weather.append(make('p','Decorative local weather effects only. This tab does not request live weather, location, or network access.'));
    const weatherInputs='#sakuraToggle,[data-style],[data-petal]';
    for (const child of [...panel.children]) if (child !== heading) {
      if(child.matches(weatherInputs)||child.querySelector(weatherInputs))weather.appendChild(child);
      else appearance.appendChild(child);
    }
    const appearanceTab = make('button', 'Appearance'), weatherTab=make('button','Weather'), connectorTab = make('button', 'Connectors'), personalityTab = make('button', 'Personality');
    for (const [button, region] of [[appearanceTab, appearance], [weatherTab,weather], [connectorTab, connectors], [personalityTab, personality]]) {
      button.type = 'button'; button.id = region.id + '-tab';
      button.setAttribute('role', 'tab'); button.setAttribute('aria-controls', region.id);
      region.setAttribute('aria-labelledby', button.id);
      tabs.appendChild(button);
    }
    const hudLanguageBox=make('div');hudLanguageBox.className='mochi-hud-language';
    const hudLanguageLabel=make('label','Interface language');
    const hudLanguage=make('select');hudLanguage.id='mochiHudLanguage';hud.attr(hudLanguage,'aria-label','Interface language');
    // Both self-names remain readable regardless of the selected language.
    for(const [value,name] of [['en','English'],['it','Italiano']]){
      const option=document.createElement('option');option.value=value;option.textContent=name;hudLanguage.appendChild(option);
    }
    hudLanguage.value=hud.language;hudLanguageLabel.appendChild(hudLanguage);
    hudLanguageBox.append(hudLanguageLabel,make('p','Changes controls and the language of ordinary reply previews. Original replies stay available; translation and voice depend on installed and supported resources. Commands, reference text and some status details remain unchanged.'));
    hudLanguage.addEventListener('change',()=>hud.setLanguage(hudLanguage.value));
    panel.append(hudLanguageBox,tabs, appearance, weather, connectors, personality);
    const clockBox=make('div'), clockLabel=make('label','Local time zone');
    const clockZone=make('input'); clockZone.type='text'; clockZone.maxLength=64; clockZone.value='system'; hud.attr(clockZone,'aria-label','Local time zone');
    clockLabel.appendChild(clockZone); const clockInfo=make('p','Reading the local computer clock…');
    clockInfo.id='mochi-clock-status';clockInfo.setAttribute('role','status');
    const clockSave=make('button','Save time zone'); clockSave.type='button';
    clockBox.append(clockLabel,clockSave,clockInfo,make('p','Use system for your computer clock (recommended), an installed IANA zone, or UTC-05:00. Recall on yesterday / Recall on 2026-12-29: topic.'));
    appearance.appendChild(clockBox); clockBox.style.fontSize='12px';
    // Preview only the canonical installed cel tracks and emotion profiles.
    // These controls never send an emotion, instruction or memory to the host.
    const portraitAPI=window.MochiPortrait;
    if(portraitAPI&&Array.isArray(portraitAPI.poseNames)&&Array.isArray(portraitAPI.emotionNames)){
      const motionBox=make('div'),motionTitle=make('h3','Animation preview');
      const motionLabel=make('label','Existing motion or expression');
      const selection=make('select');hud.attr(selection,'aria-label','Existing motion or expression');
      const readable=name=>name.replaceAll('_',' ').replace(/^./,s=>s.toUpperCase());
      for(const [kind,names,heading] of [['pose',portraitAPI.poseNames,'Body poses'],['emotion',portraitAPI.emotionNames,'Emotional expressions']]){
        const group=make('optgroup');hud.attr(group,'label',heading);
        for(const name of names){if(typeof name!=='string'||!(/^[a-z_]+$/).test(name))continue;
          const option=make('option',readable(name));option.value=kind+':'+name;group.appendChild(option);
        }
        selection.appendChild(group);
      }
      motionLabel.appendChild(selection);
      const preview=make('button','Preview motion'),rest=make('button','Return to resting');
      preview.type=rest.type='button';
      const motionStatus=make('p','Visual preview only; the existing animation returns to resting.');motionStatus.setAttribute('role','status');
      preview.addEventListener('click',()=>{
        if(busy||recorder||micPending){motionStatus.textContent='Finish the current chat or recording before previewing.';return;}
        const [kind,name]=selection.value.split(':');
        const ok=kind==='pose'&&portraitAPI.poseNames.includes(name)?portraitAPI.setPose(name):
          kind==='emotion'&&portraitAPI.emotionNames.includes(name)?portraitAPI.transitionToEmotion(name):false;
        motionStatus.textContent=ok?'Previewing '+readable(name)+'. Nothing sent or saved.':'This motion is unavailable.';
      });
      rest.addEventListener('click',()=>{portraitAPI.setPose('resting');motionStatus.textContent='Returning to resting.';});
      motionBox.className='mochi-motion-preview';motionBox.append(motionTitle,motionLabel,preview,rest,motionStatus);
      const outfitRow=appearance.querySelector('#mochiOutfit')?.closest('label');
      if(outfitRow)outfitRow.after(motionBox);else appearance.prepend(motionBox);
    }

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
      if(clockSaving||!startToolJob()){hud.text(clockInfo,"Finish the current chat or tool request first.");return;}
      const draft=clockZone.value.trim(),revision=++clockRevision;
      clockSaving=true;clockSave.disabled=clockZone.disabled=true;
      try{
        const value=await post('/clock',{zone:draft});
        if(revision===clockRevision){clockDirty=false;showClock(value);}
      }catch(error){if(revision===clockRevision)clockInfo.textContent=error.message;}
      finally{clockSaving=false;clockSave.disabled=clockZone.disabled=false;finishToolJob();}
    });
    const status = make('p', 'Connector settings not yet checked.');
    status.id = 'mochi-connector-status'; status.setAttribute('role', 'status');
    connectors.appendChild(status);
    const lamps=make('div');lamps.className='mochi-connection-lights';hud.attr(lamps,'aria-label','Connection indicators');
    function makeLamp(label){
      const item=make('p'),dot=make('span'),text=make('span',label+': not checked');
      dot.className='mochi-connection-light';dot.dataset.state='amber';dot.setAttribute('aria-hidden','true');
      item.append(dot,text);lamps.appendChild(item);return {dot,text,label};
    }
    const nativeLamp=makeLamp('Native runtime'),localLamp=makeLamp('Local Ollama'),cloudLamp=makeLamp('Cloud key');
    function light(item,state,value){item.dot.dataset.state=state;hud.text(item.text,item.label+': '+value);}
    connectors.appendChild(lamps);
    const explain = make('p', 'MOCHI’s native model works without any key. Local Ollama is optional; cloud consultations always require a separate preview and send code.');
    connectors.appendChild(explain);
    connectors.appendChild(make('p','Local Ollama needs no sign-in, API key or cloud account.'));
    const authHelp=make('button','Cloud sign-in help');authHelp.type='button';
    authHelp.setAttribute('aria-expanded','false');authHelp.setAttribute('aria-controls','mochi-cloud-auth-help');
    const authDetails=make('div');authDetails.id='mochi-cloud-auth-help';authDetails.hidden=true;authDetails.style.display='none';
    const authIssue=make('p','Cloud sign-in status is not checked.');authIssue.id='mochi-cloud-auth-status';authIssue.setAttribute('role','status');
    const relayHelp=make('p','Cloud relay: open the Ollama app and sign in under Settings (Windows/macOS), or run ollama signin in a terminal. The installed Ollama service handles its own sign-in; MOCHI does not check your account.');
    const directHelp=make('p','Already signed in? For direct cloud access, create an API key in your Ollama account. Enter only that key below, never an SSH public or private key.');
    const authDocs=make('a','Official Ollama sign-in help');authDocs.href='https://docs.ollama.com/cloud/faq';authDocs.target='_blank';authDocs.rel='noopener noreferrer';
    const accountKeys=make('a','Official Ollama API key settings');accountKeys.href='https://ollama.com/settings/keys';accountKeys.target='_blank';accountKeys.rel='noopener noreferrer';
    const enterDirect=make('button','Already signed in — enter API key');enterDirect.type='button';
    authDetails.append(relayHelp,authDocs,directHelp,accountKeys,enterDirect);
    connectors.append(authIssue,authHelp,authDetails);
    authHelp.addEventListener('click',()=>{
      authDetails.hidden=!authDetails.hidden;authDetails.style.display=authDetails.hidden?'none':'';authHelp.setAttribute('aria-expanded',String(!authDetails.hidden));
    });
    const modelLabel = make('label', 'Installed Ollama model');
    const model = make('input'); model.type = 'text'; hud.attr(model,'placeholder','e.g. qwen3.5:4b');
    model.maxLength = 200; model.autocomplete = 'off'; hud.attr(model,'aria-label','Installed Ollama model');
    modelLabel.appendChild(model); connectors.appendChild(modelLabel);
    const local = make('button','Use local Ollama'), native = make('button','Use native brain');
    const install = make('button','Install Ollama'),checkLocal=make('button','Check local connection'),installVoice=make('button','Install Piper voice'),installItalianVoice=make('button','Install Italian Piper voice');
    local.type = native.type = install.type = checkLocal.type = installVoice.type = installItalianVoice.type = 'button'; connectors.append(local, native, install, checkLocal, installVoice,installItalianVoice);
    const keyLabel = make('label','Ollama cloud API key');
    const key = make('input'); key.type = 'password'; key.autocomplete = 'new-password';
    key.maxLength = 512; hud.attr(key,'aria-label','Ollama cloud API key');
    hud.attr(key,'placeholder','Session-only, never in chat');
    keyLabel.appendChild(key); connectors.appendChild(keyLabel);
    enterDirect.addEventListener('click',()=>{if(!key.disabled){key.focus();}});
    const enable = make('button','Enable cloud API key'), disable = make('button','Disable cloud API key');
    enable.type = disable.type = 'button'; connectors.append(enable, disable);
    const cloudModeNote = make('p','Cloud key availability will be checked against the local runtime.');
    cloudModeNote.id='mochi-cloud-mode-note';connectors.appendChild(cloudModeNote);
    connectors.appendChild(make('p', 'Key is kept only in the local server process, cleared on disable or restart. Blank uses OLLAMA_API_KEY if configured locally. Setting a key sends nothing to Ollama.'));
    connectors.appendChild(make('p', 'For a cloud question: Brain cloud prepare MODEL: your question. Review the exact destination and question, then use the single-use send code. Direct cloud calls use https://ollama.com.'));
    const refreshButton = make('button','Refresh connector status'); refreshButton.type = 'button'; connectors.appendChild(refreshButton);
    // The same connector panel can live inside Settings or the Brain tool.
    // The hidden original dialog must not erase the active Brain input.
    let config = null, busySettings = false, mounted=false, connectorRevision=0;
    model.disabled=local.disabled=install.disabled=installVoice.disabled=installItalianVoice.disabled=checkLocal.disabled=key.disabled=enable.disabled=native.disabled=authHelp.disabled=enterDirect.disabled=true;
    const setupDialog=make('dialog');setupDialog.id='mochi-ollama-setup-dialog';
    setupDialog.setAttribute('aria-labelledby','mochi-ollama-setup-title');
    const setupTitle=make('h2','Install Ollama');setupTitle.id='mochi-ollama-setup-title';
    const platformLabel=make('label','Choose installation platform');
    const platform=make('select');hud.attr(platform,'aria-label','Ollama installation platform');
    const platformNames={windows:'Windows',linux:'Linux',macos:'macOS (Macintosh)',android16:'Android 16'};
    for(const [value,name] of Object.entries(platformNames)){const option=make('option',name);option.value=value;platform.appendChild(option);}
    platformLabel.appendChild(platform);
    const platformNote=make('p'),setupSummary=make('p','Setup closes this MOCHI session, prepares the fixed local Qwen2.5 0.5B starter (about 398 MB), checks a small local inference, and opens the new interface. The Windows Ollama package itself needs at least about 4 GB of disk space. Existing native chat and memories remain available; no paid subscription or cloud key is required.');
    platformNote.setAttribute('role','status');
    const cloudLabel=make('label','Enable optional cloud-key controls in the new session (off by default)');
    const setupCloud=make('input');setupCloud.type='checkbox';hud.attr(setupCloud,'aria-label','Allow optional cloud-key controls after setup');cloudLabel.prepend(setupCloud);
    const keyNote=make('p','The new session defaults to local-only; selecting cloud controls permits configuration, not automatic cloud use. Any real cloud consultation still needs its own preview and send code.');
    const official=make('a','Official Ollama download / manual instructions');official.href='https://ollama.com/download';official.target='_blank';official.rel='noopener noreferrer';
    const startSetup=make('button','Proceed with installation'),cancelSetup=make('button','Cancel');
    startSetup.type=cancelSetup.type='button';
    setupDialog.append(setupTitle,platformLabel,platformNote,setupSummary,cloudLabel,keyNote,official,startSetup,cancelSetup);
    document.body.appendChild(setupDialog);
    // The canonical outside-click handler closes Settings. This modal
    // belongs to the current connector panel even though it lives in body.
    setupDialog.addEventListener('pointerdown',event=>event.stopPropagation());
    function updateSetupPlatform(){
      const info=config?.ollama_setup, selected=platform.value, actual=info?.host_platform;
      const allowed=!!info?.setup_supported&&selected===actual;
      startSetup.disabled=!allowed||busySettings;setupCloud.disabled=!allowed;
      if(!allowed)setupCloud.checked=false;
      if(selected==='android16')hud.text(platformNote,'Android 16 has no official Ollama installer supported here. No command will run.');
      else if(selected!==actual)platformNote.textContent='This computer is '+(platformNames[actual]||'an unsupported platform')+'. Select its actual operating system; cross-platform installation is not allowed.';
      else if(!info?.handoff_allowed)hud.text(platformNote,'This foreground session is explicitly offline locked. Close it and run MOCHI.bat --setup-ollama (Windows), or the prepared Python bootstrap --setup-ollama command, in a fresh terminal.');
      else if(!allowed)hud.text(platformNote,'Install Ollama manually using its official download first. Once installed, this tool can prepare the local starter model.');
      else platformNote.textContent='Detected '+platformNames[actual]+'. '+(info.installed_executable?'Ollama is already installed; only missing starter-model data will download.':'The official Windows user-scope WinGet Ollama package will install first. Review any installer prompts.');
    }
    install.addEventListener('click',()=>{
      if(!config||busySettings||busy||recorder||micPending){hud.text(status,'Finish the current chat or tool request first.');return;}
      const actual=config.ollama_setup?.host_platform;
      platform.value=Object.hasOwn(platformNames,actual)?actual:'windows';setupCloud.checked=false;
      updateSetupPlatform();setupDialog.showModal();
    });
    platform.addEventListener('change',updateSetupPlatform);
    cancelSetup.addEventListener('click',()=>setupDialog.close());
    async function watchSetup(run,cloudRequested){
      // The old process exits after handoff. Wait only for the new runtime
      // that reports this setup run and its completed synthetic smoke check.
      const started=Date.now(),deadline=started+65*60*1000;
      while(Date.now()<deadline){
        await new Promise(resolve=>setTimeout(resolve,3000));
        if(Date.now()-started>15000)status.textContent='Awaiting confirmed setup readiness. Check the separate setup window; this closed session cannot see installer progress. If it reported an error, reopen the normal MOCHI shortcut for native chat.';
        const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),2000);
        try{
          const h=await fetch('/health',{cache:'no-store',signal:controller.signal}),health=await h.json();
          if(!h.ok||health.ollama_setup_run!==run)continue;
          const c=await fetch('/connectors',{cache:'no-store',signal:controller.signal}),value=await c.json();
          if(!c.ok||value.ordinary_mode!=='local'||value.local_model!=='qwen2.5:0.5b'||value.offline_locked!==!cloudRequested||value.api_enabled!==false)continue;
          light(nativeLamp,'green','new runtime ready');light(localLamp,'green','starter answered setup smoke check');light(cloudLamp,'red','disabled in new session');
          status.textContent='Local starter smoke check passed and the new MOCHI session is ready. '+(cloudRequested?'Cloud key is still disabled; enable it separately if desired.':'New session is local-only.');
          const reopen=make('button','Open ready MOCHI');reopen.type='button';reopen.addEventListener('click',()=>location.reload());connectors.appendChild(reopen);
          return;
        }catch(_){/* installer/new server not ready; keep the last real state */}
        finally{clearTimeout(timer);}
      }
      hud.text(status,'Setup readiness was not confirmed. Check the setup console for errors, or reopen the normal MOCHI shortcut for native chat.');
    }
    async function watchPiper(run,publish,locale="en"){
      const started=Date.now(),deadline=started+35*60*1000;
      while(Date.now()<deadline){
        await new Promise(resolve=>setTimeout(resolve,3000));
        if(Date.now()-started>15000)publish('Awaiting confirmed Piper readiness. This closed session cannot see setup progress. Check the setup window or reopen the normal MOCHI shortcut if it reports an error.');
        const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),2000);
        try{
          const h=await fetch('/health',{cache:'no-store',signal:controller.signal}),health=await h.json();
          if(!h.ok||health.piper_setup_run!==run||(locale==='it'&&health.piper_setup_locale!=='it'))continue;
          const v=await fetch('/voice/status',{cache:'no-store',signal:controller.signal}),voice=await v.json();
          if(!v.ok||(locale==='it'?voice.piper_italian_ready:voice.piper_ready)!==true)continue;
          light(nativeLamp,'green','new runtime ready');
          publish((locale==='it'?'Italian Paola ':'')+'Piper assets verified and local speech smoke check passed. New MOCHI session is ready; reopen this page if needed.');
          const reopen=make('button','Open ready MOCHI');reopen.type='button';reopen.addEventListener('click',()=>location.reload());connectors.appendChild(reopen);
          return;
        }catch(_){/* installer/new runtime not ready */}
        finally{clearTimeout(timer);}
      }
      publish('Piper readiness was not confirmed. Review setup errors and retry, or reopen the normal MOCHI shortcut for native chat and the original synthesizer.');
    }
    async function installPiper(publish=text=>{status.textContent=text;},locale="en"){
      if(busySettings||busy||recorder||micPending){publish('Finish the current chat or tool request first.');return false;}
      if(!config){
        try{const r=await fetch('/connectors',{cache:'no-store'});if(!r.ok)throw Error('Connector status unavailable');render(await r.json());}
        catch(_){publish('Cannot check voice setup availability. Retry after reconnecting MOCHI.');return false;}
      }
      if(!config?.ollama_setup?.piper_setup_supported){
        publish('Voice setup is unavailable in this launch mode. Close MOCHI, then run MOCHI.bat --setup-piper-session'+(locale==='it'?' --piper-locale it':'')+' in a fresh prepared terminal (Windows). Android 16 is unsupported here.');return false;
      }
      if(!['en','it'].includes(locale))return false;
      const voiceName=locale==='it'?'Italian Paola Medium':'English Amy Medium';
      if(!window.confirm('Install or verify the pinned local '+voiceName+' Piper voice? This explicitly downloads its model (about 63 MB) and required Piper package if missing, closes the current session, checks local speech, and restarts MOCHI. No cloud key is needed or copied; session-only keys must be re-entered after restart. Continue?'))return false;
      if(!startToolJob())return false;
      busySettings=true;++connectorRevision;if(config)render(config);key.value='';
      publish('Starting separate Piper setup. This session closes only after the setup process launches.');
      try{
        const payload={action:'install_piper',confirm:'install_pinned_piper',session_id:session};
        if(locale==='it')payload.locale='it';
        const result=await post('/connectors',payload);
        if(result.status!=='piper_setup_started'||typeof result.run!=='string'||!(/^[0-9a-f]{24}$/).test(result.run))throw Error('Piper setup launch was not confirmed.');
        light(nativeLamp,'amber','restarting');light(cloudLamp,'red','session key cleared on restart');
        publish('Piper setup launched. Wait for the new interface; if setup fails, reopen the normal MOCHI shortcut for native chat.');
        void watchPiper(result.run,publish,locale);return true;
      }catch(error){busySettings=false;finishToolJob();if(config)render(config);publish(error.message||'Piper setup could not start.');return false;}
    }
    installVoice.addEventListener('click',()=>{void installPiper();});
    installItalianVoice.addEventListener('click',()=>{void installPiper(text=>{status.textContent=text;},'it');});
    startSetup.addEventListener('click',async()=>{
      if(startSetup.disabled||!startToolJob())return;
      const selected=platform.value,cloudRequested=setupCloud.checked;
      setupDialog.close();key.value='';busySettings=true;++connectorRevision;if(config)render(config);
      hud.text(status,'Starting a separate Ollama installer. The current session will close only if the installer launches.');
      try{
        const result=await post('/connectors',{action:'install_ollama',platform:selected,cloud_key:cloudRequested,
          confirm:'install_ollama_and_starter',session_id:session});
        if(result.status!=='setup_started'||typeof result.run!=='string'||!(/^[0-9a-f]{24}$/).test(result.run))throw Error('Setup launch was not confirmed.');
        light(nativeLamp,'amber','restarting');light(localLamp,'amber','installing / checking');light(cloudLamp,'red','not enabled in new session');
        hud.text(status,'Installing Ollama in a separate process. Review installer prompts and wait for the new interface. If setup fails, reopen the normal MOCHI shortcut for native chat.');
        void watchSetup(result.run,cloudRequested);
      }catch(error){
        busySettings=false;finishToolJob();if(config)render(config);report(error);
      }
    });
    function render(value) {
      config = value;
      const caps=value.capabilities||{};
      for(const [lamp,entry] of [[nativeLamp,caps.command_runner],[localLamp,caps.local_ollama],[cloudLamp,caps.cloud_api]]){
        const reason=typeof entry?.reason==='string'?entry.reason:'Status not confirmed.';
        light(lamp,capabilitySignal(entry),capabilityLabel(entry)+' · '+reason);
      }
      status.textContent = 'Ordinary chat: ' + (value.ordinary_mode === 'local' ? 'local Ollama' + (value.local_model ? ' · ' + value.local_model : '') : 'native MOCHI') +
        '. Direct cloud API: ' + (value.api_enabled ? (value.api_verified?'enabled (last authorized direct response succeeded)':'enabled (key configured, not verified)') : 'disabled') +
        (value.offline_locked ? (value.local_ollama_allowed ? '. Offline local Ollama mode; web and cloud disabled.' : '. Offline lock active. Native brain only.') : '.');
      cloudModeNote.textContent = value.offline_locked ?
        'Cloud key controls are disabled by this launch mode. Quit the current MOCHI instance (or run MOCHI.bat --stop-background), then explicitly launch MOCHI.bat --skip-update --skip-dependencies --no-ollama from a fresh command window. Enter the key here; ordinary chat stays native and each cloud request still requires a preview and send code.' :
        'Cloud key configuration is available in this foreground session. Enabling it does not verify the key or send a cloud request.';
      if (value.local_model && !model.value) model.value = value.local_model;
      install.disabled=installVoice.disabled=installItalianVoice.disabled=busySettings;checkLocal.disabled=busySettings||value.ordinary_mode!=='local';
      model.disabled = local.disabled = (value.offline_locked && !value.local_ollama_allowed) || busySettings;
      key.disabled = enable.disabled = enterDirect.disabled = value.offline_locked || busySettings;
      authHelp.disabled=value.offline_locked||busySettings;
      if(value.offline_locked){
        authDetails.hidden=true;authDetails.style.display='none';authHelp.setAttribute('aria-expanded','false');
        hud.text(authIssue,'Cloud sign-in and API key entry are disabled in this offline session.');
      }else if(value.cloud_auth_issue==='relay_signin_required'){
        hud.text(authIssue,'Ollama cloud relay requires sign-in. Open Cloud sign-in help.');
      }else if(value.cloud_auth_issue==='direct_key_required'){
        hud.text(authIssue,'Direct cloud authorization was rejected. Replace the account API key.');
      }else{
        hud.text(authIssue,'Cloud sign-in status is not checked. Local Ollama requires no sign-in.');
      }
      native.disabled = disable.disabled = refreshButton.disabled = busySettings;
    }
    function report(error) {
      hud.text(status,error.message || 'Connector settings unavailable.');
    }
    async function refresh() {
      if(busySettings)return;
      const revision=++connectorRevision;
      try {
        const r = await fetch('/connectors', {cache:'no-store'});
        const value = await r.json();
        if (!r.ok) throw new Error(value.error || 'Connector status unavailable.');
        if(revision===connectorRevision)render(value);
      } catch (error) { if(revision===connectorRevision){light(nativeLamp,'red','local status unavailable');light(localLamp,'amber','not checked');light(cloudLamp,'amber','not checked');report(error);} }
    }
    async function change(payload) {
      if (busySettings||!startToolJob()){hud.text(status,"Finish the current chat or tool request first.");return;}
      busySettings = true;
      ++connectorRevision; // ignore any status read started before this change
      if (config) render(config);
      if(payload.action==='check_local'||payload.action==='select_local')light(localLamp,'amber','checking installed model');
      try { render(await post('/connectors', payload)); }
      catch (error) { report(error); }
      finally {
        busySettings = false;finishToolJob();
        if (config) {
          const current = status.textContent;
          render(config);
          if (current !== status.textContent) status.textContent = current;
        }
      }
    }
    local.addEventListener('click', () => change({action:'select_local', model:model.value.trim()}));
    checkLocal.addEventListener('click',()=>change({action:'check_local'}));
    native.addEventListener('click', () => change({action:'native'}));
    enable.addEventListener('click', () => {
      if(busySettings||busy||recorder||micPending){hud.text(status,"Finish the current chat or tool request first.");return;}
      const credential = key.value; key.value = '';
      change(credential ? {action:'enable_api_key', key:credential} : {action:'enable_api_key'});
    });
    disable.addEventListener('click', () => { key.value = ''; change({action:'disable_api_key'}); });
    refreshButton.addEventListener('click', refresh);
    // Canonical settings close on every outside pointerdown, including
    // clicks inside the relocated Brain controls. Only clear this input when
    // it actually belongs to the hidden Settings dialog; Brain cleanup below
    // clears it on close or navigation.
    new MutationObserver(() => { if(panel.hidden&&!mounted) key.value = ''; }).observe(panel,{attributes:true,attributeFilter:['hidden']});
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
          hud.attr(input,'aria-label',group + ' ' + name.replaceAll('_',' '));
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
      if (profileBusy||!startToolJob()){hud.text(profileStatus,"Finish the current chat or tool request first.");return;}
      profileBusy = true; saveProfile.disabled = resetProfile.disabled = true;
      try { showProfile(await post('/temperament',value)); }
      catch(error) { profileStatus.textContent = error.message; }
      finally { profileBusy = false; saveProfile.disabled = resetProfile.disabled = false; finishToolJob(); }
    }
    saveProfile.addEventListener('click', () => {
      const value = {traits:{}, emotional:{}};
      for (const group of Object.keys(value)) for (const [name,input] of Object.entries(profileInputs[group])) {
        if (!input.value || !input.checkValidity()) { hud.text(profileStatus,'Use whole numbers from 0 to 100.'); return; }
        value[group][name] = Number(input.value);
      }
      persistProfile(value);
    });
    resetProfile.addEventListener('click', () => persistProfile(initial));
    const settingsTabs = [appearanceTab, weatherTab, connectorTab, personalityTab], settingsRegions = [appearance, weather, connectors, personality];
    function selectTab(index) {
      settingsTabs.forEach((tab,i) => {
        settingsRegions[i].hidden = i !== index;
        tab.setAttribute('aria-selected', String(i === index)); tab.tabIndex = i === index ? 0 : -1;
      });
      if (settingsRegions[index]===connectors) refresh(); else key.value = '';
      if (settingsRegions[index]===personality) readProfile();
      if (settingsRegions[index]===appearance) readClock();
    }
    settingsTabs.forEach((tab,i) => tab.addEventListener('click', () => selectTab(i)));
    tabs.addEventListener('keydown', event => {
      if (!['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) return;
      event.preventDefault();
      const i = settingsTabs.findIndex(tab => tab.getAttribute('aria-selected') === 'true');
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? settingsTabs.length-1 : (i + (event.key === 'ArrowRight' ? 1 : settingsTabs.length-1)) % settingsTabs.length;
      selectTab(next); settingsTabs[next].focus();
    });
    selectTab(0);
    const css = document.createElement('style');
    css.textContent = '#settingsPanel{width:min(330px,calc(100% - 24px));max-height:calc(100vh - 90px);overflow:auto}' +
      '.mochi-hud-language{margin:0 0 8px;padding:6px;border:1px solid #d7c5df;border-radius:7px}.mochi-hud-language label{display:grid;gap:4px;font-size:13px}.mochi-hud-language select{font:inherit;width:100%;padding:5px}.mochi-hud-language p{font-size:11px;line-height:1.4;margin:5px 0 0}.mochi-settings-tabs{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px;margin:0 0 8px}.mochi-settings-tabs button{padding:7px;font-size:12px}' +
      '#mochi-weather-settings>p{font-size:12px;line-height:1.45;margin:0 0 10px;color:#71517f}' +
      '.mochi-settings-tabs [aria-selected="true"]{background:#7b5b91;color:white}' +
      '#mochi-connector-settings p{font-size:12px;line-height:1.4;margin:8px 0;overflow-wrap:anywhere}' +
      '#mochi-connector-settings input{border:1px solid #d7c5df;border-radius:7px;padding:7px;font:inherit;color:#30263a;background:white;box-sizing:border-box}' +
      '#mochi-connector-settings button{margin:5px 4px 0 0;font-size:12px;padding:6px 9px}' +
      '#mochi-connector-settings button:disabled{opacity:.45;cursor:default}' +
      '.mochi-connection-light{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:7px;background:#b88216}.mochi-connection-light[data-state="green"]{background:#288659}.mochi-connection-light[data-state="red"]{background:#b8464b}.mochi-connection-lights p{display:flex;align-items:center}' +
      '#mochi-ollama-setup-dialog{width:min(520px,90vw);max-height:85vh;overflow:auto;padding:18px;border:1px solid #a99abe;border-radius:12px;background:#fff;color:#30263a}#mochi-ollama-setup-dialog::backdrop{background:#22152b88}#mochi-ollama-setup-dialog p{font-size:13px;line-height:1.4}#mochi-ollama-setup-dialog label{display:block;margin:10px 0}#mochi-ollama-setup-dialog select{display:block;margin-top:4px;padding:6px;width:100%}#mochi-ollama-setup-dialog button{margin:10px 6px 0 0;padding:8px}#mochi-ollama-setup-dialog a{display:block;font-size:13px}' +
      '#mochi-personality-settings p,#mochi-personality-settings label{font-size:12px;line-height:1.4}' +
      '#mochi-personality-settings label{display:flex;justify-content:space-between;align-items:center;margin:5px 0;gap:8px}' +
      '#mochi-personality-settings input{width:65px;padding:4px;background:white;color:#30263a}' +
      '#mochi-personality-settings h3{font-size:13px;margin-top:10px}' +
      '.mochi-motion-preview{margin-top:12px;border-top:1px solid #b59aba55;padding-top:8px;font-size:12px}.mochi-motion-preview h3{font-size:13px;margin:0 0 6px}.mochi-motion-preview select{display:block;width:100%;padding:5px;margin:4px 0 6px}.mochi-motion-preview button{padding:6px 8px;margin:2px 4px 0 0}.mochi-motion-preview p{line-height:1.4}';
    document.head.appendChild(css);
    const home=document.createComment('connector settings home');
    connectors.before(home);
    document.getElementById('settingsButton')?.addEventListener('click',event=>{
      if(mounted&&!window.MochiDesktop?.clear()){
        event.preventDefault();event.stopImmediatePropagation();
      }
    },true);
    return {
      installPiper,
      mount(target){
        selectTab(0);panel.hidden=true;document.getElementById('settingsButton')?.setAttribute('aria-expanded','false');
        target.appendChild(connectors);connectors.hidden=false;mounted=true;key.value='';refresh();
      },
      restore(){if(!mounted)return;mounted=false;key.value='';home.after(connectors);selectTab(0);}
    };
  }
  const connectorSettings=installConnectorSettings();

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
      presentation: reply.presentation, writing: reply.writing, referenceOnly: reply.reference_only === true,privateTurn:reply.private_turn!==false};
  }
  // Approve and Reject buttons, so nobody has to type a review code
  function addDecisions(bubble, text, dispatch=say) {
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
          dispatch(word + ' review ' + code);
        });
        row.appendChild(button);
      }
      bubble.appendChild(row);
    }
  }
  function addObjectiveDecisions(container,text,dispatch){
    const at=text.indexOf('Waiting for a decision:');
    if(at<0||!text.startsWith('Current objective:'))return;
    for(const [,number] of text.slice(at).matchAll(/^(\d+)\. /gm)){
      const row=document.createElement('div');row.className='quick';
      for(const word of ['accept','decline']){
        const button=document.createElement('button');button.type='button';
        button.textContent=(word==='accept'?'Accept ':'Decline ')+number;
        button.addEventListener('click',()=>{if(!busy){row.querySelectorAll('button').forEach(b=>b.disabled=true);dispatch(word+' objective '+number);}});
        row.appendChild(button);
      }
      container.appendChild(row);
    }
  }
  // Lab controls are returned as structured owner-panel data. Never derive a
  // command from model text, a source finding, or a candidate diff.
  function addLabActions(bubble, actions, dispatch=say, prefill=null) {
    if (!Array.isArray(actions)) return;
    const row = document.createElement('div');
    row.className = 'quick lab-actions';
    hud.attr(row,'aria-label','Rehabilitation Lab actions');
    for (const action of actions.slice(0, 24)) {
      if (!action || typeof action.label !== 'string' || typeof action.command !== 'string' ||
          !['run', 'prefill'].includes(action.mode)) continue;
      // Approval must always be a draft in the operator's own input field.
      if (/^lab approve\b/i.test(action.command) && action.mode !== 'prefill') continue;
      const button = document.createElement('button');
      button.type = 'button';
      button.disabled = false;
      button.textContent = action.label;
      button.addEventListener('click', () => {
        if (busy) return;
        if (action.mode === 'prefill') {
          if(prefill)prefill(action.command);
          else{box.value = action.command;box.focus();box.setSelectionRange(box.value.length, box.value.length);}
        } else {
          dispatch(action.command);
        }
      });
      row.appendChild(button);
    }
    if (row.childElementCount) bubble.appendChild(row);
  }
  function addConflictActions(bubble, code, dispatch=say, includeCancel=false) {
    if (typeof code !== 'string' || !/^[a-f0-9]{16}$/.test(code)) return;
    const row = document.createElement('div');
    row.className = 'quick memory-conflict-actions';
    hud.attr(row,'aria-label','Choose which memory is current');
    for (const [label, choice, title] of [
      ['Yes', 'yes', 'Yes — keep the previous memory'],
      ['No', 'no', 'No — update to the other wording'],
      ...(includeCancel?[['Cancel','cancel','Cancel this memory decision']]:[])
    ]) {
      const button = document.createElement('button');
      button.type = 'button';
      hud.text(button,label);
      hud.attr(button,'title',title);
      button.addEventListener('click', () => {
        if (busy || pendingConflict !== code) return;
        row.querySelectorAll('button').forEach(b => { b.disabled = true; });
        dispatch('Memory conflict ' + code + ' ' + choice, label);
      });
      row.appendChild(button);
    }
    bubble.appendChild(row);
  }
  function addReplyDetails(waiting,reply){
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
  }
  async function sayTool(prompt, displayText, boardRequest, id=currentTool?.id){
    if(!id||!window.MochiDesktop?.active(id)||!prompt)return false;
    // An existing visible memory choice is not implicitly cancelled by a tool.
    // The existing read-only compiler views retain their special safe route.
    const choice=/^memory conflict ([a-f0-9]{16}) (?:yes|no|cancel)$/i.exec(prompt);
    const safeView=/^\s*memory (?:lifecycle[.!?]*\s*$|route:)/i.test(prompt);
    if(pendingConflict&&!(choice&&choice[1]===pendingConflict)&&!safeView){
      currentTool.status.textContent='Resolve or cancel the pending memory choice before running another tool.';
      return false;
    }
    if(!startToolJob()){
      currentTool.status.textContent='Finish the current chat, recording or tool request first.';
      return false;
    }
    const tool=currentTool,oldConflict=pendingConflict;
    hud.text(tool.status,'Working locally…');
    setToolSignal(tool,'amber','Working · waiting for the local runner');
    if(!oldConflict||toolConflict?.id!==id||choice)window.MochiDesktop.toolResult(id,'Working locally…','Waiting for the local tool to finish.');
    ++turnNumber;  // invalidate an earlier asynchronous mood read, not latest chat text
    try{
      const reply=await ask(prompt);
      if(!reply.conflictCode&&toolConflict?.id===id)toolConflict=null;
      if(!window.MochiDesktop.active(id))return false;
      const caption=boardRequest==='reference'?'Local reference':reply.presentation?.kind==='book'?'Local book':reply.presentation?.kind==='recipe'?'Local recipe':'Tool result';
      const result=window.MochiDesktop.toolResult(id,caption,reply.text);
      if(!result){tool.status.textContent='Result exceeds the local display limit.';setToolSignal(tool,'amber','Local runner replied · display limit exceeded');return false;}
      const dictionaryMissing=tool.label==='Dictionary'&&reply.text==='Bundled dictionary is missing or damaged. No network request was made.';
      const academyUnavailable=tool.label==='Academy'&&reply.text.startsWith('Academy could not open that resource:');
      const wrongReader=tool.label==='Academy'&&reply.text.startsWith('The selected pack is not being read in this conversation.');
      setToolSignal(tool,dictionaryMissing||academyUnavailable?'red':wrongReader?'amber':'green',dictionaryMissing?'Bundled dictionary missing or damaged':academyUnavailable?'Local reference could not be opened':wrongReader?'Selected pack is not the active reader':'Local runner replied · read the result');
      hud.text(tool.status,tool.label==='Skills'&&/^skills[.!?]*$/i.test(prompt)?'Skill list loaded below. Refresh to check for changes.':'Ready. You can continue chatting.');
      const dispatch=(command,label)=>sayTool(command,label,undefined,id);
      if(reply.command&&/^review( queue)?[.!?]*$/i.test(prompt))addDecisions(result,reply.text,dispatch);
      if(/^objectives[.!?]*$/i.test(prompt))addObjectiveDecisions(result,reply.text,dispatch);
      if(reply.command&&Array.isArray(reply.labActions))addLabActions(result,reply.labActions,dispatch,tool.prefill);
      if(reply.conflictCode&&reply.conflictCode!==oldConflict){
        toolConflict={id,code:reply.conflictCode};
        tool.status.textContent='A memory choice is pending. Choose Yes, No or Cancel below.';
        setToolSignal(tool,'amber','Waiting for your memory choice');
        addConflictActions(result,reply.conflictCode,dispatch,true);
      }else if(reply.conflictCode&&toolConflict?.id===id){
        // A read-only view cannot hide an unresolved choice: repeat the exact
        // token-bound buttons without creating a new decision.
        addConflictActions(result,reply.conflictCode,dispatch,true);
        tool.status.textContent='The same memory choice is still pending.';
        setToolSignal(tool,'amber','Waiting for your memory choice');
      }
      addReplyDetails(result,reply);return true;
    }catch(error){
      if(choice&&oldConflict&&toolConflict?.id===id&&!pendingConflict)pendingConflict=oldConflict;
      if(window.MochiDesktop.active(id)){
        hud.text(tool.status,'Tool request failed. Nothing was automatically retried.');
        setToolSignal(tool,'red','Local request failed · see the error below');
        const detail=error.message+(error.requestId?' Reference: '+error.requestId:'');
        const result=window.MochiDesktop.toolResult(id,'Tool request failed',detail);
        if(result&&pendingConflict&&toolConflict?.id===id)addConflictActions(result,pendingConflict,(c,l)=>sayTool(c,l,undefined,id),true);
      }
      return false;
    }finally{finishToolJob();}
  }
  async function say(prompt, displayText, boardRequest) {
    if (busy || recorder || micPending || !prompt) return false;
    hush();
    const thisTurn = ++turnNumber;
    lastTranslationText = null;lastTranslationModelAllowed=false;
    clearAutomaticTranslation();
    busy = true;
    form.setAttribute('aria-busy', 'true');
    log.querySelectorAll('.lab-actions button, .memory-conflict-actions button').forEach(button => { button.disabled = true; });
    // Do not persist either half until the server returns its privacy decision.
    const userBubble = show(displayText || prompt, 'user', 'private');
    const waiting = show('Thinking…', null, 'private');
    mood('thinking');
    try {
      const reply = await ask(prompt);
      if(toolConflict&&!pendingConflict){
        toolConflict=null;
        if(currentTool){currentTool.status.textContent='Memory choice resolved or cancelled in chat.';}
        document.querySelectorAll('#mochi-mini-desktop .memory-conflict-actions button').forEach(b=>b.disabled=true);
      }
      // Ordinary panel commands retain their existing refresh behavior.
      // For chat, only an explicit nonprivate reply may release the pair.
      if (reply.privateTurn === false || (reply.command && reply.privateTurn !== true)) {
        delete userBubble.dataset.screenRetention;
        delete waiting.dataset.screenRetention;
      }
      waiting.textContent = reply.text;
      // Keep the existing manual verified preview for all short chat replies
      // it previously accepted. A local model gets only nonprotected,
      // ordinary text and never receives a reasoning, writing, or reference artifact.
      if(!reply.command && !reply.referenceOnly && typeof reply.text==='string' && reply.text.length<=800){
        lastTranslationText=reply.text;
        lastTranslationModelAllowed=localModelTranslationSource(reply);
      }
      // Explicit host metadata (or an owner-selected reader action) routes
      // artifacts to the display surface; never parse model prose as proof.
      let boardLabel = null, boardBody = reply.text;
      if (boardRequest === 'reference') boardLabel='Local reference';
      else if(reply.presentation?.kind === 'recipe') boardLabel='Local recipe';
      else if(reply.presentation?.kind === 'reference') boardLabel='Local reference';
      else if(reply.presentation?.kind === 'book') boardLabel='Local book';
      else if(reply.writing?.status === 'draft_only') boardLabel='Writing draft · not saved';
      else if(reply.reasoning?.source === 'local_deterministic' && reply.reasoning.status === 'supported' &&
              typeof reply.reasoning.explanation === 'string' && reply.reasoning.explanation.length > 30) {
        boardLabel='Worked reasoning';boardBody=reply.text+'\n\n'+reply.reasoning.explanation;
      }
      if(boardLabel&&currentTool&&window.MochiDesktop?.active(currentTool.id)){
        // While reading a tool, ordinary messages do not replace its result or
        // controls. The owner can explicitly open a new chat artifact.
        const open=document.createElement('button');open.type='button';open.textContent='Display on mini desktop';
        open.addEventListener('click',()=>window.MochiDesktop?.text(boardLabel,boardBody));
        waiting.appendChild(open);
      }else if(boardLabel && window.MochiDesktop?.text(boardLabel, boardBody)){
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
      // Private document-search excerpts without a desktop presentation
      // remain in chat. An owner-selected excerpt can be drafted explicitly;
      // no ordinary or protected reply is automatically passed to translation.
      if(!boardLabel&&reply.referenceOnly&&!reply.decision&&typeof reply.text==='string'){
        const source=document.createElement('span');source.textContent=reply.text;
        waiting.replaceChildren(source);window.MochiDesktop?.passageButton(source,waiting);
      }
      // re-adding the bubble is what starts her talking animation
      log.insertBefore(waiting, waiting.nextSibling);
      // never from the model's own words, only from MOCHI's review list
      if (reply.command && /^review( queue)?[.!?]*$/i.test(prompt)) addDecisions(waiting, reply.text);
      if (reply.command && /^lab(?:\s|$)/i.test(prompt)) addLabActions(waiting, reply.labActions);
      if (reply.conflictCode) addConflictActions(waiting, reply.conflictCode);
      addReplyDetails(waiting,reply);
      const italianPrimary=primaryHudLanguage==='it';
      if(!italianPrimary)speak(reply.text);
      const localized=await translateOrdinaryReply(waiting,reply,thisTurn);
      if(italianPrimary&&primaryHudLanguage==='it'&&thisTurn===turnNumber){
        // Do not synthesize English through a voice labelled Italian.
        // A failed/unsupported translation retains original content and actions.
        if(typeof localized==='string'&&localized.trim())speak(localized,'it');
        else{
          const unavailable=document.createElement('small');
          unavailable.className='mochi-translation-provenance';
          unavailable.lang='it';
          unavailable.textContent='Traduzione italiana non disponibile; originale inglese conservato. Voce italiana non riprodotta.';
          waiting.appendChild(unavailable);
        }
      }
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
    if (/^https?:\/\/\S+$/i.test(text)){
      if(window.MochiDesktop?.link(text)){show('Shared link','user');show('Link displayed. I have not opened it.');}
      else{box.value=text;}
      return;
    }
    say(text);
  });
  if (notice) notice.hidden = true;  // the real request handler is installed

  const quick = document.createElement('div');
  quick.className = 'quick';
  // Left-side tools use the existing command paths; no generic executable
  // endpoint and no duplicate model/approval path.
  let toolBody;
  const element=(tag,text)=>{const el=document.createElement(tag);if(text!==undefined)hud.text(el,text);return el;};
  function action(label,fn){const b=element('button',label);b.type='button';b.addEventListener('click',fn);toolBody.appendChild(b);return b;}
  function input(label,max=200){const l=element('label',label),i=element('input');i.type='text';i.maxLength=max;i.autocomplete='off';hud.attr(i,'aria-label',label);l.appendChild(i);toolBody.appendChild(l);return i;}
  const toolDescriptions={
    Help:'Find supported commands and how to use the tools.',
    Notes:'Save notes you choose and view remembered personal details.',
    Review:'Inspect pending proposals; approval records your choice, not permission to execute.',
    Skills:'View approved repeatable procedures. New skills are proposed through chat, then approved in Review.',
    Handoff:'Summarize current work so you can resume later.',
    Objectives:'Review proposed objectives and decide which to accept.',
    'Rehabilitation Lab':'Inspect agent recovery cases, run a self-check, or submit an explicit recovery command.',
    Workspace:'Read local drafts and journal entries; nothing is submitted automatically.',
    Dictionary:'Look up English words in the local dictionary.',
    Academy:'Read and search the local library and enabled reference packs.',
    Convert:'Calculate supported unit and ingredient conversions locally.',
    'Memory Compiler':'Inspect how saved memories are grouped, tracked and reviewed.',
    Translation:'Translate supported phrases without replacing the original; broader drafts need a selected local model.',
    Readiness:'Refresh runtime and voice checks; command tools use the same local runner.',
    'Voice settings':'Choose a local speech engine, tune the voice, and preview it.',
    Clear:'Clear this conversation; saved personal notes remain separate.'
  };
  const toolSignals=new Map();
  function setToolSignal(record,level,message){
    if(!record?.signal||!record.signal.isConnected)return;
    const {signal,light,label}=record;
    signal.dataset.signal=level;signal.replaceChildren();
    const marker=element('span');marker.className='mochi-tool-light';marker.dataset.signal=level;marker.setAttribute('aria-hidden','true');
    signal.append(marker);hud.text(signal,message);
    light.dataset.signal=level;
    const button=toolSignals.get(label);
    if(button){const caption=toolDescriptions[label]+' · '+message;hud.attr(button,'title',caption);hud.attr(button,'aria-description',caption);}
  }
  function group(label,fn){
    const b=element('button',label);b.type='button';
    const description=toolDescriptions[label],light=element('span');
    if(description){
      light.className='mochi-tool-light';light.dataset.signal='amber';light.setAttribute('aria-hidden','true');b.prepend(light);
      hud.attr(b,'title',description+' · Not checked');hud.attr(b,'aria-description',description+' · Not checked');toolSignals.set(label,b);
    }
    b.addEventListener('click',()=>{
      const panel=element('section');panel.className='mochi-tool-box';hud.attr(panel,'aria-label','Tool controls');
      const status=element('p',description?'Choose a control; results appear in the mini desktop.':'Ready.');status.setAttribute('role','status');
      const content=element('div'),signal=description?element('p'):null;
      if(signal){signal.className='mochi-tool-signal';signal.setAttribute('role','status');hud.attr(signal,'aria-label',label+' connection status');
        const summary=element('p',description);summary.className='mochi-tool-summary';panel.append(summary,signal);}
      panel.append(status,content);
      let id;
      const canLeave=()=>{
        if(toolRunning||(pendingConflict&&toolConflict?.id===id)){
          status.textContent=toolRunning?'Finish the current tool request first.':'Resolve or cancel the memory choice before leaving this tool.';
          return false;
        }
        return true;
      };
      const record={label,status,prefill:null,cleanup:null,signal,light};
      id=window.MochiDesktop?.openTool(label,panel,{canLeave,cleanup:()=>{
        record.cleanup?.();
        if(description){light.dataset.signal='amber';hud.attr(b,'title',description+' · Not checked in this view');hud.attr(b,'aria-description',description+' · Not checked in this view');}
        if(currentTool===record){currentTool=null;toolBody=null;}
      }});
      if(!id)return;
      record.id=id;currentTool=record;toolBody=content;
      if(signal)setToolSignal(record,'amber','Not checked · choose a control');
      fn(record);
    });quick.appendChild(b);return b;
  }
  function direct(label,command){group(label,()=>{action('Refresh '+label,()=>sayTool(command));void sayTool(command);});}
  function simple(label,command,inputLabel){group(label,()=>{const i=input(inputLabel);action(label==='Dictionary'?'Look up':'Calculate',()=>{if(i.value.trim())sayTool(command+i.value.trim());});action(label==='Dictionary'?'Dictionary help':'Conversion help',()=>sayTool(label==='Dictionary'?'dictionary':'convert'));});}
  group('Help',()=>{toolBody.appendChild(element('p','Choose a tool, or just talk to Mochi.'));action('Show command reference',()=>sayTool('help'));});
  group('Notes',()=>{const note=input('Note to remember',500);action('Remember',()=>{if(note.value.trim())sayTool('Remember that '+note.value.trim());});action('Show remembered notes',()=>sayTool('what do you remember'));});
  direct('Review','review');
  group('Skills',()=>{action('Refresh Skills',()=>sayTool('skills'));toolBody.appendChild(element('p','If the list is empty, tell Mochi: Skill: name: step; step. Then check Review to approve it.'));void sayTool('skills');});
  direct('Handoff','handoff');direct('Objectives','objectives');
  group('Rehabilitation Lab',record=>{
    action('Run self-check',()=>sayTool('lab self-check'));action('Open lab guide',()=>sayTool('lab help'));
    const command=input('Lab command to review or submit',8000);
    record.prefill=value=>{command.value=value;record.status.textContent='Review the command and add your own reason if requested. Submit explicitly when ready.';command.focus();command.setSelectionRange(value.length,value.length);};
    action('Submit entered lab command',()=>{if(/^(?:lab(?:\s|$)|welcome\s+|open case\s+|start\s+\d+\s*$)/i.test(command.value.trim()))sayTool(command.value.trim());else record.status.textContent='Enter an explicit Lab command.';});
  });
  group('Workspace',()=>{action('List drafts',()=>sayTool('workspace list'));action('List journal',()=>sayTool('workspace journal list'));const name=input('Draft name',80);action('Read draft',()=>{if(name.value.trim())sayTool('workspace read '+name.value.trim());});action('Workspace guide',()=>sayTool('workspace help'));});
  group('Brain',record=>{if(connectorSettings){connectorSettings.mount(toolBody);record.cleanup=()=>connectorSettings.restore();}action('Brain status',()=>sayTool('brain status'));action('Brain help',()=>sayTool('brain help'));});
  simple('Dictionary','Define ','Word or term');
  group('Academy',record=>{
    const select=element('select');hud.attr(select,'aria-label','Local library reference');const info=element('p','Loading verified local catalog…');
    const page=input('Reader page or chapter',40);page.value='1';const query=input('Find a topic or passage',100);
    toolBody.prepend(select,info);let items=[],loading=false,lastSelection=null,catalogController=null;
    const catalogActions=[];
    const selected=()=>items[Number(select.value)];
    const selectedKey=item=>item?item.kind+':'+item.id:null;
    function selectedCommand(){
      const item=selected();if(!item)return null;
      let command;
      if(item.kind==='academy'){
        const number=page.value.trim();
        if(!/^[1-9]\d{0,4}$/.test(number)){hud.text(record.status,'Enter a positive reader page number.');return null;}
        command='Book: '+item.id+' '+number;
      }
      else if(item.kind==='original'){const section=/^(?:chapter|section) [1-9]\d{0,2}$/.test(page.value.trim())?page.value.trim():item.sections?'sections':'chapters';command='Book: '+item.id+' '+section;}
      else {if(item.state==='disabled'){hud.text(info,'This pack was disabled. Enable the selected pack first.');return null;}command='Read me '+item.id;}
      return {item,command};
    }
    catalogActions.push(action('Open selected',()=>{const pick=selectedCommand();if(pick)sayTool(pick.command,'Open '+pick.item.title,'reference');}));
    catalogActions.push(action('Recall selected in chat',()=>{
      const pick=selectedCommand();
      if(!pick)return;
      // The chat receives the exact validated book or pack command, never a
      // bare display title. Preserve a different unsent draft.
      if(busy||recorder||micPending){hud.text(record.status,'Finish the current chat or recording first.');return;}
      if(box.value.trim()&&box.value!==pick.command){hud.text(record.status,'Your chat draft is still present. Send or clear it before recalling a reference.');return;}
      box.value=pick.command;box.focus();
      hud.text(record.status,'The selected reference command is in chat. Press Send or Enter to read it.');
    }));
    catalogActions.push(action('Find or study',()=>{const item=selected(),q=query.value.trim();if(!item||!q){hud.text(record.status,'Enter a literal search phrase first.');return;}
      if(item.kind==='pack'&&item.state==='disabled'){hud.text(info,'Enable the selected pack first.');return;}
      const command=item.kind==='pack'?'Study '+item.id+': '+q:'Find in book: '+item.id+' | '+q;
      sayTool(command,'Find '+q,'reference');}));
    const searchShelf=(scope)=>{
      const q=query.value.trim();
      if(!q){hud.text(record.status,'Enter a literal search phrase first.');return;}
      sayTool('Search '+scope+': '+q,'Search '+scope,'reference');
    };
    action('Search all references',()=>searchShelf('library'));
    action('Search all books',()=>searchShelf('books'));
    action('Search training sources',()=>searchShelf('training'));
    catalogActions.push(action('Next part / page',async()=>{
      const item=selected();if(!item)return;
      if(item.kind==='pack'){
        if(item.state==='disabled'){hud.text(info,'Enable the selected pack first.');return;}
        // The backend verifies this exact pack against the current session,
        // even if an ordinary chat turn changed its active reader.
        await sayTool('Next part of '+item.id,'Next part','reference');return;
      }
      if(item.kind==='academy'){
        const previous=page.value.trim();
        if(!/^[1-9]\d{0,4}$/.test(previous)){hud.text(record.status,'Enter a positive reader page number.');return;}
        const n=Number(previous)+1;
        if(n>99999){hud.text(record.status,'Enter a positive reader page number.');return;}
        if(await sayTool('Book: '+item.id+' '+n,'Next page','reference')&&record.signal.dataset.signal!=='red'&&
            selectedKey(selected())===selectedKey(item)&&page.value.trim()===previous)page.value=String(n);
      }
      else {hud.text(info,'Choose a chapter or section to open; original editions keep their own numbering.');}
    }));
    catalogActions.push(action('Enable selected bundled pack',async()=>{
      const item=selected();
      if(item?.kind!=='pack'||item.state!=='disabled'){hud.text(info,'Choose a disabled bundled pack.');return;}
      if(await sayTool('Enable bundled pack '+item.id)&&info.isConnected){
        const refreshed=await loadCatalog(selectedKey(selected())||selectedKey(item));
        if(refreshed&&info.isConnected&&selectedKey(selected())===selectedKey(item)){
          if(selected().state==='disabled'){
            hud.text(info,'The selected pack is still disabled. Read the command result.');
            setToolSignal(record,'amber','Selected pack is still disabled');
          }
        }
      }
    }));
    const refresh=action('Refresh library list',()=>{void loadCatalog();});
    action('Show reference catalog',()=>sayTool('academy'));
    function toggleCatalogControls(disabled){
      select.disabled=disabled;for(const button of catalogActions)button.disabled=disabled;
    }
    record.cleanup=()=>catalogController?.abort();
    select.addEventListener('change',()=>{lastSelection=selectedKey(selected());});
    async function loadCatalog(preferred=selectedKey(selected())||lastSelection){
      if(loading||!info.isConnected)return false;
      loading=true;refresh.disabled=true;toggleCatalogControls(true);
      setToolSignal(record,'amber','Checking local catalog…');hud.text(info,'Loading verified local catalog…');
      const controller=new AbortController();catalogController=controller;
      const timeout=setTimeout(()=>controller.abort(),5000);
      try{
        const r=await fetch('/library',{cache:'no-store',signal:controller.signal});if(!r.ok)throw Error('Local library unavailable');
        const data=await r.json();if(!info.isConnected)return false;
        items=[...data.books,...data.packs].filter(x=>typeof x.title==='string'&&/^[a-z0-9-]{1,80}$/.test(x.id)&&['academy','original','pack'].includes(x.kind));
        select.replaceChildren();
        items.forEach((item,index)=>{const option=document.createElement('option');option.textContent=item.title+(item.kind==='pack'?' · '+(item.state==='disabled'?'disabled':item.state==='local-copy'?'local copy':'bundled pack'):'');option.value=String(index);select.appendChild(option);});
        const retained=items.findIndex(item=>selectedKey(item)===preferred);
        if(retained>=0)select.value=String(retained);
        lastSelection=selectedKey(selected())||preferred;
        info.textContent=items.length+' local references · open in place. No extra pack copy needed.';
        setToolSignal(record,items.length?'green':'amber',items.length?'Local catalog returned · references verified when opened':'No local references listed');
        return true;
      }catch(error){
        if(info.isConnected){items=[];select.replaceChildren();hud.text(info,'Local library unavailable. Refresh the list to retry.');setToolSignal(record,'red','Local catalog unavailable');}
        return false;
      }finally{
        clearTimeout(timeout);catalogController=null;loading=false;
        if(info.isConnected){refresh.disabled=false;toggleCatalogControls(!items.length);}
      }
    }
    void loadCatalog();
  });
  simple('Convert','Convert: ','Conversion');
  group('Memory Compiler',()=>{action('Memory lifecycle',()=>sayTool('memory lifecycle'));action('Review candidates',()=>sayTool('memory candidates'));action('Compiler overview',()=>sayTool('memory compiler'));});
  let cuneiformFontPromise=null; // one immutable local font per page, loaded only on demand
  const translationTool=group('Translation',record=>{
    const signalForLanguage=()=>{
      if(translationTarget==='sumerian')setToolSignal(record,'amber','Sumerian glossary only · sentence translation unavailable');
      else if(translationTarget==='english')setToolSignal(record,'amber','English original available; typed translator has separate input/output choices');
      else setToolSignal(record,'amber','Supported phrases only · choose text to check');
    };
    signalForLanguage();
    const select=element('select');hud.attr(select,'aria-label','Translation language');
    for(const [value,name] of [['english','English'],['italian','Italian'],['latin','Latin'],['sumerian','Sumerian']]){const o=element('option',name);o.value=value;select.appendChild(o);}
    select.value=translationTarget;
    const autoLabel=element('label','Auto-translate supported replies');
    const auto=element('input');auto.type='checkbox';auto.checked=autoTranslate;auto.disabled=!['italian','latin'].includes(translationTarget);
    hud.attr(auto,'aria-label','Auto-translate supported replies');autoLabel.appendChild(auto);
    const fluentLabel=element('label','Use selected local model for broader Italian');
    const fluent=element('input');fluent.type='checkbox';fluent.checked=fluentItalian;fluent.disabled=!['italian','english'].includes(translationTarget);
    hud.attr(fluent,'aria-label','Use selected local model for broader Italian');fluentLabel.appendChild(fluent);
    const fluentNote=element('p','Optional English/Italian machine translation: enable an installed local Ollama model in Settings → Connectors, then check this box. Drafts are not independently verified; protected replies stay excluded. This choice resets on reload.');
    fluent.addEventListener('change',()=>{fluentItalian=['italian','english'].includes(select.value)&&fluent.checked;translationRevision++;clearAutomaticTranslation();
      setTranslationStatus(fluentItalian?'Broader English/Italian drafts enabled for this page only. Original text remains visible.':'Broader Italian drafts off. Only verified phrases are translated.');});
    const autoNote=element('p',translationStatusText);autoNote.setAttribute('role','status');translationStatus=autoNote;
    replyLanguageControls={select,auto,fluent};
    record.cleanup=()=>{if(translationStatus===autoNote)translationStatus=null;if(replyLanguageControls?.select===select)replyLanguageControls=null;};
    select.addEventListener('change',()=>{
      // Choosing a supported translation language is the automatic-preview
      // opt-in. English restores the source; unavailable Sumerian stays off.
      saveTranslationPreference(select.value,['italian','latin'].includes(select.value));
      signalForLanguage();
      auto.checked=autoTranslate;auto.disabled=!['italian','latin'].includes(translationTarget);fluent.checked=fluentItalian;fluent.disabled=!['italian','english'].includes(translationTarget);
      const id=currentTool?.id;
      if(id){
        if(translationTarget==='english'&&lastTranslationText){
          window.MochiDesktop?.toolResult(id,'Original English',lastTranslationText);
        }else{
          window.MochiDesktop?.toolResult(id,translationName(translationTarget),'Latest replies stay in the chat. Choose Translate latest reply to preview the current reply.');
        }
      }
    });
    auto.addEventListener('change',()=>saveTranslationPreference(select.value,auto.checked));
    toolBody.append(element('p','Optional offline translation of the most recent ordinary chat reply. English stays unchanged. Verified phrases are preferred; broader Italian is opt-in.'),select,autoLabel,fluentLabel,fluentNote,autoNote);
    const status=element('p','Choose a language; supported languages automatically translate new ordinary replies.');toolBody.appendChild(status);
    action('Translate latest reply',async()=>{
      const source=lastTranslationText,turn=turnNumber,target=select.value,revision=translationRevision;
      const useModel=fluentItalian&&target==='italian'&&lastTranslationModelAllowed,id=currentTool?.id;
      if(target==='english'&&source&&id){
        window.MochiDesktop?.toolResult(id,'Original English',source);
        status.textContent='Showing the original reply. No translation requested.';setToolSignal(record,'green','Original reply displayed · no translation needed');return;
      }
      if(!source||!id||source.length>(useModel?800:200)){status.textContent='No suitable short chat reply is available.';return;}
      if(!startToolJob()){hud.text(status,'Finish the current chat or tool request first.');return;}
      status.textContent=useModel?'Preparing Italian translation (may take up to a minute on this computer)…':'Checking local translation…';
      setToolSignal(record,'amber','Checking requested translation…');
      const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),useModel?65000:2000);
      try{const r=await post('/translate-display',translationBody(source,target,useModel),controller.signal);
        if(turn!==turnNumber||revision!==translationRevision||!status.isConnected||source!==lastTranslationText||select.value!==target)return;
        if(r.status==='meaning_preserved'&&typeof r.translation==='string'){
          window.MochiDesktop?.toolResult(id,'Offline translation · '+select.selectedOptions[0].textContent,r.translation+'\n\nOriginal English: '+source);
          status.textContent='Verified within the supported local phrases.';setToolSignal(record,'green','Verified local phrase returned');
        }else if(r.status==='unverified_local_model'&&typeof r.translation==='string'){
          window.MochiDesktop?.toolResult(id,'Italian · unverified local model draft',r.translation+'\n\nOriginal English: '+source);
          status.textContent='Machine translation, not independently verified. Review meaning and grammar.';setToolSignal(record,'amber','Unverified local model draft · review it');
        }else if(r.status==='lexical_reference'&&typeof r.lexical_reference==='string'){
          window.MochiDesktop?.toolResult(id,'Sumerian · lexical reference only',r.lexical_reference+'\n\nOriginal English: '+source);
          status.textContent='Glossary matches only, not a sentence translation.';setToolSignal(record,'amber','Attributed glossary result · no sentence translation');
        }else{status.textContent=useModel?'Italian translation unavailable. Check that an installed local model is selected. English remains unchanged.':'This reply is outside the verified translation coverage. The English remains unchanged.';setToolSignal(record,target==='sumerian'?'red':'amber',target==='sumerian'?'Sumerian sentence translation unavailable':'No supported translation for this reply');}
      }catch(e){if(status.isConnected&&revision===translationRevision){status.textContent='Translation unavailable. English remains unchanged.';setToolSignal(record,'red','Local translation request failed');}}finally{clearTimeout(timeout);finishToolJob();}
    });
    const typedSource=element('select'),typedTarget=element('select');
    typedSource.setAttribute('aria-label','Text source language');typedTarget.setAttribute('aria-label','Text target language');
    const sourceNames={it:'Italian',la:'Latin',sux:'Sumerian',en:'English'};
    const targetCodes={italian:'it',latin:'la',sumerian:'sux',english:'en'};
    for(const [value,name] of Object.entries(sourceNames)){const option=element('option',name);option.value=value;typedSource.appendChild(option);}
    for(const value of ['english','italian','latin','sumerian']){const option=element('option',translationName(value));option.value=value;typedTarget.appendChild(option);}
    typedSource.value='it';typedTarget.value='english';let typedRevision=0;
    const sourceLabel=element('label','From (input language)');sourceLabel.appendChild(typedSource);
    const targetLabel=element('label','To (output language)');targetLabel.appendChild(typedTarget);
    const typed=element('textarea');typed.maxLength=800;typed.rows=3;typed.autocomplete='off';
    hud.attr(typed,'aria-label','Text to translate');
    const typedLabel=element('label');const typedDirection=element('span');typedLabel.append(typedDirection,typed);
    const typedModelLabel=element('label','Use selected local model for typed English/Italian only');
    const typedModel=element('input');typedModel.type='checkbox';typedModel.setAttribute('aria-label','Use selected local model for typed English/Italian');typedModelLabel.appendChild(typedModel);
    const specialistLabel=element('label','Use installed offline Italian specialist (experimental draft)');
    const specialist=element('input');specialist.type='checkbox';hud.attr(specialist,'aria-label','Use installed offline Italian specialist (experimental draft)');specialistLabel.appendChild(specialist);
    const specialistNote=element('p','Specialist draft requires explicitly imported local Argos 1.0 models and optional CPU packages. No automatic download, Ollama or cloud fallback.');
    let specialistDirections={};specialistLabel.hidden=specialistNote.hidden=true;specialistLabel.style.display=specialistNote.style.display='none';
    function updateTextDirection(){
      const from=typedSource.value,to=typedTarget.value;
      typedDirection.textContent=sourceNames[from]+' → '+translationName(to);
      typed.placeholder=from==='it'?(to==='sumerian'?'acqua (single guide word)':'Ci siamo? Buon anno!'):from==='la'?(to==='sumerian'?'aqua (single guide word)':'Puella librum legit.'):from==='sux'?'lugal (single transliterated word)':to==='sumerian'?'bread (single English guide word)':'Enter English text…';
      const broader=from==='en'&&to==='italian'||from==='it'&&to==='english';
      typedModel.disabled=!broader;if(!broader)typedModel.checked=false;
      const specialistAvailable=broader&&specialistDirections[from+'-'+targetCodes[to]]===true;
      specialist.disabled=!specialistAvailable;
      specialistLabel.hidden=specialistNote.hidden=!specialistAvailable;
      specialistLabel.style.display=specialistNote.style.display=specialistAvailable?'':'none';
      if(!specialistAvailable)specialist.checked=false;
    }
    updateTextDirection();
    // Ordinary first launch does not expose an unusable experimental option.
    // This is a bounded local readiness check only, not an installer.
    fetch('/translation-specialist/status',{cache:'no-store'}).then(r=>r.ok?r.json():null).then(value=>{
      if(value&&specialist.isConnected){specialistDirections=value.directions||{};updateTextDirection();}
    }).catch(()=>{});
    function changeTypedDirection(){
      typedRevision++;updateTextDirection();setToolSignal(record,'amber','Typed direction selected · choose text to check');
      const id=currentTool?.id;if(id)window.MochiDesktop?.toolResult(id,sourceNames[typedSource.value]+' → '+translationName(typedTarget.value),'Enter supplied text below. Sumerian supports exact glossary words only.');
    }
    typedSource.addEventListener('change',changeTypedDirection);
    typedTarget.addEventListener('change',changeTypedDirection);
    typedModel.addEventListener('change',()=>{if(typedModel.checked)specialist.checked=false;typedRevision++;});
    specialist.addEventListener('change',()=>{if(specialist.checked)typedModel.checked=false;typedRevision++;});
    toolBody.append(element('p','Typed translator: choose any input and output language independently. Latin/Italian cross-translation uses only fully supported grammar; Sumerian is glossary-only.'),sourceLabel,targetLabel,typedLabel,typedModelLabel,specialistLabel,specialistNote);
    action('Translate text',async()=>{
      const target=typedTarget.value,from=typedSource.value,sourceRevision=typedRevision;
      const identity=from===targetCodes[target],source=identity?typed.value:typed.value.trim();
      const modern=from==='en'&&target==='italian'||from==='it'&&target==='english';
      const useModel=typedModel.checked&&modern,useSpecialist=specialist.checked&&modern;
      const id=currentTool?.id;
      if(!source.trim()||!id||source.length>(useModel||identity?800:200)){hud.text(status,'Enter suitable text to translate.');return;}
      if(!startToolJob()){hud.text(status,'Finish the current chat or tool request first.');return;}
      status.textContent='Translating supplied text…';setToolSignal(record,'amber','Checking requested translation…');
      const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),useModel||useSpecialist?65000:2000);
      try{
        const body=translationBody(source,target,useModel);if(from!=='en')body.source=from;if(useSpecialist)body.specialist=true;
        const r=await post('/translate-display',body,controller.signal);
        if(sourceRevision!==typedRevision||!status.isConnected||source!==(identity?typed.value:typed.value.trim())||typedTarget.value!==target||typedSource.value!==from)return;
        if(['meaning_preserved','unverified_local_model'].includes(r.status)&&typeof r.translation==='string'){
          const label=translationName(target)+(r.status==='meaning_preserved'?' · verified local preview':r.method==='experimental_argos_cpu'?' · experimental specialist draft':' · unverified local model draft');
          const note=Array.isArray(r.source_notes)&&r.source_notes.every(x=>typeof x==='string')?'\n\n'+r.source_notes.join('\n'):'';
          window.MochiDesktop?.toolResult(id,label,r.translation+note+'\n\nOriginal: '+source);
          status.textContent=r.status==='meaning_preserved'?'Verified within supported local phrases; context may affect idioms.':'Machine translation; review before relying on it.';
          setToolSignal(record,r.status==='meaning_preserved'?'green':'amber',r.status==='meaning_preserved'?'Verified local phrase returned':'Unverified local model draft · review it');
        }else if(r.status==='lexical_reference'&&typeof r.lexical_reference==='string'){
          window.MochiDesktop?.toolResult(id,sourceNames[from]+' → '+translationName(target)+' · lexical reference only',r.lexical_reference+'\n\nOriginal: '+source);
          status.textContent='Glossary matches only, not a sentence translation; context may change the reading.';setToolSignal(record,'amber','Attributed glossary result · no sentence translation');
        }else if(r.reason==='ambiguous_context'&&Array.isArray(r.alternatives)&&r.alternatives.every(x=>typeof x==='string')){
          window.MochiDesktop?.toolResult(id,'Possible readings · context required',r.alternatives.join('\n')+'\n\nOriginal: '+source);
          hud.text(status,'Multiple readings are possible. Supply context; no single translation was selected.');setToolSignal(record,'amber','Context required');
        }else if(r.reason==='specialist_unavailable'){
          window.MochiDesktop?.toolResult(id,'Italian specialist unavailable','Import the exact optional Argos 1.0 model and tested CPU packages first.\n\nOriginal: '+source);
          hud.text(status,'Specialist model unavailable; no other provider was called.');setToolSignal(record,'amber','Specialist unavailable');
        }else if(r.reason==='draft_mismatch'){
          window.MochiDesktop?.toolResult(id,'Local draft withheld','The draft changed explicit meaning markers.\n\nOriginal: '+source);
          hud.text(status,'Draft withheld because an explicit meaning check failed.');setToolSignal(record,'amber','Draft withheld · meaning mismatch');
        }else if(r.status==='original'&&typeof r.translation==='string'){
          window.MochiDesktop?.toolResult(id,'Original '+sourceNames[from],r.translation);
          status.textContent='Showing the original supplied text. No translation requested.';setToolSignal(record,'green','Original text displayed · no translation needed');
        }else{status.textContent='Translation unavailable for this text. Original remains unchanged.';setToolSignal(record,'amber','No supported translation for this text');}
      }catch(e){if(status.isConnected&&sourceRevision===typedRevision){status.textContent='Translation unavailable. Original remains unchanged.';setToolSignal(record,'red','Local translation request failed');}}
      finally{clearTimeout(timeout);finishToolJob();}
    });
    // Cuneiform is a script, not a sentence translator. The palette is
    // an explicit temporary draft: no chat, provider, or memory writes.
    const signBox=element('details'), signSummary=element('summary','Cuneiform sign palette');
    const signNote=element('p','Look up an exact sign, reading, glyph or Oracc ID. This script is shared by several languages; a sign is not a translation.');
    const signQuery=element('input');signQuery.type='text';signQuery.maxLength=64;signQuery.autocomplete='off';
    hud.attr(signQuery,'aria-label','Cuneiform sign query');
    const queryLabel=element('label','Cuneiform sign query');queryLabel.appendChild(signQuery);
    const findSign=element('button','Find sign');findSign.type='button';
    const signStatus=element('p','Enter a sign or reading, for example gu2.');signStatus.setAttribute('role','status');hud.attr(signStatus,'aria-label','Cuneiform lookup status');
    const fontStatus=element('p');fontStatus.setAttribute('role','status');hud.attr(fontStatus,'aria-label','Cuneiform font status');
    const signResults=element('div');hud.attr(signResults,'aria-label','Cuneiform matches');signResults.setAttribute('role','group');
    const signDraft=element('textarea');signDraft.rows=2;signDraft.readOnly=true;signDraft.autocomplete='off';
    signDraft.style.fontFamily='"Mochi Cuneiform", serif';signDraft.style.fontSize='1.6em';
    hud.attr(signDraft,'aria-label','Cuneiform draft');
    const draftLabel=element('label','Cuneiform draft');draftLabel.appendChild(signDraft);
    const selectDraft=element('button','Select draft for copying');selectDraft.type='button';selectDraft.disabled=true;
    const clearDraft=element('button','Clear cuneiform draft');clearDraft.type='button';clearDraft.disabled=true;
    signBox.append(signSummary,signNote,queryLabel,findSign,signStatus,fontStatus,signResults,draftLabel,selectDraft,clearDraft);toolBody.appendChild(signBox);
    let signRevision=0;
    function updateDraftButtons(){selectDraft.disabled=clearDraft.disabled=!signDraft.value;}
    function clearSignResults(){signRevision++;signResults.replaceChildren();hud.text(signStatus,'Enter a sign or reading, for example gu2.');}
    signQuery.addEventListener('input',clearSignResults);
    selectDraft.addEventListener('click',()=>{signDraft.focus();signDraft.select();});
    clearDraft.addEventListener('click',()=>{signDraft.value='';updateDraftButtons();});
    function loadSignFont(){
      if(!cuneiformFontPromise){
        cuneiformFontPromise=Promise.resolve().then(()=>new FontFace('Mochi Cuneiform','url(/cuneiform/font) format("opentype")').load()).then(font=>{document.fonts.add(font);return true;}).catch(()=>{cuneiformFontPromise=null;return false;});
      }
      return cuneiformFontPromise;
    }
    findSign.addEventListener('click',async()=>{
      const query=signQuery.value,revision=++signRevision;
      signResults.replaceChildren();
      if(!query.trim()){hud.text(signStatus,'Enter a sign or reading, for example gu2.');return;}
      if(!startToolJob()){hud.text(signStatus,'Finish the current chat or tool request first.');return;}
      hud.text(signStatus,'Checking the local sign list…');
      const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),3000);
      try{
        const r=await post('/cuneiform/sign',{query},controller.signal);
        if(!signStatus.isConnected||revision!==signRevision||signQuery.value!==query)return;
        if(r.status!=='sign_reference'||!Array.isArray(r.matches)||!r.matches.length){
          hud.text(signStatus,'No exact sign reference found. No reading was guessed.');setToolSignal(record,'amber','No exact sign reference found');return;
        }
        for(const match of r.matches){
          const row=element('div'),glyph=element('span');
          glyph.className='mochi-sign-glyph';glyph.style.fontFamily='"Mochi Cuneiform", serif';glyph.style.fontSize='1.8em';
          glyph.textContent=match.glyph;
          const label=element('p');label.textContent=match.name+' · '+match.id+' · '+match.unicode+' · '+match.readings.join(', ');
          const insert=element('button','Insert '+match.name);insert.type='button';
          insert.addEventListener('click',()=>{
            if(signDraft.value.length+match.glyph.length>800){hud.text(signStatus,'Draft limit reached. Copy or clear the draft first.');return;}
            signDraft.value+=match.glyph;updateDraftButtons();
          });
          row.append(glyph,label,insert);signResults.appendChild(row);
        }
        const citation=element('p','Source: Oracc Sign List (CC0).'), sourceRef=element('p');sourceRef.textContent=r.source;sourceRef.style.overflowWrap='anywhere';signResults.append(citation,sourceRef);
        hud.text(signStatus,r.match_route==='exact'?'Exact sign reference returned. Not a translation.':'Explicit spelling alias matched. Not a translation.');
        setToolSignal(record,'green','Exact local sign reference returned');
        const fontReady=await loadSignFont();
        if(signStatus.isConnected&&revision===signRevision)hud.text(fontStatus,fontReady?'Local cuneiform font loaded.':'Font unavailable; use the Unicode code points shown.');
      }catch(e){
        if(signStatus.isConnected&&revision===signRevision){hud.text(signStatus,'Local sign reference unavailable. No reading was guessed.');setToolSignal(record,'red','Local sign reference unavailable');}
      }finally{clearTimeout(timer);finishToolJob();}
    });
    // Passage mode requires explicit independent source and target choices.
    // It has no model checkbox and never auto-translates reference text.
    const passageBox=element('details'),passageSummary=element('summary','Passage translation');passageBox.className='mochi-passage-controls';
    const passage=element('textarea');passage.maxLength=2400;passage.rows=5;passage.autocomplete='off';
    hud.attr(passage,'aria-label','Passage excerpt');
    const passageNote=element('p','Choose the actual source and target, then paste a passage or select text from a reference. Up to 2400 characters and 24 units; offline rules only.');
    const passageSource=element('select'),passageTarget=element('select');
    hud.attr(passageSource,'aria-label','Passage source language');hud.attr(passageTarget,'aria-label','Passage target language');
    const passageSourceLabel=element('label','Passage source language'),passageTargetLabel=element('label','Passage target language');
    for(const [selector,label] of [[passageSource,'Choose source language'],[passageTarget,'Choose target language']]){
      const placeholder=element('option',label);placeholder.value='';selector.appendChild(placeholder);
    }
    for(const [value,name] of Object.entries(sourceNames)){const o=element('option',name);o.value=value;passageSource.appendChild(o);}
    for(const value of ['english','italian','latin','sumerian']){const o=element('option',translationName(value));o.value=value;passageTarget.appendChild(o);}
    passageSourceLabel.appendChild(passageSource);passageTargetLabel.appendChild(passageTarget);
    const passageStatus=element('p');passageStatus.setAttribute('role','status');hud.attr(passageStatus,'aria-label','Passage translation status');
    const runPassage=element('button','Translate passage');runPassage.type='button';
    passageBox.append(passageSummary,passageNote,passageSourceLabel,passageTargetLabel,passage,runPassage,passageStatus);toolBody.appendChild(passageBox);
    let passageRevision=0,passageShown=false;
    function invalidatePassage(){
      passageRevision++;
      if(passageShown){window.MochiDesktop?.toolResult(record.id,'Passage draft','Source or direction changed; translate the new draft explicitly.');passageShown=false;}
      hud.text(passageStatus,'Choose the source and target, then translate the passage.');
    }
    passageSource.addEventListener('change',invalidatePassage);passageTarget.addEventListener('change',invalidatePassage);passage.addEventListener('input',invalidatePassage);
    record.prefillPassage=text=>{
      passageBox.open=true;passage.value=text;passage.focus();
      hud.text(passageStatus,'Selected passage copied into this draft. Choose its actual source and target, then translate.');
      setToolSignal(record,'amber','Passage draft only · not sent');
    };
    runPassage.addEventListener('click',async()=>{
      const source=passage.value,from=passageSource.value,target=passageTarget.value,id=record.id,revision=passageRevision;
      if(!from||!target){hud.text(passageStatus,'Choose both passage languages first.');return;}
      if(!source.trim()||source.length>2400){hud.text(passageStatus,'Select a nonempty passage of at most 2400 characters.');return;}
      if(!startToolJob()){hud.text(passageStatus,'Finish the current chat or tool request first.');return;}
      setToolSignal(record,'amber','Checking requested translation…');hud.text(passageStatus,'Checking passage units locally…');
      const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),5000);
      try{
        const r=await post('/translate-passage',{text:source,source:from,target},controller.signal);
        if(!passageStatus.isConnected||revision!==passageRevision||source!==passage.value||from!==passageSource.value||target!==passageTarget.value)return;
        if(r.schema!=='mochi.passage-translation/1'||!Array.isArray(r.segments))throw Error('Passage result unavailable.');
        if(r.status==='withheld'){
          // Never echo sensitive material from the backend or into another
          // display node. The original remains only in the supplied draft.
          hud.text(passageStatus,'Protected passage withheld. Original remains unchanged.');
          setToolSignal(record,'amber','Passage withheld · no translation');
          window.MochiDesktop?.toolResult(id,'Passage withheld','Protected text was not translated or saved.');passageShown=true;
          return;
        }
        const rows=element('div');rows.className='mochi-passage-results';
        const note=element('p','Each unit is shown in source order. A verified unit does not establish the meaning of the whole passage.');rows.appendChild(note);
        for(const item of r.segments){
          const section=element('section');section.className='mochi-passage-unit';section.dataset.passageStatus=item.status;
          const heading=element('h3'),unitLabel=element('span','Unit');heading.append(unitLabel,document.createTextNode(' '+item.index+' · '),element('span',({meaning_preserved:'Verified local unit',original:'Original only',lexical_reference:'Lexical reference only',unavailable:'Unsupported unit'})[item.status]));section.appendChild(heading);
          const original=element('div');original.textContent=item.source;original.className='desktop-text';const originalLabel=element('strong','Original');section.append(originalLabel,original);
          if(item.status==='meaning_preserved'||item.status==='original'){
            if(item.status==='meaning_preserved'){const translated=element('div');translated.textContent=item.translation;section.append(element('strong','Local preview'),translated);}
          }else if(item.status==='lexical_reference'){
            const glossary=element('div');glossary.textContent=item.lexical_reference;section.append(element('strong','Glossary only · not a translation'),glossary);
          }else{
            section.append(element('p',item.reason||'No supported local translation for this unit.'));
            if(Array.isArray(item.alternatives)&&item.alternatives.length&&item.alternatives.every(x=>typeof x==='string')){
              const heading=element('strong','Possible readings · context required'),list=element('ul');
              for(const reading of item.alternatives.slice(0,12)){const li=element('li');li.textContent=reading;list.appendChild(li);}
              section.append(heading,list);
            }
          }
          rows.appendChild(section);
        }
        const c=r.counts||{};
        passageStatus.replaceChildren();
        for(const [label,count] of [['Verified units',c.meaning_preserved],['Lexical only',c.lexical_reference],['Unsupported',c.unavailable],['Original only',c.original]]){
          if(passageStatus.childNodes.length)passageStatus.appendChild(document.createTextNode(' · '));
          passageStatus.append(element('span',label),document.createTextNode(': '+(count||0)));
        }
        window.MochiDesktop?.toolView(id,'Passage preview · source retained',rows);passageShown=true;
        setToolSignal(record,r.status==='original'?'green':'amber',r.status==='original'?'Original text displayed · no translation needed':'Passage preview · review each unit');
      }catch(error){
        if(passageStatus.isConnected&&revision===passageRevision&&source===passage.value){
          hud.text(passageStatus,error.message||'Passage result unavailable. Original remains unchanged.');
          setToolSignal(record,'red','Local translation request failed');
        }
      }finally{clearTimeout(timer);finishToolJob();}
    });
  });
  window.MochiDesktop?.setPassageHandler(text=>{
    if(busy||recorder||micPending||typeof text!=='string'||!text.trim()||text.length>2400)return false;
    translationTool.click();
    if(currentTool?.label!=='Translation'||!currentTool.prefillPassage)return false;
    currentTool.prefillPassage(text);return true;
  });
  group('Readiness',record=>{
    const status=element('p','Checking local runtime…'),controlsParent=toolBody;controlsParent.appendChild(status);
    const rows=element('div');rows.className='mochi-capability-map';
    const extra=element('details'),extraSummary=element('summary','Other capability details');extra.appendChild(extraSummary);rows.appendChild(extra);
    const signals=new Map();
    // Keep the command runner, provider and most-used speech prerequisites
    // visible, with secondary routes grouped under an optional detail list.
    for(const [key,label,secondary] of [
      ['native_brain','Native brain readiness',false],['local_ollama','Local Ollama readiness',false],
      ['cloud_api','Cloud key readiness',false],['piper_en','Piper voice readiness',false],
      ['piper_it','Italian Piper voice readiness',false],['microphone','Microphone readiness',false],
      ['openvoice','OpenVoice readiness',true],['original_voice','Original synthesizer readiness',true],
      ['ollama_setup','Ollama setup readiness',true],['piper_setup','Piper setup readiness',true],
      ['translation','Translation readiness',true],['reference_library','Reference library readiness',true],
      ['dictionary','Dictionary readiness',true],['memory_tools','Memory tools readiness',true]
    ]){
      const item=element('p');item.className='mochi-tool-signal';item.setAttribute('role','status');hud.attr(item,'aria-label',label);
      if(secondary)extra.appendChild(item);else rows.insertBefore(item,extra);
      signals.set(key,{item,label});
    }
    function paint(row,entry){
      const {item,label}=row;
      const state=capabilitySignal(entry);
      item.dataset.signal=state;item.dataset.capabilityState=entry?.state||'unknown';
      const light=element('span');light.className='mochi-tool-light';light.dataset.signal=state;light.setAttribute('aria-hidden','true');
      item.replaceChildren(light);
      const heading=element('strong');hud.text(heading,label+' · '+capabilityLabel(entry));item.appendChild(heading);
      const detail=element('span');hud.text(detail,typeof entry?.reason==='string'?entry.reason:'Status not confirmed.');
      item.append(document.createElement('br'),detail);
      if(typeof entry?.action==='string'){
        const next=element('span');hud.text(next,'Next: '+entry.action);item.append(document.createElement('br'),next);
      }
    }
    let checking=false;
    const refresh=action('Refresh readiness',async()=>{
      if(checking)return;
      checking=true;refresh.disabled=true;setToolSignal(record,'amber','Checking local readiness…');
      hud.text(status,'Checking local command runner and capability map…');quit.remove();
      for(const row of signals.values())paint(row,{state:'unknown',reason:'Checking local readiness…'});
      window.MochiDesktop?.toolView(record.id,'Capability map',rows);
      const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),3000);
      let a=null;
      try{
        const r=await fetch('/capabilities',{cache:'no-store',signal:controller.signal}),value=await r.json();
        if(r.ok&&value.schema==='mochi.capabilities/1'&&value.capabilities&&typeof value.capabilities==='object')a=value;
      }catch(_){}finally{clearTimeout(timeout);}
      if(!status.isConnected)return;
      const caps=a?.capabilities||{},ready=caps.command_runner?.state==='ready';
      status.replaceChildren();
      const runner=element('span');hud.text(runner,caps.command_runner?.reason||'Local command runner unavailable');status.appendChild(runner);
      if(a){
        const mode=element('span');hud.text(mode,a.offline_locked?'Offline lock active.':'Configured launch mode.');status.append(document.createElement('br'),mode);
        if(!a.background_shutdown_available){
          const foreground=element('span');hud.text(foreground,'Foreground runtime: close its launcher or press Ctrl+C there.');status.append(document.createElement('br'),foreground);
        }
      }
      setToolSignal(record,ready?'green':'red',ready?'Command runner responded · capability details below':'Local command runner unavailable');
      for(const [key,row] of signals)paint(row,caps[key]);
      if(a?.background_shutdown_available)controlsParent.appendChild(quit);checking=false;refresh.disabled=false;
    });
    const quit=action('Quit Mochi',async()=>{
      if(busy||recorder||micPending){status.textContent='Finish the current chat or recording before quitting.';return;}
      if(!window.confirm('Quit the local Mochi background process? Saved memories and files are retained.'))return;
      if(!startToolJob())return;hush();
      try{await post('/runtime/quit',{confirm:'quit_mochi',session_id:session});status.textContent='Mochi is stopping. You can close this page and launch her again.';setToolSignal(record,'amber','Runtime stopping');}
      catch(error){status.textContent='Could not quit: '+error.message;setToolSignal(record,'red','Quit request failed');}finally{finishToolJob();}
    });
    quit.remove();
    if(connectorSettings?.installPiper)action('Install Piper voice',()=>{void connectorSettings.installPiper(message=>{if(status.isConnected){status.textContent=message;setToolSignal(record,'amber','Voice setup · read status below');}});});
    if(connectorSettings?.installPiper)action('Install Italian Piper voice',()=>{void connectorSettings.installPiper(message=>{if(status.isConnected){status.textContent=message;setToolSignal(record,'amber','Italian voice setup · read status below');}},'it');});
    refresh.click();
  });
  function addButton(label, title, parent, onClick) {
    const button = document.createElement('button');
    button.type = 'button';
    hud.text(button,label);
    hud.attr(button,'title',title);
    hud.attr(button,'aria-label',title);
    button.addEventListener('click', () => onClick(button));
    parent.appendChild(button);
    return button;
  }
  const voiceControls=element('div');
  const readLabel = () => 'Read aloud: ' + (aloud ? 'on' : 'off');
  const aloudButton = addButton(readLabel(), 'Read her replies aloud', voiceControls, (button) => {
    aloud = !aloud;
    try { localStorage.setItem('mochi_aloud', aloud ? 'on' : 'off'); } catch (e) {}
    if (!aloud) hush();
    hud.text(button,readLabel());
    button.setAttribute('aria-pressed', String(aloud));
  });
  aloudButton.setAttribute('aria-pressed', String(aloud));
  let voiceSignal=['amber','Checking local speech setup…'];
  MochiSpeech.controls(voiceControls, speech, () => !busy && !recorder && !micPending, {expanded:true,onStatus:(level,message)=>{
    voiceSignal=[level,message];if(currentTool?.label==='Voice settings')setToolSignal(currentTool,...voiceSignal);
  }});
  group('Voice settings',record=>{
    toolBody.appendChild(voiceControls);hud.refresh(voiceControls);setToolSignal(record,...voiceSignal);
    const italianStatus=element('p','Checking optional Italian Piper voice…');toolBody.appendChild(italianStatus);
    void fetch('/voice/status',{cache:'no-store'}).then(r=>r.json()).then(value=>{
      if(italianStatus.isConnected)hud.text(italianStatus,value.piper_italian_ready?'Italian Paola voice files present · used only for Italian replies.':'Italian Paola voice not installed. No English voice substitutes for it; Latin and Sumerian speech are unsupported.');
    }).catch(()=>{if(italianStatus.isConnected)hud.text(italianStatus,'Italian voice status unavailable.');});
    if(connectorSettings?.installPiper)action('Install Italian Piper voice',()=>{void connectorSettings.installPiper(message=>{if(italianStatus.isConnected)italianStatus.textContent=message;},'it');});
  });
  async function clearConversation(){
    if (busy||recorder||micPending){if(currentTool)hud.text(currentTool.status,'Finish the current chat or recording first.');return;}
    busy = true;
    hush();
    let failure = null;
    if (session) {
      try { await post('/chat', {prompt: 'forget our conversation', session_id: session}); }
      catch (e) { failure = e; }
    }
    pendingConflict = null;toolConflict=null;
    lastTranslationText = null;lastTranslationModelAllowed=false;
    ++turnNumber;
    log.textContent = '';
    if(!failure)window.MochiDesktop?.clear(true);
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
  }
  group('Clear',record=>{setToolSignal(record,'amber','No deletion requested · use Clear chat explicitly');toolBody.appendChild(element('p','Clear the chat and request deletion of this conversation. Saved personal notes are separate.'));addButton('Clear chat','Clear the screen and forget this conversation',toolBody,clearConversation);});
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
