const $ = id => document.getElementById(id);
let profile = null;
let lastRequest = null;
let current = null;

async function api(path, method = 'GET', body) {
  const response = await fetch(path, {method, credentials:'same-origin', headers: body === undefined ? {} : {'Content-Type':'application/json'}, body: body === undefined ? undefined : JSON.stringify(body)});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : data.detail?.message || '请求暂时没有完成，请稍后再试。');
  return data.data;
}
function split(text) { return text.split(/[,，、\n]/).map(x => x.trim()).filter(Boolean); }
function say(text, tag='p', cls='') { const element = document.createElement(tag); element.textContent = text; if (cls) element.className=cls; return element; }
function state(message='') { $('status').textContent = message; }
function showProfile(p) {
  profile = p; $('setup').hidden = !!p; $('chat').hidden = !p;
  if (p) { $('s-people').value=p.household_size; $('s-dislikes').value=p.dislikes.join('，'); $('s-taste').value=p.taste; }
}
async function saveProfile(prefix) {
  const p = prefix ? {household_size:Number($('s-people').value), dislikes:split($('s-dislikes').value), taste:$('s-taste').value.trim()} : {household_size:Number($('people').value), dislikes:split($('dislikes').value), taste:'不辣'};
  const result = await api('/api/meals/v1/profile','PUT',p); showProfile(result.profile); state('饮食习惯已保存。');
}
$('profile-form').addEventListener('submit', async e => {e.preventDefault(); try {await saveProfile(false)} catch(err) {state(err.message)}});
$('settings-form').addEventListener('submit', async e => {e.preventDefault(); try {await saveProfile(true); $('settings').close()} catch(err) {state(err.message)}});
$('settings-open').addEventListener('click', () => {if (profile) $('settings').showModal(); else $('setup').scrollIntoView({behavior:'smooth'});});
$('settings-close').addEventListener('click', () => $('settings').close());
$('clear').addEventListener('click', async () => {if (!window.confirm('删了就找不回，确定清空饮食设置和推荐记录吗？')) return; try {await api('/api/meals/v1/clear','POST',{confirmed:true}); $('settings').close(); $('conversation-log').replaceChildren(); current=null; showProfile(null); state('饮食数据已清空。')} catch(err) {state(err.message)}});
function list(node, title, values, ordered=false) {node.append(say(title,'h3')); const list=document.createElement(ordered?'ol':'ul'); values.forEach(x => list.append(say(x,'li'))); node.append(list);}
function showRecipe(data) {
  const box=document.createElement('article'); box.className='recipe';
  box.append(say(`${data.meal} · 今日推荐`,'div','meta'),say(data.recipe.name,'h2'));
  list(box,'怎么做',data.recipe.steps,true);
  box.append(say('过敏原标注','h3'),say(Object.entries(data.recipe.allergens).map(([name,present])=>`${name} ${present?'含有':'未标出'}`).join('　'),'p','allergens'));
  if(data.allergen_notice) box.append(say(data.allergen_notice,'p','notice'));
  if(data.source_notice) box.append(say(data.source_notice,'p','notice'));
  if(data.recipe.dietary_notice) box.append(say(data.recipe.dietary_notice,'p','notice'));
  box.append(say(data.ingredient_notice,'p','notice'));
  list(box,'买菜清单',data.recipe.shopping.length ? data.recipe.shopping : ['暂无需要购买的食材，请自行核对。']);
  if(data.pantry_notice) box.append(say(data.pantry_notice,'p','notice'));
  box.append(say(data.notice,'p','notice'));
  const actions=document.createElement('div'); actions.className='actions';
  const accept=say('就这道','button','primary'); accept.type='button';
  const change=say('换一道','button','secondary'); change.type='button';
  actions.append(accept,change); box.append(actions); $('conversation-log').append(box); box.scrollIntoView({behavior:'smooth',block:'nearest'});
  accept.addEventListener('click',async()=>{accept.disabled=true;change.disabled=true;try{await api('/api/meals/v1/accept','POST',{round_id:data.round_id,recommendation_id:data.recommendation_id}); accept.textContent='已选好'; current=null; state('好，就做这道。')}catch(e){accept.disabled=false;change.disabled=false;state(e.message)}});
  change.addEventListener('click',async()=>{accept.disabled=true;change.disabled=true;await generate({...lastRequest,round_id:data.round_id},false); if(current===data){accept.disabled=false;change.disabled=false;}});
}
async function generate(body, showUser=true) {
  state('正在想菜谱…'); $('generate').disabled=true;
  if(showUser) $('conversation-log').append(say(body.request || '帮我想一道菜','div','user-line'));
  try {const data=await api('/api/meals/v1/recommend','POST',body); if(data.finished){current=null;$('conversation-log').append(say(data.message,'p','bubble'));}else{current=data;showRecipe(data)} state('');}
  catch(err){state(err.message)} finally{$('generate').disabled=false}
}
$('ask-form').addEventListener('submit',async e=>{e.preventDefault(); lastRequest={request:$('request').value.trim(),available:split($('available').value)}; await generate(lastRequest)});
(async()=>{try {await api('/api/session','POST'); const data=await api('/api/meals/v1/profile'); showProfile(data.profile)} catch(e){state(e.message)}})();
