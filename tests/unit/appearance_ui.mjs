import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
let handler, saved={};
const choice={value:'',addEventListener:(name,fn)=>{if(name==='change')handler=fn;}};
const html={dataset:{appearance:'cozy'}};
const context=vm.createContext({document:{getElementById:()=>choice,documentElement:html},localStorage:{setItem:(key,value)=>{saved[key]=value;}}});
vm.runInContext(fs.readFileSync('static/js/appearance.js','utf8'),context);
assert.equal(choice.value,'cozy');
choice.value='classic';handler();
assert.equal(html.dataset.appearance,'classic');
assert.equal(saved['fanfan.appearance'],'classic');
choice.value='cozy';handler();
assert.equal(html.dataset.appearance,'cozy');
assert.equal(saved['fanfan.appearance'],'cozy');
const original=fs.readFileSync('backups/前端改版前-20261110/static/index.html','utf8');
const current=fs.readFileSync('static/index.html','utf8');
for(const id of ['composer','composerInput','btnSidebar','btnMealSettings','sidebarPanel','mealSettings','log']) {
  assert(original.includes(`id="${id}"`) && current.includes(`id="${id}"`),`${id} remains available`);
}
assert(current.includes('value="classic"') && current.includes('value="cozy"'));
console.log('appearance switching and original chat controls passed');
