// 米粒由独立动作画面驱动；每次只画一帧，避免透明叠影。
const ASSET_ROOT = '/static/pet/mili-actions/';
const FRAMES = ['idle', 'blink', 'wave-a', 'wave-b', 'happy', 'thinking', 'cheer'];
const IDLE_SCENES = ['eat', 'tomato', 'rest'];
const ACTIONS = {
  wave:     {css:'is-greeting', duration:1350, frames:[[0,'wave-a'],[250,'wave-b'],[500,'wave-a'],[750,'wave-b'],[1000,'wave-a']]},
  nod:      {css:'is-nodding', duration:1200, frames:[[0,'idle'],[320,'blink'],[510,'idle']]},
  happy:    {css:'is-happy', duration:1300, frames:[[0,'happy'],[1000,'idle']]},
  shy:      {css:'is-shy', duration:1350, frames:[[0,'blink'],[1000,'idle']]},
  thinking: {css:'is-thinking', duration:1400, frames:[[0,'thinking'],[1100,'idle']]},
  cheer:    {css:'is-cheering', duration:1350, frames:[[0,'cheer'],[1000,'idle']]},
};
const ACTION_CLASSES = Object.values(ACTIONS).map(action => action.css).concat('is-petted','is-asleep','is-falling-asleep','is-waking');

// Shuffle a full set before repeating, including across the boundary of two sets.
export function createShuffledPicker(values, random = Math.random) {
  let bag = [], previous;
  return () => {
    if (!bag.length) {
      bag = values.slice();
      for (let i=bag.length-1; i>0; i--) {
        const j=Math.floor(random()*(i+1));
        [bag[i],bag[j]]=[bag[j],bag[i]];
      }
      if (bag.length>1 && bag[bag.length-1]===previous) [bag[0],bag[bag.length-1]]=[bag[bag.length-1],bag[0]];
    }
    previous=bag.pop(); return previous;
  };
}

export function createPetCharacter(container, {idleScenes=false}={}) {
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  const stage = document.createElement('span'); stage.className = 'mili-character';
  const canvas = document.createElement('canvas'); canvas.className = 'mili-character-canvas';
  canvas.width = 512; canvas.height = 512;
  const context = canvas.getContext('2d');
  if (!context) return null;
  stage.append(canvas); container.append(stage);
  const images = new Map(), nextAction = createShuffledPicker(Object.keys(ACTIONS));
  let current = 'idle', sceneFrame = null, blinkTimer = null, timers = [], disposed = false;
  let sleepPhase='awake', pendingGreeting=false;
  function paint() {
    if (disposed) return;
    const image = images.get(current);
    if (!image?.complete || !image.naturalWidth) return;
    context.clearRect(0, 0, canvas.width, canvas.height);
    context.globalAlpha = 1;
    if (sceneFrame !== null) {
      const width=image.naturalWidth/3;
      context.drawImage(image,sceneFrame*width,0,width,image.naturalHeight,0,0,512,512);
    } else if (current==='sleep' && image.naturalHeight && image.naturalWidth!==image.naturalHeight) {
      const height=512*image.naturalHeight/image.naturalWidth;
      context.drawImage(image,0,512-height,512,height);
    } else context.drawImage(image,0,0,512,512);
  }
  for (const name of FRAMES) {
    const image = new Image();
    image.onload = () => { if (current === name) paint(); };
    if (name === 'idle') image.onerror = () => { image.onerror = null; image.src = '/static/pet/mili-cutout.png'; };
    images.set(name,image);
    image.src = ASSET_ROOT + (idleScenes && (name==='idle' || name==='blink') ? 'desktop-'+name : name) + '.png';
  }
  for (const name of idleScenes ? IDLE_SCENES : []) {
    const image=new Image();
    images.set('idle-'+name+'-sheet',image);
    image.src=ASSET_ROOT+'idle-'+name+'-sheet.png';
  }
  if (idleScenes) {
    const image=new Image();
    images.set('sleep',image);
    image.src=ASSET_ROOT+'desktop-sleep.png';
  }
  const clearActions = () => { timers.forEach(clearTimeout); timers = []; clearTimeout(blinkTimer); blinkTimer = null; };
  const later = (fn, delay) => {
    const id=setTimeout(() => { timers=timers.filter(timer => timer !== id); if (!disposed) fn(); },delay);
    timers.push(id);
  };
  const show = name => { sceneFrame=null; current = images.get(name)?.naturalWidth ? name : 'idle'; paint(); };
  const showScene = (name,frame) => {
    const key='idle-'+name+'-sheet';
    if (!images.get(key)?.naturalWidth) { show('idle'); return; }
    current=key; sceneFrame=frame; paint();
  };
  const scheduleBlink = () => {
    if (disposed || reduced) return;
    blinkTimer = setTimeout(() => {
      if (disposed) return;
      show('blink');
      later(() => { show('idle'); scheduleBlink(); }, 160);
    }, 3500 + Math.random() * 2800);
  };
  const finish = delay => later(() => { show('idle'); stage.classList.remove(...ACTION_CLASSES); scheduleBlink(); },delay);
  const replayClass = name => {
    stage.classList.remove(...ACTION_CLASSES);
    void stage.offsetWidth;
    stage.classList.add(name);
  };
  function play(name) {
    if (disposed || !ACTIONS[name]) return;
    const action=ACTIONS[name]; clearActions();
    if (!reduced) replayClass(action.css);
    show(action.frames[0][1]);
    if (!reduced) for (const [time, frame] of action.frames.slice(1)) later(() => show(frame),time);
    finish(reduced ? 850 : action.duration);
  }
  function greet() {
    if (sleepPhase==='waking') { pendingGreeting=true; return; }
    clearActions(); show('idle');
    if (!reduced) replayClass('is-greeting');
    finish(1350);
  }
  function wake() {
    if (sleepPhase==='waking') return;
    const previous=sleepPhase;
    clearActions(); pendingGreeting=false;
    if (reduced || previous==='awake' || previous==='falling') {
      sleepPhase='awake'; show('idle'); stage.classList.remove(...ACTION_CLASSES); scheduleBlink(); return;
    }
    sleepPhase='waking'; replayClass('is-waking');
    later(()=>show('idle'),500);
    later(()=>{
      sleepPhase='awake'; stage.classList.remove(...ACTION_CLASSES);
      if (pendingGreeting) { pendingGreeting=false; greet(); } else scheduleBlink();
    },1100);
  }
  scheduleBlink();
  return {
    react() { play('wave'); },
    playAction(name) { play(name); },
    reactGentle() { greet(); },
    playIdleScene(name) {
      if (disposed || !IDLE_SCENES.includes(name) || !images.get('idle-'+name+'-sheet')?.naturalWidth) return false;
      clearActions(); stage.classList.remove(...ACTION_CLASSES);
      showScene(name,0);
      if (!reduced) {
        later(()=>showScene(name,1),1000);
        later(()=>showScene(name,2),2100);
        later(()=>showScene(name,1),3400);
        later(()=>showScene(name,2),4500);
      }
      finish(reduced ? 1800 : 6000);
      return true;
    },
    stopIdle() { wake(); },
    sleep(onSettled=()=>{}) {
      if (disposed || !images.get('sleep')?.naturalWidth) return false;
      clearActions(); pendingGreeting=false;
      if (reduced) {
        sleepPhase='asleep'; stage.classList.remove(...ACTION_CLASSES); show('sleep'); onSettled(); return true;
      }
      sleepPhase='falling'; replayClass('is-falling-asleep');
      later(()=>show('sleep'),600);
      later(()=>{
        sleepPhase='asleep'; stage.classList.remove(...ACTION_CLASSES);
        stage.classList.add('is-asleep'); onSettled();
      },1200);
      return true;
    },
    reactRandom() { const name=nextAction(); play(name); return name; },
    pet() { clearActions(); show('blink'); if (!reduced) replayClass('is-petted'); finish(900); },
    hover(value) { stage.classList.toggle('is-hovered',Boolean(value)); },
    dispose() { disposed=true; clearActions(); stage.remove(); },
  };
}
