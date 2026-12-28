// Connects the Mochi-2 interface to the MOCHI server on this computer.
(function connectMochi() {
  const old = document.getElementById('chatForm');
  const log = document.getElementById('messages');
  if (!old || !log) return;
  const form = old.cloneNode(true);  // a copy drops the built-in sample replies
  old.replaceWith(form);
  const box = form.querySelector('#chatInput');
  let session = null;
  let busy = false;
  try { session = localStorage.getItem('mochi-session'); } catch (e) {}

  const NEW_COMMANDS = '\n\nReview and skills:\nSkill: name: step; step\nReview\n' +
    'Approve review CODE / Reject review CODE\nSkills\nRetire skill name\nRollback skill name\n' +
    'Link note 1 to note 2 as supports\nLearning history\nHandoff\nBack up';

  const style = document.createElement('style');
  style.textContent = '#messages{max-height:min(34vh,320px)}' +  // room to read a review
    '#messages .msg{white-space:pre-wrap;overflow-wrap:anywhere}' +
    '.quick{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}' +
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
  async function post(path, body) {
    const response = await fetch(path, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || response.status);
    return data;
  }
  async function ask(prompt) {
    const command = await post('/panel', {prompt});
    if (typeof command.text === 'string') return command.text;
    let reply;
    try {
      reply = await post('/chat', {prompt, session_id: session});
    } catch (error) {
      if (!session) throw error;
      session = null;  // an old conversation may no longer be open
      reply = await post('/chat', {prompt, session_id: session});
    }
    session = reply.session_id || session;
    try { if (session) localStorage.setItem('mochi-session', session); } catch (e) {}
    const extra = /^help[.!?]?$/i.test(prompt) ? NEW_COMMANDS : '';
    return (reply.text || '(empty reply)') + extra;
  }
  async function say(prompt) {
    if (busy || !prompt) return false;
    busy = true;
    show(prompt, 'user');
    const waiting = show('Thinking…');
    mood('thinking');
    try {
      const reply = await ask(prompt);
      waiting.textContent = reply;
      mood('happy');
    } catch (error) {
      waiting.textContent = "I couldn't answer (" + error.message + '). Is the MOCHI window still open?';
      mood('worried');
    }
    // open a long reply at its first line
    log.scrollTop += waiting.getBoundingClientRect().top - log.getBoundingClientRect().top;
    busy = false;
    return true;
  }
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const text = box.value.trim();
    if (busy || !text) return;
    box.value = '';
    say(text);
  });

  const quick = document.createElement('div');
  quick.className = 'quick';
  for (const [label, command] of [['Help', 'help'], ['Notes', 'what do you remember'],
    ['Review', 'review'], ['Skills', 'skills'], ['Handoff', 'handoff']]) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = label;
    button.addEventListener('click', () => say(command));
    quick.appendChild(button);
  }
  const classic = document.createElement('a');
  classic.href = '/classic';
  classic.textContent = 'Voice and files';
  quick.appendChild(classic);
  form.before(quick);
})();
