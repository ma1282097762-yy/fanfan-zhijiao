import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

let uid = 'a', server = [], addResolve, delayed = false;
const favorite = {round_id:'r1', recommendation_id:'d1', recipe:{name:'菜'}};
const api = {
  favorites: async()=>({data:{favorites:server.slice()}}),
  addFavorite: async()=>{
    if (delayed) await new Promise(resolve=>{addResolve=resolve;});
    server = [favorite]; return {data:{favorite}};
  },
  removeFavorite: async()=>{server=[];},
};
const context=vm.createContext({api,currentUserId:()=>uid,window:{dispatchEvent:()=>{}},CustomEvent:class{}});
const source=fs.readFileSync('static/js/favorites.js','utf8').replace(/^import .*?;\n/gm,'').replace(/^export /gm,'');
vm.runInContext(source,context);
await context.loadFavorites();
await context.toggleFavorite(favorite);
assert.equal(context.isFavorite('d1'),true);
await context.toggleFavorite(favorite);
assert.equal(context.isFavorite('d1'),false);
delayed = true;
const inFlight = context.toggleFavorite(favorite);
while (!addResolve) await Promise.resolve();
context.resetFavorites();
addResolve();
await assert.rejects(inFlight, /状态已变化/);
assert.equal(context.isFavorite('d1'),false);
uid='b'; server=[];
await context.loadFavorites();
assert.equal(context.favoriteItems().length,0);
console.log('favorite state checks passed');
