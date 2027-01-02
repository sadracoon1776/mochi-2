/* Run the real screen persistence code against a deterministic inert DOM.
   Browser integration separately checks the bridge sets the private marker. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(process.argv[2] || path.join(__dirname, '../mochi_model/extras.js'), 'utf8');
function harness() {
  let save, saved = [];
  const bubbles = [];
  const log = {querySelectorAll: () => bubbles, appendChild: () => {}, scrollHeight: 10};
  function bubble(who, text, retention) {
    return {className: who ? 'msg ' + who : 'msg', textContent: text, firstChild: {textContent: text},
      dataset: retention ? {screenRetention: retention} : {}, matches: selector => selector === '.user' && who === 'user',
      previousElementSibling: null, querySelector: () => null};
  }
  vm.runInNewContext(source, {
    document: {getElementById: id => id === 'messages' ? log : {previousElementSibling: {}}},
    sessionStorage: {getItem: () => null, setItem: (_, data) => { saved = JSON.parse(data); }},
    MutationObserver: class {constructor(fn) { save = fn; } observe() {}}
  });
  return {bubbles, bubble, flush: () => { save(); return saved; }};
}
let random = 837103;
const next = () => (random = (Math.imul(1664525, random) + 1013904223) >>> 0);
const h = harness();
let expected = [], comparisons = 0;
function check() {
  assert.deepEqual(h.flush(), expected.slice(-40));
  ++comparisons;
}
for (let turn=0; turn<500; turn++) {
  const kind = next() % 4;
  const payload = kind === 0 ? 'ordinary-' + turn : 'private-fixture-' + turn;
  // Every request begins unconfirmed; the bridge cannot know the response.
  const input = h.bubble('user', payload, 'private');
  const output = h.bubble(null, 'Thinking…', 'private');
  h.bubbles.push(input, output);
  check();
  if (kind === 0) {
    output.firstChild.textContent = 'answer-' + turn;
    delete input.dataset.screenRetention; delete output.dataset.screenRetention;
    expected.push(['msg user', payload], ['msg', 'answer-' + turn]);
  } else {
    output.firstChild.textContent = kind === 1 ? 'error-' + turn : 'private-reply-' + turn;
  }
  check();
}
// A successful ordinary command and existing forget refresh behavior remain.
// Simulated screen clear leaves no earlier bubbles in the refresh cache.
h.bubbles.length = 0; expected = []; check();
const ordinary = harness();
ordinary.bubbles.push(ordinary.bubble('user','normal prompt'), ordinary.bubble(null,'normal reply'));
assert.deepEqual(ordinary.flush(), [['msg user','normal prompt'], ['msg','normal reply']]);
ordinary.bubbles.push(ordinary.bubble('user','forget our conversation'), ordinary.bubble(null,'forgot'));
assert.deepEqual(ordinary.flush(), [['msg user','forget our conversation'], ['msg','forgot']]);
console.log('PASS:', comparisons + 2, 'screen snapshot comparisons; pending, private and error payloads excluded; ordinary and clear preserved.');
