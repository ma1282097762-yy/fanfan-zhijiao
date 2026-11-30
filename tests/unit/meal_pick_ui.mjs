// Exercise the real choice-card renderer with a minimal synthetic DOM.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
class Element {
  constructor(tag) { this.tag=tag; this.children=[]; this.events={}; this.disabled=false; this.attrs={}; this.text=''; }
  append(...children) { this.children.push(...children.filter(x=>x!=null)); }
  setAttribute(key,value) { this.attrs[key]=value; }
  get textContent() { return this.text + this.children.map(x=>typeof x==='string'?x:x.textContent).join(''); }
  set textContent(text) { this.text=text; this.children=[]; }
  querySelectorAll(tag) { return this.children.flatMap(c=>typeof c==='string'?[]:[...(c.tag===tag?[c]:[]),...c.querySelectorAll(tag)]); }
}
const h=(tag,props={},children=[])=>{const e=new Element(tag);for(const [k,v] of Object.entries(props)){if(k==='text')e.textContent=v;else if(k==='onClick')e.events.click=v;else if(k==='disabled')e.disabled=v;else e.setAttribute(k,v);}e.append(...children);return e;};
const calls=[];
let clipboard = '';
const context=vm.createContext({h,mealImage:()=>h('div',{text:'配图'}),icon:()=>'',nextId:()=> 'test-title',dayTime:()=>'',debugBlock:()=>null,cleanReminderLine:x=>x,stripTimeZone:x=>x,memoryText:()=>'',kindLabel:()=>'',navigator:{clipboard:{writeText:async text=>{clipboard=text;}}}});
const source=fs.readFileSync('static/js/cards.js','utf8').replace(/^import .*?;\n/gm,'').replace(/^export /gm,'');
vm.runInContext(source,context);
const ctx={restored:false,chooseMealPick:(entry,choices)=>calls.push(Array.from(choices))};
const card={data:{pick:{id:'x',multi:true,options:['鸡蛋','青菜','豆腐','都可以，直接推荐'],skip:'都可以，直接推荐'}}};
const root=context.mealPickCard(card,ctx);
const button=(label)=>root.querySelectorAll('button').find(b=>b.textContent===label);
assert.equal(button('就选这些').disabled,true);
button('鸡蛋').events.click(); button('青菜').events.click();
assert.equal(button('鸡蛋').attrs['aria-pressed'],'true');
assert.equal(button('就选这些').disabled,false);
button('就选这些').events.click();
assert.deepEqual(calls.pop(),['鸡蛋','青菜']);
button('都可以，直接推荐').events.click();
assert.deepEqual(calls.pop(),['都可以，直接推荐']);
const single=context.mealPickCard({data:{pick:{id:'y',options:['正经吃一顿','简单垫一口']}}},ctx);
single.querySelectorAll('button')[1].events.click();
assert.deepEqual(calls.pop(),['简单垫一口']);
const recipeCard=context.mealCard({data:{card:{recipe:{name:'番茄炒蛋',ingredients:['番茄 2个','鸡蛋 2个'],steps:['洗','炒','装盘'],shopping:['番茄 2个'],allergens:{鸡蛋:true}}}}},ctx);
assert.match(recipeCard.textContent,/所需食材（约量）/);
assert.match(recipeCard.textContent,/鸡蛋 2个/); // Pantry food remains visible even when absent from the shopping list.
assert.match(recipeCard.textContent,/过敏原：标出鸡蛋/);
assert.match(recipeCard.textContent,/查看食材和做法/);
assert.equal(recipeCard.querySelectorAll('details').length, 2);
const longList=['番茄 2个','鸡蛋 2个','豆腐 1块','青菜 1把','葱 1根'];
const longCard=context.mealCard({data:{card:{recipe:{name:'家常菜',shopping:longList,allergens:{}},pantry_notice:'家里已有鸡蛋，请核对数量'}}},ctx);
await longCard.querySelectorAll('button').find(b=>b.textContent==='复制买菜清单').events.click();
assert.match(clipboard,/葱 1根/);
assert.match(clipboard,/家里已有鸡蛋/);
assert.match(longCard.textContent,/已复制/);
let favorited = false;
const selected = context.mealCard({data:{result:'已选择',card:{round_id:'r1',recommendation_id:'d1',recipe:{name:'家常菜',shopping:[],allergens:{}}}}},
  {restored:false, isFavorite:()=>favorited, toggleFavorite:async()=>{favorited=!favorited;}});
const star = selected.querySelectorAll('button').find(b=>b.textContent==='☆ 收藏');
assert.ok(star);
await star.events.click();
assert.equal(favorited, true);
assert.match(selected.textContent,/已收藏到左侧栏/);
const many=context.mealPickCard({data:{pick:{multi:true,options:['鸡蛋','青菜','豆腐','鸡肉','面条']}}},ctx);
for(const b of many.querySelectorAll('button').slice(0,5)) b.events.click();
assert.match(many.textContent,/最多选 4 种/);
console.log('meal choice UI checks passed');
