import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
class Element {
  constructor(tag,props={},children=[]){this.tag=tag;this.children=children;this.events={};this.hidden=Boolean(props.hidden);this.textContent=props.text||'';this.className=props.class||'';}
  addEventListener(k,v){this.events[k]=v;}
}
const h=(tag,props={},children=[])=>new Element(tag,props,children);
let mode='not_configured', calls=[];
const context=vm.createContext({h,clearTimeout(){},setTimeout(){return 1;},fetch:async(url,options)=>{calls.push({url,options});return {ok:true,json:async()=>({data:{state:mode,...(mode==='ready'?{url:url+'/content'}:{})}})}}});
const source=fs.readFileSync('static/js/meal-images.js','utf8').replace(/^import .*?;\n/gm,'').replace(/^export /gm,'');
vm.runInContext(source,context);
const card={recommendation_id:'a'.repeat(32),recipe:{name:'番茄鸡蛋面'}};
const root=context.mealImage(card,{}); await new Promise(resolve=>setTimeout(resolve,0));
assert.equal(calls[0].options.method,'POST');
assert.equal(root.children[1].textContent,'配图服务尚未配置');
calls=[];mode='not_started';
const old=context.mealImage(card,{restored:true});await new Promise(resolve=>setTimeout(resolve,0));
assert.equal(calls[0].options.method,'GET','history must not initiate paid generation');
assert.equal(old.children[3].hidden,false);
mode='pending';old.children[3].events.click();await new Promise(resolve=>setTimeout(resolve,0));
assert.equal(calls.at(-1).options.method,'POST');
assert.equal(calls.at(-1).options.headers['Content-Type'],'application/json');
assert.equal(old.children[1].textContent,'米粒正在画这道菜…');
calls=[];mode='ready';
const ready=context.mealImage(card,{restored:true});await new Promise(resolve=>setTimeout(resolve,0));
assert.equal(ready.children[0].src,`/api/meals/v1/images/${card.recommendation_id}/content`);
ready.children[0].onload();assert.equal(ready.children[0].hidden,false);
assert.equal(ready.children[2].textContent,'AI 生成示意图');
console.log('meal image loading, explicit historical generation and safe fallback passed');
