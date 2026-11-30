import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const old = new Date(Date.now() - 91 * 86400000).toISOString();
const recent = new Date().toISOString();
const records = [
  {id:'old', type:'user', at:old, data:{text:'旧对话'}},
  {id:'new', type:'assistant', at:recent, data:{text:'新对话'}},
  {id:'confirm', type:'confirm', at:old, data:{}},
  {id:'unknown', type:'user', at:'invalid', data:{text:'未知时间'}},
];
const data = new Map([['ja.transcript.v1:owner', JSON.stringify(records)]]);
let ready = false;
const localStorage = {getItem:k => data.get(k), setItem:(k,v) => data.set(k,v), removeItem:k => data.delete(k)};
const context = vm.createContext({localStorage, currentUserId:()=> 'owner', sessionReady:()=>ready});
const source = fs.readFileSync('static/js/store.js','utf8').replace(/^import .*?;\n/gm,'').replace('export const store', 'globalThis.store');
vm.runInContext(source, context);
assert.equal(context.store.entries().length, 4);
ready = true;
assert.deepEqual(Array.from(context.store.entries(), e=>e.id), ['new','confirm','unknown']);
assert.deepEqual(JSON.parse(data.get('ja.transcript.v1:owner')).map(e=>e.id), ['new','confirm','unknown']);
context.store.mergeHistory({epoch:'', entries:[{id:'server',type:'assistant',at:recent,data:{text:'另一台设备'}}]});
assert.ok(Array.from(context.store.entries()).some(e=>e.id === 'server'));
context.store.mergeHistory({epoch:'cleared',entries:[]});
assert.deepEqual(Array.from(context.store.entries(), e=>e.id), ['confirm']);
context.store.clearChat('cleared-again');
assert.equal(data.get('ja.chat.epoch.v1:owner'), 'cleared-again');
const before = new Date(Date.now() - 2 * 86400000).toISOString();
context.store.mergeHistory({epoch:'cleared-again',entries:[{id:'before',type:'assistant',at:before,data:{text:'旧聊天'}},{id:'after',type:'assistant',at:recent,data:{text:'新聊天'}}]});
const cutoff = Date.now() - 86400000;
assert.equal(context.store.countLocalBefore(cutoff), 1);
context.store.clearLocalBefore(cutoff);
context.store.mergeHistory({epoch:'cleared-again',entries:[{id:'before',type:'assistant',at:before,data:{text:'旧聊天'}}]});
assert.deepEqual(Array.from(context.store.entries(), e=>e.id), ['confirm','after']);
const archived = {id:'server-meal',type:'meal',at:recent,data:{card:{recommendation_id:'dish'},result:'历史菜谱'}};
context.store.mergeHistory({epoch:'cleared-again',entries:[archived]});
context.store.mergeHistory({epoch:'cleared-again',entries:[{...archived,data:{...archived.data,result:'已选择'}}]});
assert.equal(context.store.entries().find(e=>e.id==='server-meal').data.result,'已选择');
console.log('transcript retention checks passed');
