import { createPetCharacter } from './pet-character.js';

const $ = id => document.getElementById(id);
const bridge = data => window.webkit?.messageHandlers?.pet?.postMessage(data);
document.addEventListener('pointerdown',()=>bridge({action:'activity'}));
document.addEventListener('keydown',()=>bridge({action:'activity'}));
const model = $('model');
const character = createPetCharacter(model);
if (!character) { model.hidden = true; $('fallback').hidden = false; }
$('pet').addEventListener('pointerenter', () => character?.hover(true));
$('pet').addEventListener('pointerleave', () => character?.hover(false));
$('pet').addEventListener('contextmenu', event => event.preventDefault());
let thread = '', busy = false, paired = localStorage.getItem('milipet.paired') === '1';
let settings = null, synchronizing = false;
let visibilitySyncing = false, visibilityVersion = 0, lastHeartbeat = 0;
function heartbeat() {
  if (Date.now()-lastHeartbeat < 2000) return;
  lastHeartbeat=Date.now();
  fetch('/api/pet/heartbeat',{method:'POST',cache:'no-store'}).catch(()=>{});
}
let historyOwner = '', historyEpoch = null;
let historyPromise = null;
const cards = new Map();

function resize() { bridge({action:'resize', expanded:!$('chat').hidden || !$('pair').hidden}); }
function visible(value) { bridge({action:'visibility', visible: Boolean(value)}); }
function addMessage(text, role='assistant') {
  const p = document.createElement('p'); p.className=role; p.textContent=String(text);
  $('messages').append(p); $('messages').scrollTop=$('messages').scrollHeight;
}
function setBusy(value) {
  busy=value; $('send').disabled=value;
  document.querySelectorAll('.quick button').forEach(button => { button.disabled=value; });
  $('choices').querySelectorAll('button').forEach(button=>{
    if(value) { button.dataset.wasDisabled = String(button.disabled); button.disabled=true; }
    else if(button.dataset.wasDisabled !== undefined) { button.disabled=button.dataset.wasDisabled==='true'; delete button.dataset.wasDisabled; }
  });
  $('chatStatus').textContent=value ? '米粒正在想…' : '';
}
function showPair() {
  $('chat').hidden=true; $('pair').hidden=false; visible(true);
  resize();
}
window.petCollapse = function() {
  if ($('chat').hidden) return;
  $('chat').hidden=true;
  resize();
};
document.addEventListener('pointerdown', event => {
  if (!$('chat').hidden && !$('chat').contains(event.target) && !$('pet').contains(event.target)) window.petCollapse();
});
async function readHistory() {
  const contextResponse = await fetch('/api/pet/context',{cache:'no-store'});
  if (!contextResponse.ok) throw new Error('无法读取账号信息。');
  const context = (await contextResponse.json()).data;
  if (context.user_id === historyOwner && context.epoch === historyEpoch) return;
  const historyResponse = await fetch('/api/meals/v1/chat-history',{cache:'no-store'});
  if (!historyResponse.ok) throw new Error('暂时无法读取聊天记录。');
  const history = (await historyResponse.json()).data;
  if (history.epoch !== context.epoch) throw new Error('记录正在更新，稍后会自动重试。');
  historyOwner = context.user_id; historyEpoch = context.epoch; thread = context.thread_id || '';
  cards.clear(); $('choices').replaceChildren(); document.querySelector('.quick').hidden=false; $('messages').replaceChildren();
  const entries = (history.entries || []).filter(entry => ['user','assistant','meal'].includes(entry.type)).slice(-30);
  if (!entries.length) addMessage('嗨，我是米粒！今天这顿想吃什么？');
  for (const entry of entries) {
    if (entry.type === 'meal') {
      const card=entry.data?.card, name=card?.recipe?.name;
      if (name) addMessage(`菜谱：${name}${entry.data?.result === '已选择' ? '（已选择）' : '（推荐）'}`);
    } else if (entry.data?.text) addMessage(entry.data.text, entry.type);
  }
}
async function syncHistory() {
  if (historyPromise) return historyPromise;
  historyPromise = readHistory();
  try { return await historyPromise; }
  finally { historyPromise = null; }
}
window.petShowSetup = showPair;
window.petSetVisible = async function(value) {
  visibilityVersion++;
  if (!value) visible(false);
  try {
    const r=await fetch('/api/pet/settings',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({desktop_visible:Boolean(value)})});
    if (!r.ok) { if (value) showPair(); return; }
    settings=(await r.json()).data; visible(settings.desktop_visible);
  } catch { if (value) { showPair(); $('pairStatus').textContent='本机服务未连接，请先启动饭饭之交。'; } }
};
window.petSyncVisibility = async function() {
  if (!paired || visibilitySyncing) return;
  visibilitySyncing=true;
  const version=visibilityVersion;
  try {
    const r=await fetch('/api/pet/settings',{cache:'no-store'});
    if (!r.ok) return;
    const next=(await r.json()).data;
    if (version!==visibilityVersion) return;
    heartbeat();
    if (!settings || settings.desktop_visible!==next.desktop_visible) {
      settings=next;
      visible(next.desktop_visible);
    }
  } catch { /* Full sync reports connection failures. */ }
  finally { visibilitySyncing=false; }
};
window.petSync = async function() {
  if (synchronizing) return;
  synchronizing=true;
  const version=visibilityVersion;
  try {
    const r=await fetch('/api/pet/settings',{cache:'no-store'});
    if (r.status===401) {
      if (!paired) showPair();
      else { localStorage.removeItem('milipet.paired'); paired=false; showPair(); $('pairStatus').textContent='连接已失效，请重新获取连接码。'; }
      return;
    }
    if (!r.ok) throw new Error('service unavailable');
    const next=(await r.json()).data;
    if (version!==visibilityVersion) return;
    settings=next;
    if (!paired) {
      paired=true; localStorage.setItem('milipet.paired','1');
      if (!$('pair').hidden) { $('pair').hidden=true; resize(); }
    }
    visible(settings.desktop_visible);
    heartbeat();
    await syncHistory();
  } catch {
    if (!paired) { showPair(); $('pairStatus').textContent='本机服务未连接，请先启动饭饭之交。'; }
    else $('chatStatus').textContent='本机服务暂时不可用，请稍后再试。';
  } finally { synchronizing=false; }
};
$('pairForm').addEventListener('submit', async event=>{
  event.preventDefault(); const button=event.submitter; button.disabled=true; $('pairStatus').textContent='正在连接…';
  try {
    const r=await fetch('/api/pet/pair/redeem',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({code:$('code').value})});
    const result=await r.json();
    if(!r.ok) throw new Error(typeof result.detail==='string'?result.detail:'连接失败，请重新获取连接码。');
    localStorage.setItem('milipet.paired','1'); paired=true; thread=''; historyOwner=''; historyEpoch=null; cards.clear(); $('code').value='';
    $('pair').hidden=true; $('chat').hidden=false; resize(); await window.petSync();
    if (!settings?.desktop_visible) $('chatStatus').textContent='已连接。请在网页设置开启桌面显示。';
  } catch (error) { $('pairStatus').textContent=error.message || '连接失败，请稍后再试。'; }
  finally { button.disabled=false; }
});
window.petOpenChat = function() {
  if(!paired) { showPair(); return; }
  if (!$('chat').hidden) { $('message').focus(); return; }
  $('chat').hidden=false; $('pair').hidden=true; resize();
  character?.reactRandom(); $('message').focus();
};
$('pet').addEventListener('click',()=>{
  if(!paired) { showPair(); return; }
  if ($('chat').hidden) window.petOpenChat(); else window.petCollapse();
});
$('closeChat').addEventListener('click',()=>window.petCollapse());

function makeButton(text, handler) {
  const button=document.createElement('button'); button.type='button'; button.textContent=text;
  button.addEventListener('click',handler); return button;
}
function showPick(pick) {
  const box=$('choices'); box.replaceChildren(); document.querySelector('.quick').hidden=true; const selected=new Set();
  let submit;
  for(const option of pick.options || []) {
    const button=makeButton(option,()=>{
      if(!pick.multi || option===pick.skip) { send(option,{meal_pick:{card_id:pick.id,choices:[option]}}); return; }
      if(selected.has(option))selected.delete(option); else if(selected.size<4)selected.add(option);
      button.setAttribute('aria-pressed',String(selected.has(option))); submit.disabled=!selected.size;
    });
    box.append(button);
  }
  if(pick.multi) { submit=makeButton('就选这些',()=>send([...selected].join('、'),{meal_pick:{card_id:pick.id,choices:[...selected]}})); submit.disabled=true; box.append(submit); }
}
function showCard(card, opened=false) {
  const recipe=card.recipe||{}, wrap=document.createElement('div'), title=document.createElement('p');
  title.textContent=recipe.name || '米粒的推荐'; wrap.append(title);
  const details=document.createElement('details'), summary=document.createElement('summary');
  summary.textContent='查看食材、做法和买菜清单'; details.append(summary); details.open=opened;
  for(const [name,items] of [['食材',recipe.ingredients],['做法',recipe.steps],['买菜清单',recipe.shopping]]) {
    const p=document.createElement('p'); p.textContent=name+'：\n'+((items||[]).join('\n')||'请自行核对'); details.append(p);
  }
  const warning=document.createElement('p'); warning.textContent='配料和过敏原请自己核对，拿不准问医生。'; details.append(warning);
  wrap.append(details); $('messages').append(wrap); $('messages').scrollTop=$('messages').scrollHeight;
  cards.set(card.recommendation_id,details);
  if(!opened && card.round_id && card.recommendation_id) {
    document.querySelector('.quick').hidden=true;
    $('choices').replaceChildren(...['就这道','换一道'].map(text=>makeButton(text,()=>send(text,{meal_action:{round_id:card.round_id,recommendation_id:card.recommendation_id}}))));
  }
}
async function send(text, extra={}) {
  if(busy || !String(text).trim())return;
  setBusy(true); let echoed=false;
  try {
    if (!historyOwner) await syncHistory();
    addMessage(text,'user'); echoed=true;
    const requestId=Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('');
    let response;
    try {
      const r=await fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message:text,thread_id:thread||null,request_id:requestId,client_timezone:Intl.DateTimeFormat().resolvedOptions().timeZone||null,...extra})});
      if(r.status===401) { showPair(); throw Object.assign(new Error('连接已失效，请重新连接米粒。'), {noRecovery:true}); }
      if(!r.ok && r.status<500) throw Object.assign(new Error('这次请求没有完成，请稍后再试。'), {noRecovery:true});
      if(!r.ok)throw new Error('请求暂时没有完成'); response=await r.json();
    } catch (error) {
      if(error.noRecovery) throw error;
      // The original turn might still be running: recover it rather than posting twice.
      for(let i=0;i<60;i++) {
        await new Promise(resolve=>setTimeout(resolve,2000));
        const r=await fetch('/api/turns/'+requestId);
        if(r.status===404)continue;
        if(!r.ok)throw new Error('连接暂时中断，请稍后重试');
        const result=await r.json();
        if(result.status==='completed'){response=result.response;break;}
        if(result.status==='failed')throw new Error('这次没能完成，请再试一次');
      }
      if(!response)throw new Error('等待有点久，请稍后再试');
    }
    thread=response.thread_id||thread; $('choices').replaceChildren(); document.querySelector('.quick').hidden=false;
    for(const message of response.data?.messages||[]) if(message.role==='assistant'&&message.content)addMessage(message.content);
    if(response.data?.meal_card)showCard(response.data.meal_card);
    if(response.data?.meal_pick)showPick(response.data.meal_pick);
    if(response.data?.meal_accepted){const details=cards.get(response.data.meal_accepted.recommendation_id);if(details){details.open=true;details.scrollIntoView({block:'nearest'});}}
    if(response.data?.meal_method)showCard(response.data.meal_method.card,true);
  } catch(error) { if(!echoed) addMessage(text,'user'); addMessage(error.message||'米粒暂时没连上，请稍后再试。'); }
  finally { setBusy(false); }
}
$('chatForm').addEventListener('submit',event=>{event.preventDefault();if(busy)return;const text=$('message').value.trim();if(text){$('message').value='';send(text);}});
document.querySelectorAll('.quick button').forEach(button => button.addEventListener('click', () => send(button.dataset.quick)));
window.petSync();
setInterval(window.petSync, 6000);
