import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

class Element {
  constructor(tag='div') { this.tag=tag; this.children=[]; this.events={}; this.attrs={}; this.text=''; this.open=false; }
  addEventListener(name, fn) { this.events[name]=fn; }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children=items; }
  setAttribute(name, value) { this.attrs[name]=value; }
  showModal() { this.open=true; }
  close() { this.open=false; }
  focus() {}
  get textContent() { return this.text + this.children.map(item=>item.textContent || '').join(''); }
  set textContent(value) { this.text=value; this.children=[]; }
  find(predicate) { if (predicate(this)) return this; for (const child of this.children) { const found = child.find?.(predicate); if (found) return found; } return null; }
}
const elements = Object.fromEntries(['sidebarPanel','sidebarContent','sidebarHistory','sidebarFavorites','sidebarAccount','btnSidebar','btnSidebarClose','btnAccount'].map(id=>[id,new Element()]));
const h = (tag, props={}, children=[]) => {
  const element=new Element(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key==='text') element.textContent=value;
    else if (key==='onClick') element.addEventListener('click',value);
    else element.setAttribute(key,value);
  }
  element.append(...children);
  return element;
};
const favorite = {round_id:'r',recommendation_id:'f',recipe:{name:'番茄炒蛋'},meal:'晚餐',saved_at:'2026-11-07T10:00:00Z'};
let historyTarget = null, openedFavorite = null;
const context = vm.createContext({
  $:id=>elements[id], h, ensureSession:async()=>{}, isRegistered:()=>false,
  store:{safeEntries:()=>[{id:'a',type:'user',at:new Date().toISOString(),data:{text:'今天吃什么'}}],mergeHistory:()=>{},historyCutoff:()=>0},
  api:{chatHistory:async()=>({data:{entries:[],meal_archive:[]}})},
  favoriteItems:()=>[favorite], loadFavorites:async()=>[favorite], isFavorite:()=>true, toggleFavorite:async()=>{},
  document:{querySelectorAll:()=>[]}, window:{addEventListener:()=>{}},
});
const grouping=fs.readFileSync('static/js/history-groups.js','utf8').replace(/^export /gm,'');
vm.runInContext(grouping,context);
const source=fs.readFileSync('static/js/sidebar.js','utf8').replace(/^import .*?;\n/gm,'').replace(/^export /gm,'');
vm.runInContext(source,context);
context.initSidebar({onHistory:id=>{historyTarget=id;},onFavorite:item=>{openedFavorite=item;}});
await elements.btnSidebar.events.click();
assert.match(elements.sidebarContent.textContent,/今天吃什么/);
elements.sidebarContent.find(el=>el.tag==='button').events.click();
assert.equal(historyTarget,'a');
await elements.btnSidebar.events.click();
await elements.sidebarFavorites.events.click();
assert.match(elements.sidebarContent.textContent,/番茄炒蛋/);
elements.sidebarContent.find(el=>el.tag==='button' && el.textContent.includes('番茄炒蛋')).events.click();
assert.equal(openedFavorite, favorite);
assert.equal(elements.sidebarPanel.open,false);
console.log('sidebar checks passed');
