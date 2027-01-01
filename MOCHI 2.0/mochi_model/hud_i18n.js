// A local, display-only HUD preference. No model calls or automatic DOM translation.
(() => {
  const key='mochi_hud_language';
  let language='en';
  try { if(localStorage.getItem(key)==='it')language='it'; } catch (_) {}
  const italian=Object.freeze({
  "Settings": "Impostazioni",
  "Install Italian Piper voice": "Installa la voce italiana di Piper",
  "Checking optional Italian Piper voice…": "Controllo della voce italiana opzionale di Piper…",
  "Italian Paola voice files present · used only for Italian replies.": "File della voce italiana Paola presenti · usati solo per le risposte in italiano.",
  "Italian Paola voice not installed. No English voice substitutes for it; Latin and Sumerian speech are unsupported.": "La voce italiana Paola non è installata. Non viene sostituita da una voce inglese; la sintesi vocale in latino e sumero non è supportata.",
  "Italian voice status unavailable.": "Stato della voce italiana non disponibile.",
  "Text source language": "Lingua del testo di origine",
  "Text target language": "Lingua di destinazione",
  "From (input language)": "Da (lingua di origine)",
  "To (output language)": "A (lingua di destinazione)",
  "Use selected local model for typed English/Italian only": "Usa il modello locale selezionato solo per il testo inglese/italiano",
  "Use selected local model for typed English/Italian": "Usa il modello locale selezionato per il testo inglese/italiano",
  "Typed translator: choose any input and output language independently. Latin/Italian cross-translation uses only fully supported grammar; Sumerian is glossary-only.": "Traduttore di testo: scegli indipendentemente la lingua di origine e di destinazione. Tra latino e italiano si usa solo la grammatica supportata; il sumero è solo un glossario.",
  "Enter suitable text to translate.": "Inserisci il testo da tradurre.",
  "Interface language": "Lingua dell’interfaccia",
  "Changes labels and controls only. Chat, reference text, commands and some status details stay unchanged.": "Cambia solo etichette e controlli. Chat, testi di riferimento, comandi e alcuni dettagli di stato restano invariati.",
  "Appearance": "Aspetto",
  "Weather": "Meteo",
  "Connectors": "Connessioni",
  "Personality": "Personalità",
  "Live motion": "Movimento animato",
  "Show body map": "Mostra mappa del corpo",
  "Waterfall": "Cascata",
  "Breeze": "Brezza",
  "Snowfall": "Nevicata",
  "Amount": "Quantità",
  "Fall speed": "Velocità di caduta",
  "Swing / wind": "Oscillazione / vento",
  "Petal size": "Dimensione dei petali",
  "Sakura": "Fiori di ciliegio",
  "Outfit": "Abbigliamento",
  "Original": "Originale",
  "Cozy": "Comodo",
  "Elegant": "Elegante",
  "· here with you": "· qui con te",
  "Message Mochi": "Scrivi a Mochi",
  "Say something to Mochi…": "Scrivi qualcosa a Mochi…",
  "Send": "Invia",
  "Open MOCHI through its local launcher to enable chat.": "Apri MOCHI dal programma di avvio locale per attivare la chat.",
  "Tap different parts of Mochi to discover her reactions · use the chat below": "Tocca varie parti di Mochi per scoprire le sue reazioni · usa la chat qui sotto",
  "MOCHI controls": "Controlli di MOCHI",
  "MOCHI tools and voice": "Strumenti e voce di MOCHI",
  "Local tools and voice · Green: local response or checked readiness. Amber: not checked, working or limited. Red: unavailable.": "Strumenti e voce locali · Verde: risposta locale o disponibilità verificata. Giallo: non verificato, in corso o limitato. Rosso: non disponibile.",
  "Tools & voice": "Strumenti e voce",
  "Gaming": "Giochi",
  "Gaming interface": "Interfaccia giochi",
  "Not connected": "Non connesso",
  "Reserved for your future game and MOCHI bot adapter. No game control is installed, enabled, or authorized.": "Riservato al tuo futuro gioco e all’adattatore del bot MOCHI. Nessun controllo di gioco è installato, abilitato o autorizzato.",
  "Help": "Aiuto",
  "Notes": "Note",
  "Review": "Revisione",
  "Skills": "Competenze",
  "Handoff": "Passaggio di consegne",
  "Objectives": "Obiettivi",
  "Rehabilitation Lab": "Laboratorio di riabilitazione",
  "Workspace": "Area di lavoro",
  "Brain": "Cervello",
  "Dictionary": "Dizionario",
  "Academy": "Accademia",
  "Convert": "Converti",
  "Memory Compiler": "Compilatore della memoria",
  "Translation": "Traduzione",
  "Readiness": "Disponibilità",
  "Voice settings": "Impostazioni vocali",
  "Clear": "Cancella",
  "Find supported commands and how to use the tools.": "Trova i comandi supportati e scopri come usare gli strumenti.",
  "Save notes you choose and view remembered personal details.": "Salva le note che scegli e visualizza i dettagli personali ricordati.",
  "Inspect pending proposals; approval records your choice, not permission to execute.": "Esamina le proposte in attesa; l’approvazione registra la tua scelta, non il permesso di eseguire.",
  "View approved repeatable procedures. New skills are proposed through chat, then approved in Review.": "Visualizza le procedure ripetibili approvate. Le nuove competenze vengono proposte in chat e poi approvate in Revisione.",
  "Summarize current work so you can resume later.": "Riassumi il lavoro in corso per riprenderlo in seguito.",
  "Review proposed objectives and decide which to accept.": "Esamina gli obiettivi proposti e decidi quali accettare.",
  "Inspect agent recovery cases, run a self-check, or submit an explicit recovery command.": "Esamina i casi di recupero degli agenti, avvia un’autodiagnosi o invia un comando esplicito di recupero.",
  "Read local drafts and journal entries; nothing is submitted automatically.": "Leggi bozze locali e voci del diario; nulla viene inviato automaticamente.",
  "Look up English words in the local dictionary.": "Cerca parole inglesi nel dizionario locale.",
  "Read and search the local library and enabled reference packs.": "Leggi e cerca nella biblioteca locale e nei pacchetti di riferimenti abilitati.",
  "Calculate supported unit and ingredient conversions locally.": "Calcola localmente le conversioni supportate di unità e ingredienti.",
  "Inspect how saved memories are grouped, tracked and reviewed.": "Esamina come i ricordi salvati vengono raggruppati, monitorati e revisionati.",
  "Translate supported phrases without replacing the original; broader drafts need a selected local model.": "Traduci le frasi supportate senza sostituire l’originale; per traduzioni più ampie serve un modello locale selezionato.",
  "Refresh runtime and voice checks; command tools use the same local runner.": "Aggiorna i controlli di disponibilità del sistema e della voce; gli strumenti usano lo stesso sistema locale.",
  "Choose a local speech engine, tune the voice, and preview it.": "Scegli un motore vocale locale, regola la voce e ascolta un’anteprima.",
  "Clear this conversation; saved personal notes remain separate.": "Cancella questa conversazione; le note personali salvate restano separate.",
  "Tool controls": "Controlli dello strumento",
  "Choose a control; results appear in the mini desktop.": "Scegli un controllo; i risultati appaiono nella mini scrivania.",
  "Ready.": "Pronto.",
  "Not checked": "Non verificato",
  "Not checked in this view": "Non verificato in questa vista",
  "Not checked · choose a control": "Non verificato · scegli un controllo",
  "Finish the current tool request first.": "Completa prima la richiesta in corso.",
  "Resolve or cancel the memory choice before leaving this tool.": "Risolvi o annulla la scelta sul ricordo prima di uscire dallo strumento.",
  "Choose a tool, or just talk to Mochi.": "Scegli uno strumento o parla semplicemente con Mochi.",
  "Show command reference": "Mostra la guida ai comandi",
  "Note to remember": "Nota da ricordare",
  "Remember": "Ricorda",
  "Show remembered notes": "Mostra le note ricordate",
  "If the list is empty, tell Mochi: Skill: name: step; step. Then check Review to approve it.": "Se l’elenco è vuoto, scrivi a Mochi: Skill: name: step; step. Poi apri Revisione per approvarla.",
  "Run self-check": "Avvia autodiagnosi",
  "Open lab guide": "Apri la guida del laboratorio",
  "Lab command to review or submit": "Comando del laboratorio da esaminare o inviare",
  "Submit entered lab command": "Invia il comando inserito",
  "List drafts": "Elenca bozze",
  "List journal": "Elenca diario",
  "Draft name": "Nome della bozza",
  "Read draft": "Leggi bozza",
  "Workspace guide": "Guida all’area di lavoro",
  "Brain status": "Stato del cervello",
  "Brain help": "Guida al cervello",
  "Word or term": "Parola o termine",
  "Look up": "Cerca",
  "Dictionary help": "Guida al dizionario",
  "Conversion": "Conversione",
  "Calculate": "Calcola",
  "Conversion help": "Guida alle conversioni",
  "Local library reference": "Riferimento della biblioteca locale",
  "Loading verified local catalog…": "Caricamento del catalogo locale verificato…",
  "Reader page or chapter": "Pagina o capitolo",
  "Find a topic or passage": "Cerca un argomento o un passaggio",
  "Open selected": "Apri il riferimento selezionato",
  "Recall selected in chat": "Richiama il riferimento in chat",
  "Find or study": "Cerca o studia",
  "Next part / page": "Parte / pagina successiva",
  "Enable selected bundled pack": "Abilita il pacchetto selezionato",
  "Show reference catalog": "Mostra il catalogo dei riferimenti",
  "Memory lifecycle": "Ciclo di vita della memoria",
  "Review candidates": "Esamina i candidati",
  "Compiler overview": "Panoramica del compilatore",
  "Translation language": "Lingua di traduzione",
  "English": "Inglese",
  "Italian": "Italiano",
  "Latin": "Latino",
  "Sumerian": "Sumero",
  "Auto-translate supported replies": "Traduci automaticamente le risposte supportate",
  "Use selected local model for broader Italian": "Usa il modello locale selezionato per traduzioni in italiano più ampie",
  "Optional English/Italian machine translation: enable an installed local Ollama model in Settings → Connectors, then check this box. Drafts are not independently verified; protected replies stay excluded. This choice resets on reload.": "Traduzione automatica inglese/italiano facoltativa: abilita un modello Ollama locale installato in Impostazioni → Connessioni e seleziona questa casella. Le bozze non hanno verifica indipendente; le risposte protette restano escluse. La scelta si azzera al ricaricamento.",
  "Optional offline translation of the most recent ordinary chat reply. English stays unchanged. Verified phrases are preferred; broader Italian is opt-in.": "Traduzione offline facoltativa dell’ultima risposta ordinaria della chat. L’inglese resta invariato. Si preferiscono le frasi verificate; l’italiano più ampio è facoltativo.",
  "Choose a language; supported languages automatically translate new ordinary replies.": "Scegli una lingua; le lingue supportate traducono automaticamente le nuove risposte ordinarie.",
  "Translate latest reply": "Traduci l’ultima risposta",
  "Text to translate": "Testo da tradurre",
  "Translate text": "Traduci testo",
  "Enter English text…": "Inserisci testo inglese…",
  "Checking local runtime…": "Verifica del sistema locale…",
  "Piper voice readiness": "Disponibilità della voce Piper",
  "Refresh readiness": "Aggiorna disponibilità",
  "Quit Mochi": "Chiudi Mochi",
  "Install Piper voice": "Installa la voce Piper",
  "Read aloud: on": "Lettura ad alta voce: attiva",
  "Read aloud: off": "Lettura ad alta voce: disattivata",
  "Read her replies aloud": "Leggi ad alta voce le sue risposte",
  "Clear chat": "Cancella chat",
  "Clear the chat and request deletion of this conversation. Saved personal notes are separate.": "Cancella la chat e richiedi l’eliminazione di questa conversazione. Le note personali salvate sono separate.",
  "Clear the screen and forget this conversation": "Cancella lo schermo e dimentica questa conversazione",
  "Add or drop a document into chat": "Aggiungi o trascina un documento nella chat",
  "Talk to her": "Parla con lei",
  "Decorative local weather effects only. This tab does not request live weather, location, or network access.": "Solo effetti meteorologici decorativi locali. Questa scheda non richiede meteo in tempo reale, posizione o accesso alla rete.",
  "Local time zone": "Fuso orario locale",
  "Reading the local computer clock…": "Lettura dell’orologio locale…",
  "Save time zone": "Salva fuso orario",
  "Use system for your computer clock (recommended), an installed IANA zone, or UTC-05:00. Recall on yesterday / Recall on 2026-12-29: topic.": "Usa system per l’orologio del computer (consigliato), un fuso IANA installato o UTC-05:00. Esempi di comandi: Recall on yesterday / Recall on 2026-12-29: topic.",
  "Animation preview": "Anteprima animazione",
  "Existing motion or expression": "Movimento o espressione esistente",
  "Body poses": "Pose del corpo",
  "Emotional expressions": "Espressioni emotive",
  "Preview motion": "Anteprima movimento",
  "Return to resting": "Torna al riposo",
  "Visual preview only; the existing animation returns to resting.": "Solo anteprima visiva; l’animazione torna a riposo.",
  "Connection indicators": "Indicatori di connessione",
  "Connector settings not yet checked.": "Impostazioni delle connessioni non ancora verificate.",
  "Native runtime": "Sistema nativo",
  "Local Ollama": "Ollama locale",
  "Cloud key": "Chiave cloud",
  "not checked": "non verificato",
  "MOCHI’s native model works without any key. Local Ollama is optional; cloud consultations always require a separate preview and send code.": "Il modello nativo di MOCHI funziona senza chiavi. Ollama locale è facoltativo; le consultazioni cloud richiedono sempre un’anteprima separata e un codice di invio.",
  "Installed Ollama model": "Modello Ollama installato",
  "e.g. qwen3.5:4b": "ad es. qwen3.5:4b",
  "Use local Ollama": "Usa Ollama locale",
  "Use native brain": "Usa il cervello nativo",
  "Install Ollama": "Installa Ollama",
  "Check local connection": "Verifica connessione locale",
  "Ollama cloud API key": "Chiave API cloud di Ollama",
  "Session-only, never in chat": "Solo per la sessione, mai in chat",
  "Enable cloud API key": "Abilita chiave API cloud",
  "Disable cloud API key": "Disabilita chiave API cloud",
  "Cloud key availability will be checked against the local runtime.": "La disponibilità della chiave cloud sarà verificata con il sistema locale.",
  "Key is kept only in the local server process, cleared on disable or restart. Blank uses OLLAMA_API_KEY if configured locally. Setting a key sends nothing to Ollama.": "La chiave resta solo nel processo del server locale e viene rimossa alla disabilitazione o al riavvio. Se il campo è vuoto, viene usata OLLAMA_API_KEY se configurata localmente. Impostare una chiave non invia nulla a Ollama.",
  "For a cloud question: Brain cloud prepare MODEL: your question. Review the exact destination and question, then use the single-use send code. Direct cloud calls use https://ollama.com.": "Per una domanda al cloud usa il comando Brain cloud prepare MODEL: your question. Verifica la destinazione e la domanda esatte, quindi usa il codice di invio monouso. Le chiamate cloud dirette usano https://ollama.com.",
  "Refresh connector status": "Aggiorna stato delle connessioni",
  "Choose installation platform": "Scegli piattaforma di installazione",
  "Ollama installation platform": "Piattaforma di installazione di Ollama",
  "Enable optional cloud-key controls in the new session (off by default)": "Abilita i controlli facoltativi della chiave cloud nella nuova sessione (disattivati di default)",
  "Allow optional cloud-key controls after setup": "Consenti controlli facoltativi della chiave cloud dopo l’installazione",
  "The new session defaults to local-only; selecting cloud controls permits configuration, not automatic cloud use. Any real cloud consultation still needs its own preview and send code.": "La nuova sessione è per impostazione predefinita solo locale; selezionare i controlli cloud consente la configurazione, non l’uso automatico del cloud. Ogni vera consultazione cloud richiede comunque la propria anteprima e il codice di invio.",
  "Official Ollama download / manual instructions": "Download ufficiale di Ollama / istruzioni manuali",
  "Proceed with installation": "Procedi con l’installazione",
  "Cancel": "Annulla",
  "Open ready MOCHI": "Apri MOCHI pronto",
  "No mind should have to become smaller to belong.": "Nessuna mente dovrebbe doversi rimpicciolire per sentirsi parte di qualcosa.",
  "Stable temperament, not current emotions or a morality score. Values guide style and temporary cues; they do not grant permissions or change evidence standards.": "Temperamento stabile, non emozioni attuali né punteggio morale. I valori guidano lo stile e i segnali temporanei; non concedono permessi né cambiano i criteri di prova.",
  "Loading temperament…": "Caricamento del temperamento…",
  "Save temperament": "Salva temperamento",
  "Restore proposed defaults": "Ripristina valori predefiniti proposti",
  "Personality baseline": "Profilo di personalità",
  "Emotional response parameters": "Parametri della risposta emotiva",
  "Mochi mini desktop": "Mini scrivania di Mochi",
  "Mini desktop": "Mini scrivania",
  "Close": "Chiudi",
  "Close mini desktop": "Chiudi mini scrivania",
  "Tool results and displayed material": "Risultati degli strumenti e materiale mostrato",
  "Displayed material": "Materiale mostrato",
  "Automatic translation preview": "Anteprima di traduzione automatica",
  "Translation preview": "Anteprima traduzione",
  "Enlarged local image": "Immagine locale ingrandita",
  "Enlarged shared image": "Immagine condivisa ingrandita",
  "Close image": "Chiudi immagine",
  "Close tool": "Chiudi strumento",
  "Tool results": "Risultati degli strumenti",
  "Choose a control above. Results stay here, not in your chat.": "Scegli un controllo qui sopra. I risultati restano qui, non nella chat.",
  "Copy": "Copia",
  "Copied": "Copiato",
  "Select text to copy": "Seleziona il testo da copiare",
  "A local reference only. No page was fetched or learned.": "Solo riferimento locale. Nessuna pagina è stata scaricata o appresa.",
  "Open in browser (optional)": "Apri nel browser (facoltativo)",
  "Enlarge image": "Ingrandisci immagine",
  "Local display only; Mochi has not analyzed the pixels.": "Visualizzazione solo locale; Mochi non ha analizzato i pixel.",
  "Voice preview": "Anteprima vocale",
  "Stop speaking": "Interrompi la voce",
  "Speech engine": "Motore vocale",
  "Speech engine:": "Motore vocale:",
  "Original synthesizer (offline alternate)": "Sintetizzatore originale (alternativa offline)",
  "OpenVoice V2 (local conversion alternate)": "OpenVoice V2 (alternativa di conversione locale)",
  "Vowel practice preview": "Anteprima esercizio vocali",
  "Vowels in sentences": "Vocali nelle frasi",
  "Restore approved clear voice": "Ripristina la voce chiara approvata",
  "Reference strength": "Intensità del riferimento",
  "Conversion noise": "Rumore di conversione",
  "Rate": "Velocità",
  "Pitch": "Tono",
  "Warmth": "Calore",
  "Breath": "Respiro",
  "Clarity": "Chiarezza",
  "Reset voice identity": "Reimposta identità vocale",
  "Use original oscillator": "Usa oscillatore originale",
  "Load voice profile": "Carica profilo vocale",
  "Save voice profile": "Salva profilo vocale",
  "Voice profile file": "File del profilo vocale",
  "Working locally…": "Elaborazione locale…",
  "Ready. You can continue chatting.": "Pronto. Puoi continuare a chattare.",
  "Skill list loaded below. Refresh to check for changes.": "Elenco delle competenze caricato sotto. Aggiorna per verificare i cambiamenti.",
  "Tool request failed. Nothing was automatically retried.": "Richiesta dello strumento non riuscita. Nessun tentativo automatico.",
  "Checking local catalog…": "Verifica del catalogo locale…",
  "Local catalog returned · references verified when opened": "Catalogo locale ricevuto · riferimenti verificati all’apertura",
  "No local references listed": "Nessun riferimento locale elencato",
  "Local catalog unavailable": "Catalogo locale non disponibile",
  "Checking local readiness…": "Verifica della disponibilità locale…",
  "Checking Piper installation…": "Verifica dell’installazione di Piper…",
  "Command runner responded · voice check shown below": "Sistema dei comandi ha risposto · verifica vocale qui sotto",
  "Local command runner unavailable": "Sistema locale dei comandi non disponibile",
  "Piper installed locally · preview to verify speech": "Piper installato localmente · anteprima per verificare la voce",
  "Piper not set up": "Piper non configurato",
  "Piper status unavailable": "Stato di Piper non disponibile",
  "Runtime stopping": "Sistema in arresto",
  "Quit request failed": "Richiesta di chiusura non riuscita",
  "Voice setup · read status below": "Configurazione vocale · leggi lo stato sotto",
  "Checking local speech setup…": "Verifica della configurazione vocale locale…",
  "Checking local speech files…": "Verifica dei file vocali locali…",
  "Selected voice installed · preview to check audio": "Voce selezionata installata · anteprima per verificare l’audio",
  "Selected voice not installed": "Voce selezionata non installata",
  "Built-in synthesizer selected · preview to check audio": "Sintetizzatore integrato selezionato · anteprima per verificare l’audio",
  "Voice installation status unavailable": "Stato dell’installazione vocale non disponibile",
  "No deletion requested · use Clear chat explicitly": "Nessuna eliminazione richiesta · usa esplicitamente Cancella chat",
  "Checking requested translation…": "Verifica della traduzione richiesta…",
  "Verified local phrase returned": "Frase locale verificata ricevuta",
  "Unverified local model draft · review it": "Bozza del modello locale non verificata · esaminala",
  "Sumerian sentence translation unavailable": "Traduzione di frasi in sumero non disponibile",
  "English original available; Italian input translation not checked": "Originale inglese disponibile; traduzione dell’input italiano non verificata",
  "Supported phrases only · choose text to check": "Solo frasi supportate · scegli testo da verificare",
  "Local translation request failed": "Richiesta di traduzione locale non riuscita",
  "Original reply displayed · no translation needed": "Risposta originale mostrata · traduzione non necessaria",
  "No supported translation for this reply": "Nessuna traduzione supportata per questa risposta",
  "No supported translation for this text": "Nessuna traduzione supportata per questo testo",
  "Local runner replied": "Sistema locale ha risposto",
  "Local runner replied · display limit exceeded": "Sistema locale ha risposto · limite di visualizzazione superato",
  "Checking local command runner and voice…": "Verifica del sistema locale dei comandi e della voce…",
  "Finish the current chat or recording first.": "Completa prima la chat o la registrazione in corso.",
  "The selected reference command is in chat. Press Send or Enter to read it.": "Il comando del riferimento selezionato è nella chat. Premi Invia o Invio per leggerlo.",
  "Left cat ear": "Orecchio sinistro",
  "left cat ear": "orecchio sinistro",
  "right cat ear": "orecchio destro",
  "forehead and fringe": "fronte e frangia",
  "left eye": "occhio sinistro",
  "right eye": "occhio destro",
  "left cheek": "guancia sinistra",
  "right cheek": "guancia destra",
  "mouth": "bocca",
  "hair rose": "rosa tra i capelli",
  "neck": "collo",
  "left shoulder": "spalla sinistra",
  "right shoulder": "spalla destra",
  "upper chest": "parte superiore del petto",
  "dress bow": "fiocco del vestito",
  "left hand and glove": "mano e guanto sinistri",
  "right hand and glove": "mano e guanto destri",
  "left waist": "lato sinistro della vita",
  "right waist": "lato destro della vita",
  "left skirt": "lato sinistro della gonna",
  "right skirt": "lato destro della gonna",
  "skirt hem": "orlo della gonna",
  "Mochi transparent body map": "Mappa trasparente del corpo di Mochi",
  "Rehabilitation Lab actions": "Azioni del laboratorio di riabilitazione",
  "Choose which memory is current": "Scegli quale ricordo è attuale",
  "Changes controls and the language of ordinary reply previews. Original replies stay available; translation and voice depend on installed and supported resources. Commands, reference text and some status details remain unchanged.": "Cambia i controlli e la lingua delle anteprime delle risposte ordinarie. Le risposte originali restano disponibili; traduzione e voce dipendono dalle risorse installate e supportate. Comandi, testi di riferimento e alcuni dettagli di stato restano invariati.",
  "Setup closes this MOCHI session, prepares the fixed local Qwen2.5 0.5B starter (about 398 MB), checks a small local inference, and opens the new interface. The Windows Ollama package itself needs at least about 4 GB of disk space. Existing native chat and memories remain available; no paid subscription or cloud key is required.": "L’installazione chiude questa sessione di MOCHI, prepara il modello locale iniziale Qwen2.5 0.5B (circa 398 MB), verifica una piccola inferenza locale e apre la nuova interfaccia. Il pacchetto Ollama per Windows richiede almeno circa 4 GB di spazio. La chat nativa e i ricordi esistenti restano disponibili; non servono abbonamenti a pagamento né chiavi cloud.",
  "Android 16 has no official Ollama installer supported here. No command will run.": "Qui non è supportato un programma di installazione ufficiale di Ollama per Android 16. Non verrà eseguito alcun comando.",
  "This foreground session is explicitly offline locked. Close it and run MOCHI.bat --setup-ollama (Windows), or the prepared Python bootstrap --setup-ollama command, in a fresh terminal.": "Questa sessione in primo piano è bloccata esplicitamente in modalità offline. Chiudila ed esegui MOCHI.bat --setup-ollama (Windows), o il comando Python bootstrap --setup-ollama predisposto, in un nuovo terminale.",
  "Install Ollama manually using its official download first. Once installed, this tool can prepare the local starter model.": "Installa prima Ollama manualmente tramite il download ufficiale. Una volta installato, questo strumento può preparare il modello locale iniziale.",
  "Setup readiness was not confirmed. Check the setup console for errors, or reopen the normal MOCHI shortcut for native chat.": "La disponibilità dopo l’installazione non è stata confermata. Verifica eventuali errori nella console di installazione oppure riapri il normale collegamento di MOCHI per la chat nativa.",
  "Starting a separate Ollama installer. The current session will close only if the installer launches.": "Avvio di un programma di installazione separato per Ollama. La sessione corrente si chiuderà solo se il programma si avvia.",
  "Installing Ollama in a separate process. Review installer prompts and wait for the new interface. If setup fails, reopen the normal MOCHI shortcut for native chat.": "Installazione di Ollama in un processo separato. Leggi i messaggi del programma di installazione e attendi la nuova interfaccia. Se l’installazione non riesce, riapri il normale collegamento di MOCHI per la chat nativa.",
  "Finish the current chat or tool request first.": "Completa prima la chat o la richiesta dello strumento.",
  "Use whole numbers from 0 to 100.": "Usa numeri interi da 0 a 100.",
  "Saved locally.": "Salvato localmente.",
  "Owner-proposed starting values.": "Valori iniziali proposti dal proprietario.",
  "Invalid saved profile; showing proposed defaults.": "Profilo salvato non valido; visualizzazione dei valori predefiniti proposti.",
  "Yes": "Sì",
  "No": "No",
  "Yes — keep the previous memory": "Sì — conserva il ricordo precedente",
  "No — update to the other wording": "No — aggiorna con l’altra formulazione",
  "Cancel this memory decision": "Annulla questa decisione sul ricordo",
  "Working": "In corso",
  "waiting for the local runner": "in attesa del sistema locale",
  "read the result": "leggi il risultato",
  "see the error below": "vedi l’errore qui sotto",
  "Waiting for your memory choice": "In attesa della tua scelta sul ricordo",
  "Local request failed": "Richiesta locale non riuscita",
  "Bundled dictionary missing or damaged": "Dizionario incluso mancante o danneggiato",
  "Local reference could not be opened": "Impossibile aprire il riferimento locale",
  "Piper is installed locally. No voice conversion.": "Piper è installato localmente. Nessuna conversione vocale.",
  "Piper is not set up. Close MOCHI and run MOCHI.bat --setup-speech once while online, or explicitly choose the original synthesizer.": "Piper non è configurato. Chiudi MOCHI ed esegui una volta MOCHI.bat --setup-speech con la connessione attiva oppure scegli esplicitamente il sintetizzatore originale.",
  "Original synthesizer: no setup required.": "Sintetizzatore originale: nessuna configurazione richiesta.",
  "Checking local neural voice files…": "Verifica dei file vocali neurali locali…",
  "Could not check the local speech installation.": "Impossibile verificare l’installazione vocale locale.",
  "Voice profile was not loaded because the voice controls changed.": "Il profilo vocale non è stato caricato perché i controlli vocali sono cambiati.",
  "Voice profile loaded. Press Voice preview to audition it.": "Profilo vocale caricato. Premi Anteprima vocale per ascoltarlo.",
  "Voice profile exported as a local JSON file.": "Profilo vocale esportato come file JSON locale.",
  "disabled": "disabilitato",
  "enabled": "abilitato",
  "unavailable": "non disponibile",
  "ready": "pronto",
  "not installed": "non installato",
  "installed": "installato",
  "Native model available · no key required": "Modello nativo disponibile · nessuna chiave richiesta",
  "Ordinary chat": "Chat ordinaria",
  "Voice source": "Sorgente vocale",
  "voice identity": "identità vocale",
  "local OpenVoice V2 conversion": "conversione locale OpenVoice V2",
  "reference-derived pulse": "impulso derivato dal riferimento",
  "original oscillator": "oscillatore originale",
  "Resting": "Riposo",
  "Serene": "Serena",
  "Thinking": "Pensierosa",
  "Bashful": "Timida",
  "Happy": "Felice",
  "Sad": "Triste",
  "Angry": "Arrabbiata",
  "Anxious": "Ansiosa",
  "Dreamy": "Sognante",
  "Speed": "Velocità",
  "Energy": "Energia",
  "Brightness": "Brillantezza",
  "Resonance": "Risonanza",
  "Vowel clarity": "Chiarezza delle vocali",
  "Timbre": "Timbro",
  "Volume": "Volume",
  "Expression": "Espressione",
  "Shared link · not opened": "Link condiviso · non aperto",
  "Shared file": "File condiviso",
  "Ready for local reference review": "Pronto per la revisione locale del riferimento",
  "ready (local status received)": "pronto (stato locale ricevuto)",
  "installed model reachable at last check": "modello installato raggiungibile all’ultima verifica",
  "starter answered setup smoke check": "modello iniziale ha superato la verifica di configurazione",
  "selected model unavailable at last check": "modello selezionato non disponibile all’ultima verifica",
  "not selected": "non selezionato",
  "selected, not checked": "selezionato, non verificato",
  "last authorized direct response succeeded": "ultima risposta diretta autorizzata riuscita",
  "configured, not verified": "configurato, non verificato",
  "new runtime ready": "nuovo ambiente di esecuzione pronto",
  "disabled in new session": "disattivato nella nuova sessione",
  "restarting": "riavvio in corso",
  "session key cleared on restart": "chiave di sessione cancellata al riavvio",
  "installing / checking": "installazione / verifica",
  "not enabled in new session": "non attivato nella nuova sessione",
  "local status unavailable": "stato locale non disponibile",
  "checking installed model": "verifica del modello installato",
  "These controls configure the English voice. Italian uses the local Italian Piper voice when available. The preview above follows the interface language.": "Questi controlli configurano la voce inglese. L’italiano usa la voce italiana locale di Piper, quando disponibile. L’anteprima qui sopra segue la lingua dell’interfaccia.",
  "English vowel practice preview": "Anteprima esercizio vocali inglesi",
  "English vowels in sentences": "Vocali inglesi nelle frasi"
});
  const has=key=>Object.hasOwn(italian,key);
  // Only marked UI-owned labels are passed here; command IDs and backend text
  // never enter this dictionary. Compose a few known HUD phrases explicitly.
  function phrase(source,lang=language){
    if(lang!=='it'||typeof source!=='string')return source;
    const trimmed=source.trim();
    let value=has(trimmed)?italian[trimmed]:null;
    if(!value&&trimmed.startsWith('Refresh ')&&has(trimmed.slice(8)))value='Aggiorna '+italian[trimmed.slice(8)];
    if(!value&&trimmed.endsWith(' connection status')&&has(trimmed.slice(0,-18)))value='Stato connessione: '+italian[trimmed.slice(0,-18)];
    if(!value&&trimmed.startsWith('Touch Mochi’s ')&&has(trimmed.slice(14)))value='Tocca: '+italian[trimmed.slice(14)]+' di Mochi';
    if(!value&&trimmed.includes(' · ')){
      const parts=trimmed.split(' · '),translated=parts.map(part=>phrase(part,lang));
      if(translated.some((part,i)=>part!==parts[i]))value=translated.join(' · ');
    }
    if(!value&&trimmed.includes(': ')){
      const at=trimmed.indexOf(': '),first=trimmed.slice(0,at),rest=trimmed.slice(at+2);
      if(has(first))value=italian[first]+': '+phrase(rest,lang);
    }
    return value?source.replace(trimmed,value):source;
  }
  const directText=node=>[...node.childNodes].find(n=>n.nodeType===Node.TEXT_NODE&&n.data.trim())||[...node.childNodes].find(n=>n.nodeType===Node.TEXT_NODE);
  function text(node,source){
    if(!node||typeof source!=='string')return node;
    const child=directText(node)||node.appendChild(document.createTextNode(''));
    child.data=phrase(source);
    if(phrase(source,'it')!==source){node.dataset.mochiHudText=source;node.lang=language;}
    else delete node.dataset.mochiHudText;
    return node;
  }
  // Allowlist only UI text attributes, never value, id, command data, href, or
  // arbitrary attributes. The original label is preserved to switch back.
  const attributes=['aria-label','aria-description','title','placeholder','alt','label'];
  function attr(node,name,source){
    if(!node||typeof source!=='string'||!attributes.includes(name))return node;
    node.setAttribute(name,phrase(source));
    const marker='data-mochi-hud-'+name;
    if(phrase(source,'it')!==source)node.setAttribute(marker,source);
    else node.removeAttribute(marker);
    return node;
  }
  const selector=['[data-mochi-hud-text]',...attributes.map(name=>'[data-mochi-hud-'+name+']')].join(',');
  function refresh(root=document){
    const nodes=[...(root.matches?.(selector)?[root]:[]),...root.querySelectorAll(selector)];
    for(const node of nodes){
      const source=node.dataset.mochiHudText,child=directText(node);
      // A live UI status may have been updated independently. Never restore
      // stale text, or rewrite a message that replaced our known label.
      if(source!==undefined){
        if(child&&(child.data===source||child.data===phrase(source,'it'))){child.data=phrase(source);node.lang=language;}
        else delete node.dataset.mochiHudText;
      }
      for(const name of attributes){
        const marker='data-mochi-hud-'+name;
        const key=node.getAttribute(marker);
        if(key===null)continue;
        const current=node.getAttribute(name);
        if(current===key||current===phrase(key,'it'))node.setAttribute(name,phrase(key));
        else node.removeAttribute(marker);
      }
    }
  }
  function setLanguage(value){
    if(value!=='en'&&value!=='it')return false;
    language=value;
    try{localStorage.setItem(key,value);}catch(_){}
    refresh();
    window.dispatchEvent(new CustomEvent('mochi-hud-language',{detail:{language:value}}));
    return true;
  }
  function existing(selector){
    const node=document.querySelector(selector),child=node&&directText(node);
    if(child)text(node,child.data);
  }
  function existingAttribute(selector,name){
    const node=document.querySelector(selector),value=node?.getAttribute(name);
    if(value!==null&&value!==undefined)attr(node,name,value);
  }
  // Bind the original static HUD before the normal bridge copies the form
  // and moves Settings controls. These specific selectors are the whole
  // scope; messages, selected documents, model replies and inputs are not read.
  for(const selector of ['#settingsPanel h2','#liveToggle','#mapToggle','#sakuraToggle','[data-style="waterfall"]','[data-style="breeze"]','[data-style="snow"]','[data-petal="count"]','[data-petal="speed"]','[data-petal="swing"]','[data-petal="size"]','#mochiOutfit']){
    const node=document.querySelector(selector);
    if(node){const label=node.closest('label')||node,child=directText(label);if(child)text(label,child.data);}
  }
  document.querySelectorAll('#mochiOutfit option').forEach(option=>text(option,option.textContent));
  for(const selector of ['#chatForm button[type="submit"]','.chathead span:last-child','#chatConnectionNotice','.chat .hint:last-child'])existing(selector);
  for(const [selector,name] of [['#settingsButton','aria-label'],['#settingsPanel','aria-label'],['#chatInput','aria-label'],['#chatInput','placeholder'],['#mochiHotspots','aria-label']])existingAttribute(selector,name);
  document.querySelectorAll('#mochiHotspots [data-zone]').forEach(button=>{
    for(const name of ['title','aria-label']){const value=button.getAttribute(name);if(value)attr(button,name,value);}
  });
  window.MochiHud=Object.freeze({text,attr,phrase,refresh,setLanguage,get language(){return language;}});
})();
