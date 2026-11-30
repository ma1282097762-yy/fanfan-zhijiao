import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const source = await readFile(new URL('../../static/pet/pet-character.js', import.meta.url), 'utf8');
const {createPetCharacter, createShuffledPicker} = await import('data:text/javascript;base64,' + Buffer.from(source).toString('base64'));
const pick = createShuffledPicker(['a','b','c','d','e','f'], () => .1);
const first = Array.from({length:6}, () => pick());
assert.equal(new Set(first).size, 6, 'all six actions appear once per cycle');
assert.notEqual(pick(), first.at(-1), 'cycles never repeat the last action');

const calls=[];
class Classes {
  constructor(){this.values=new Set();}
  add(...items){items.forEach(item=>this.values.add(item));}
  remove(...items){items.forEach(item=>this.values.delete(item));}
  toggle(name,enabled){if(enabled)this.values.add(name);else this.values.delete(name);}
}
class Element {
  constructor(tag){this.tag=tag;this.children=[];this.classList=new Classes();this.offsetWidth=100;}
  append(...children){this.children.push(...children);}
  remove(){this.removed=true;}
  getContext(){return {clearRect(){calls.push('clear');},set globalAlpha(v){calls.push(['alpha',v]);},drawImage(img){calls.push(['draw',img.src]);}};}
}
globalThis.document={hidden:false,createElement:tag=>new Element(tag)};
globalThis.window={matchMedia:()=>({matches:false})};
globalThis.Image=class { constructor(){this.complete=true;this.naturalWidth=1254;} set src(v){this._src=v;queueMicrotask(()=>this.onload?.());} get src(){return this._src;} };
const root=new Element('root');
const pet=createPetCharacter(root);
await Promise.resolve();
const seen=[];
for(let i=0;i<7;i++){
  calls.length=0;
  seen.push(pet.reactRandom());
  assert.equal(calls.filter(x=>x==='clear').length,1, 'each immediate pose clears previous frame');
  assert.equal(calls.filter(x=>Array.isArray(x)&&x[0]==='draw').length,1, 'only one frame is drawn');
  assert(!calls.some(x=>Array.isArray(x)&&x[0]==='alpha'&&x[1]!==1),'no blended ghost frame');
}
assert.equal(new Set(seen.slice(0,6)).size,6);
assert.notEqual(seen[5],seen[6]);
pet.pet();
assert(calls.some(x=>Array.isArray(x)&&x[0]==='draw'&&x[1].endsWith('/blink.png')));
pet.dispose();
console.log('pet action rotation and single-frame rendering passed');
