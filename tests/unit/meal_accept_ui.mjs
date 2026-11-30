import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const source = fs.readFileSync('static/js/flows.js', 'utf8');
const start = source.indexOf('function showAcceptedMeal(');
const end = source.indexOf('/** Explicit writing request', start);
assert.ok(start >= 0 && end > start);
const entry = {id:'chosen', data:{card:{round_id:'r1', recommendation_id:'d1'}, result:null}};
const summary = {};
const method = {open:false, isConnected:true, querySelector: name => name === 'summary' ? summary : null};
const node = {querySelector: selector => selector === '.meal-method' ? method : null};
let revealArgs = null, owner = 'u1', updates = 0;
let recreated = null;
const nodes = new Map([['chosen', node]]);
const context = vm.createContext({
  latest: (type, predicate) => type === 'meal' && predicate(entry) ? entry : null,
  store: {update:(id, patch) => { assert.equal(id, entry.id); Object.assign(entry.data, patch); updates++; }},
  rerender: () => node,
  nodes,
  emit: (type, data) => { recreated = {id:'restored', type, data}; nodes.set('restored', node); return recreated; },
  requestAnimationFrame: callback => callback(),
  currentUserId: () => owner,
  displayRevision: 4,
  reveal: (node, options) => { revealArgs = {node, options}; },
});
vm.runInContext(source.slice(start, end), context);
context.showAcceptedMeal({round_id:'r1', recommendation_id:'d1'}, 'u1', 4);
assert.equal(entry.data.result, '已选择');
assert.equal(method.open, true);
assert.equal(revealArgs.node, method);
assert.equal(revealArgs.options.focus, summary);
context.showAcceptedMeal({round_id:'r1', recommendation_id:'other'}, 'u1', 4);
assert.equal(updates, 1);
entry.data.result = null;
method.open = false;
context.showAcceptedMeal({round_id:'r1', recommendation_id:'d1'}, 'u1', 4, false);
assert.equal(method.open, true);
assert.equal(entry.data.result, null); // Looking up a recipe must not select it.
assert.equal(updates, 1);
context.showAcceptedMeal({round_id:'r2', recommendation_id:'d2', card:{round_id:'r2', recommendation_id:'d2'}}, 'u1', 4, false);
assert.equal(recreated.data.card.recommendation_id, 'd2');
assert.equal(recreated.data.result, '之前推荐的菜谱');
assert.equal(revealArgs.node, method);
revealArgs = null;
owner = 'other-user';
context.showAcceptedMeal({round_id:'r1', recommendation_id:'d1'}, 'u1', 4);
assert.equal(revealArgs, null);
console.log('meal accept guidance checks passed');
