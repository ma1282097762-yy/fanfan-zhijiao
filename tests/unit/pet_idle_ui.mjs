import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
const characterSource=await readFile(new URL('../../static/pet/pet-character.js',import.meta.url),'utf8');
const {createPetCharacter,createShuffledPicker}=await import('data:text/javascript;base64,'+Buffer.from(characterSource).toString('base64'));
const source=(await readFile(new URL('../../static/pet/idle-scheduler.js',import.meta.url),'utf8')).replace(/^import .*\n/,'');
const {createIdleScheduler}=await import('data:text/javascript;base64,'+Buffer.from('const createShuffledPicker = '+createShuffledPicker.toString()+';\n'+source).toString('base64'));
let nextId=0, sleeps=0, sleepNotices=0; const timers=new Map(), scenes=[], notified=[], wakes=[];
const character={stopIdle(){},sleep(done){sleeps++;done();return true;},playIdleScene(name){scenes.push(name);return true;}};
const scheduler=createIdleScheduler(character,{random:()=>0.5,setTimer:(fn,ms)=>{const id=++nextId;timers.set(id,{fn,ms});return id;},clearTimer:id=>timers.delete(id),onScene:name=>notified.push(name),onSleep:()=>sleepNotices++,onWake:wasSleeping=>wakes.push(wasSleeping)});
scheduler.show();
for(let i=0;i<6;i++) {
  assert.equal(timers.size,2);
  const [id,t]=[...timers].find(([,t])=>t.ms!==180000); timers.delete(id);
  assert(t.ms>=30000 && t.ms<=60000);
  t.fn();
}
assert.equal(new Set(scenes.slice(0,3)).size,3);
assert.equal(new Set(scenes.slice(3,6)).size,3);
assert.notEqual(scenes[2],scenes[3]);
assert.deepEqual(notified,scenes);
const [sleepId,sleepTimer]=[...timers].find(([,t])=>t.ms===180000);
timers.delete(sleepId); sleepTimer.fn();
assert.equal(sleeps,1); assert.equal(sleepNotices,1); assert.equal(timers.size,0,'sleep cancels idle actions');
scheduler.activity(); assert.equal(timers.size,2,'interaction wakes and restarts both timers');
assert.equal(wakes.at(-1),true,'wake callback distinguishes waking from ordinary interaction');
scheduler.hide(); assert.equal(timers.size,0);

const draws=[];
class Element {
  constructor(){this.classList={add(){},remove(){},toggle(){}};this.offsetWidth=100;}
  append(){} remove(){}
  getContext(){return {clearRect(){},set globalAlpha(v){},drawImage(...args){draws.push(args);}};}
}
globalThis.document={createElement:()=>new Element()};
globalThis.window={matchMedia:()=>({matches:false})};
globalThis.Image=class { constructor(){this.complete=true;this.naturalWidth=2172;this.naturalHeight=724;} set src(v){this._src=v;queueMicrotask(()=>this.onload?.());} get src(){return this._src;} };
const pet=createPetCharacter(new Element(),{idleScenes:true});
await Promise.resolve();
assert.equal(pet.playIdleScene('eat'),true);
const draw=draws.at(-1);
assert(draw[0].src.endsWith('idle-eat-sheet.png'));
assert.equal(draw.length,9);
assert.equal(draw[3],724);
let settled=false;
assert.equal(pet.sleep(()=>{settled=true;}),true);
assert.equal(settled,false,'lying down is gradual');
await new Promise(resolve=>setTimeout(resolve,1250));
assert.equal(settled,true);
assert(draws.at(-1)[0].src.endsWith('/desktop-sleep.png'));
pet.stopIdle();
pet.stopIdle(); // repeated activity while waking must not cancel the transition
pet.reactGentle();
await new Promise(resolve=>setTimeout(resolve,1150));
assert(draws.at(-1)[0].src.endsWith('/desktop-idle.png'),'wake returns to relaxed pose');
pet.dispose();
console.log('idle timing, sleep, wake, non-repeating scenes and sprite rendering passed');
