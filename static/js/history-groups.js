// Calendar grouping is local to the viewer; archive dates were recorded in the
// user's device time zone when possible. No raw messages are altered here.
const pad = n => String(n).padStart(2,'0');
function key(date) { return `${date.getFullYear()}-${pad(date.getMonth()+1)}-${pad(date.getDate())}`; }
function fromKey(value) {
  const m=/^(\d{4})-(\d{2})-(\d{2})$/.exec(String(value || ''));
  if (!m) return null;
  const date=new Date(Number(m[1]),Number(m[2])-1,Number(m[3]),12);
  return key(date)===value ? date : null;
}
function previousMonth(now) {
  const max = new Date(now.getFullYear(),now.getMonth(),0).getDate();
  return new Date(now.getFullYear(),now.getMonth()-1,Math.min(now.getDate(),max));
}
function monday(date) {
  const d=new Date(date.getFullYear(),date.getMonth(),date.getDate(),12);
  d.setDate(d.getDate()-(d.getDay()+6)%7); return d;
}
export function groupMealHistory(entries, archive, now=new Date(), cutoff=0) {
  const threshold=key(previousMonth(now));
  const groups=new Map();
  function dayFor(dayKey) {
    const date=fromKey(dayKey); if(!date) return null;
    if(cutoff && new Date(date.getFullYear(),date.getMonth(),date.getDate()).getTime()<cutoff) return null;
    const recent=dayKey>=threshold, start=recent ? dayKey : key(monday(date));
    const id=(recent?'day:':'week:')+start;
    if(!groups.has(id)) groups.set(id,{id,kind:recent?'day':'week',start,days:new Map()});
    const group=groups.get(id);
    if(!group.days.has(dayKey)) group.days.set(dayKey,{date:dayKey,entries:[],meals:[]});
    return group.days.get(dayKey);
  }
  for(const entry of entries || []) {
    if(entry?.type!=='user' || !entry.data?.text) continue;
    const date=new Date(entry.at); if(!Number.isFinite(date.getTime())) continue;
    dayFor(key(date))?.entries.push(entry);
  }
  for(const item of archive || []) {
    if(!item || !['reported','selected'].includes(item.kind) || typeof item.name!=='string' || !item.name.trim()) continue;
    const day=dayFor(item.date); if(!day) continue;
    if(!day.meals.some(x=>x.kind===item.kind && x.name===item.name && x.meal===(item.meal || ''))) {
      day.meals.push({kind:item.kind,name:item.name,meal:item.meal || ''});
    }
  }
  return [...groups.values()].sort((a,b)=>b.start.localeCompare(a.start)).map(group=>({
    ...group,days:[...group.days.values()].sort((a,b)=>b.date.localeCompare(a.date)),
  }));
}
export function weekEnd(start) { const d=fromKey(start); if(!d)return start; d.setDate(d.getDate()+6); return key(d); }
