import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
let seq=0; const timers=new Map(); let actions=0;
const h=(tag,props={},children=[])=>({tag,...props,children,hidden:Boolean(props.hidden)});
const ctx=vm.createContext({h,api:{petSettings:async()=>({data:{page_visible:true}})},
  createPetCharacter:()=>({reactRandom(){actions++;}}),
  createShuffledPicker:values=>()=>values[0],Math,Date,
  document:{hidden:false,body:{append(node){ctx.pet=node;}}},
  clearTimeout:id=>timers.delete(id),window:{setTimeout:(fn,ms)=>{const id=++seq;timers.set(id,{fn,ms});return id;}}});
const source=fs.readFileSync('static/js/pet-widget.js','utf8').replace(/^import .*?;\n/gm,'').replace(/^export /gm,'');
vm.runInContext(source,ctx);
await ctx.initPetWidget();
const [bubble,pet]=ctx.pet.children;
assert.equal(pet.tag,'span'); assert.equal(ctx.pet.hidden,false);
assert.equal(bubble.hidden,false); assert.match(bubble.textContent,/吃/);
assert.equal(actions,1);
const next=[...timers].find(([,item])=>item.ms>=45000);
assert(next); timers.delete(next[0]); next[1].fn();
assert.equal(actions,2); assert.match(bubble.textContent,/好好吃饭/);
ctx.updatePetSettings({page_visible:false});
assert.equal(ctx.pet.hidden,true); assert.equal(bubble.hidden,true);
assert.equal(timers.size,0);
console.log('automatic page pet greeting and visibility passed');
