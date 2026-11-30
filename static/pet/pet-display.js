import { createPetCharacter, createShuffledPicker } from './pet-character.js?v=9';
import { createIdleScheduler } from './idle-scheduler.js?v=9';
const pet=document.getElementById('pet');
const model=document.getElementById('model');
const character=createPetCharacter(model,{idleScenes:true});
let bubbleTimer;
let lastWakeAt=0;
const nextGreeting=createShuffledPicker(['米粒来啦～','想吃点什么呀？','今天也要好好吃饭哦','我在呢，慢慢说～']);
function hideBubble() { clearTimeout(bubbleTimer); document.getElementById('petBubble').hidden=true; }
function say(text, duration=4500) {
  const bubble=document.getElementById('petBubble');
  clearTimeout(bubbleTimer); bubble.textContent=text; bubble.hidden=false;
  bubbleTimer=setTimeout(hideBubble,duration);
}
const idle=createIdleScheduler(character,{
  onScene:scene=>{ if(scene==='eat') say('米粒正在补充 Token～🍚'); },
  onWake:wasSleeping=>{
    document.getElementById('sleepMarks').hidden=true;
    if (wasSleeping) lastWakeAt=Date.now();
    hideBubble();
  },
  onSleep:()=>{ document.getElementById('sleepMarks').hidden=false; },
});
let hintTimer;
window.petHintShow = () => {
  const hint=document.getElementById('hint');
  hint.hidden=false;
  clearTimeout(hintTimer);
  hintTimer=setTimeout(()=>{ hint.hidden=true; },30000);
  idle.show();
};
window.petUserActivity = () => idle.activity();
window.petPauseIdle = () => idle.hide();
if (!character) { model.hidden=true; document.getElementById('fallback').hidden=false; }
pet.addEventListener('pointerenter',()=>character?.hover(true));
pet.addEventListener('pointerleave',()=>character?.hover(false));
pet.addEventListener('contextmenu',event=>event.preventDefault());
window.petReact = ()=>{
  idle.activity();
  character?.reactGentle();
  say(Date.now()-lastWakeAt < 2500 ? '呼～米粒睡醒啦' : nextGreeting(),2400);
  lastWakeAt=0;
};
pet.addEventListener('click',()=>{
  window.petReact();
  window.webkit?.messageHandlers?.pet?.postMessage({action:'toggleChat'});
});
