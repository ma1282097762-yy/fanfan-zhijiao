import { h } from './core.js?v=__APP_VERSION__';
import { api } from './api.js?v=__APP_VERSION__';
import { createPetCharacter, createShuffledPicker } from '../pet/pet-character.js?v=__APP_VERSION__&pet=2';

const KIND_WORDS = [
  '今天也要好好吃饭哦。',
  '辛苦啦，先让肚子暖和一下吧。',
  '再忙，也记得给自己留一点吃饭的时间。',
  '不用做得太复杂，吃得舒服就很好。',
  '今天的你也值得一顿热乎饭。',
  '累了就歇一歇，米粒陪你慢慢想吃什么。',
  '饭可以简单一点，照顾自己要认真一点。',
  '忙完这一阵，记得吃点喜欢的呀。',
  '给自己一顿饭的时间，慢慢充充电。',
  '不知道吃什么也没关系，米粒陪你想。',
];
let widget = null, setPetVisible = null;
export function updatePetSettings(settings) {
  if (setPetVisible) setPetVisible(settings.page_visible !== false);
}

export async function initPetWidget() {
  const canvas = h('span', {class:'pet-canvas', 'aria-hidden':'true'});
  let character = null, bubbleTimer = null, actionTimer = null, fallbackTimer = null;
  let clickAction = 0;
  const clickActions = ['wave', 'happy', 'cheer'];
  const nextWords = createShuffledPicker(KIND_WORDS);
  const fallback = h('img', {class:'pet-fallback', src:'/static/pet/mili-cutout.png', alt:'', hidden:true});
  const bubble = h('div', {class:'pet-bubble', role:'status', 'aria-live':'polite', hidden:true});
  const pet = h('button', {class:'pet-trigger', type:'button', 'aria-label':'和米粒玩，点击切换动作'}, [canvas, fallback]);
  pet.addEventListener('click', () => {
    const action = clickActions[clickAction];
    clickAction = (clickAction + 1) % clickActions.length;
    if (character) {
      character.playAction(action);
    } else {
      clearTimeout(fallbackTimer);
      fallback.classList.remove('pet-wave', 'pet-happy', 'pet-cheer');
      void fallback.offsetWidth;
      fallback.classList.add('pet-' + action);
      fallbackTimer = window.setTimeout(() => fallback.classList.remove('pet-' + action), 1400);
    }
  });
  function say(text) {
    character?.reactRandom();
    bubble.textContent = text;
    bubble.hidden = false;
    clearTimeout(bubbleTimer);
    bubbleTimer = window.setTimeout(() => { bubble.hidden = true; }, 5000);
  }
  function schedule() {
    clearTimeout(actionTimer);
    if (widget.hidden) return;
    actionTimer=window.setTimeout(()=>{
      if (!widget.hidden && !document.hidden) say(nextWords());
      schedule();
    },45000+Math.floor(Math.random()*30000));
  }
  setPetVisible = value => {
    const wasHidden=widget.hidden;
    widget.hidden=!value;
    clearTimeout(actionTimer); clearTimeout(bubbleTimer);
    if (!value) { bubble.hidden=true; return; }
    if (wasHidden) {
      const hour=new Date().getHours();
      say(hour>=17 && hour<23 ? '下班啦，今天想吃点什么呢？' : '今天想吃点什么呢？米粒陪你想。');
    }
    schedule();
  };
  widget = h('aside', {class:'page-pet', 'aria-label':'米粒小助手', hidden:true}, [bubble, pet]);
  (document.querySelector(".composer-inner") || document.body).append(widget);
  try {
    const settings = (await api.petSettings()).data;
    character = createPetCharacter(canvas);
    if (!character) { canvas.hidden = true; fallback.hidden = false; }
    updatePetSettings(settings);
  } catch { widget.hidden = true; }
}
