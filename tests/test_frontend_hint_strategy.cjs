const assert = require('node:assert/strict');
const fs = require('node:fs');
const getHintPresentation = require('../frontend/hint-strategy.js');

const activeGame = (cluster, strategy) => ({
  status:'active', hint_used:false, hint_strategy:strategy,
  decision:{cluster, stable_cluster:cluster}
});

assert.deepEqual(getHintPresentation(activeGame(0, 'do_not_push_hint')), {
  available:true, mode:'neutral', promoted:false, promptVisible:false, secondary:true
});
assert.deepEqual(getHintPresentation(activeGame(1, 'proactive_optional_hint')), {
  available:true, mode:'prominent_optional', promoted:true, promptVisible:true, secondary:false
});
assert.deepEqual(getHintPresentation(activeGame(2, 'keep_hint_available')), {
  available:true, mode:'subtle_optional', promoted:false, promptVisible:false, secondary:true
});
assert.deepEqual(getHintPresentation({status:'active', hint_used:false, hint_strategy:'do_not_push_hint', decision:{cluster:null, stable_cluster:null}}), {
  available:true, mode:'neutral', promoted:false, promptVisible:false, secondary:true
});
assert.deepEqual(getHintPresentation(activeGame(99, 'proactive_optional_hint')), {
  available:true, mode:'neutral', promoted:false, promptVisible:false, secondary:true
});
assert.deepEqual(getHintPresentation(activeGame(1, 'unknown_strategy')), {
  available:true, mode:'neutral', promoted:false, promptVisible:false, secondary:true
});
assert.deepEqual(getHintPresentation({...activeGame(2, 'proactive_optional_hint'), decision:{cluster:1, stable_cluster:2}}), {
  available:true, mode:'neutral', promoted:false, promptVisible:false, secondary:true
});
assert.deepEqual(getHintPresentation({status:'active', hint_used:false}), {
  available:true, mode:'neutral', promoted:false, promptVisible:false, secondary:true
});
assert.equal(getHintPresentation({...activeGame(1, 'proactive_optional_hint'), hint_used:true}).available, false);
assert.equal(getHintPresentation({status:'active', hint_strategy:'proactive_optional_hint', decision:{stable_cluster:1}}).available, false);
assert.equal(getHintPresentation({...activeGame(1, 'proactive_optional_hint'), status:'won'}).available, false);
assert.equal(getHintPresentation({...activeGame(0, 'do_not_push_hint'), status:'active'}).available, true);

const app = fs.readFileSync(require.resolve('../frontend/app.js'), 'utf8');
const renderStart = app.indexOf('function render() {');
const renderEnd = app.indexOf('function renderJourney() {', renderStart);
assert.notEqual(renderStart, -1);
assert.notEqual(renderEnd, -1);
const renderBody = app.slice(renderStart, renderEnd);
assert.match(renderBody, /getHintPresentation\(game\)/);
assert.doesNotMatch(renderBody, /\/hints|api\(/);
assert.match(app, /\$\('hint'\)\.onclick\s*=\s*\(\)\s*=>\s*\{\s*\$\('hint-picker'\)\.hidden\s*=\s*false;/);
assert.match(app, /\$\('hint-confirm'\)\.onclick[\s\S]*?api\(`?\/games\/\$\{game\.id\}\/hints`?/);
console.log('frontend hint strategy: 18 behavior and wiring checks passed');
