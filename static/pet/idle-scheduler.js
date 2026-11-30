import { createShuffledPicker } from './pet-character.js?v=9';

// Only pet/chat activity resets this timer; we do not monitor general computer use.
export function createIdleScheduler(character, {random=Math.random, setTimer=setTimeout, clearTimer=clearTimeout, onScene=()=>{}, onWake=()=>{}, onSleep=()=>{}}={}) {
  const next=createShuffledPicker(['eat','tomato','rest'],random);
  let timer=null, sleepTimer=null, active=false, sleeping=false;
  function schedule() {
    clearTimer(timer);
    if (!active || sleeping) return;
    const delay=30000+Math.floor(random()*30001);
    timer=setTimer(()=>{
      timer=null;
      if (!active || sleeping) return;
      const scene=next();
      if (character?.playIdleScene(scene)) onScene(scene);
      schedule();
    },delay);
  }
  function reset() {
    clearTimer(timer); clearTimer(sleepTimer);
    const wasSleeping=sleeping;
    sleeping=false; character?.stopIdle(); onWake(wasSleeping);
    schedule();
    sleepTimer=setTimer(()=>{
      sleepTimer=null;
      if (!active) return;
      sleeping=true; clearTimer(timer); timer=null;
      onWake(false);
      if (!character?.sleep(()=>{ if(active && sleeping) onSleep(); })) {
        sleeping=false; schedule();
      }
    },180000);
  }
  return {
    show() { active=true; reset(); },
    activity() { if (active) reset(); },
    hide() { active=false; clearTimer(timer); clearTimer(sleepTimer); timer=null; sleepTimer=null; sleeping=false; character?.stopIdle(); onWake(false); },
  };
}
