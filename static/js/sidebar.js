import { $, h } from './core.js?v=__APP_VERSION__';
import { ensureSession, isRegistered } from './identity.js?v=__APP_VERSION__';
import { store } from './store.js?v=__APP_VERSION__';
import { loadFavorites, favoriteItems, isFavorite, toggleFavorite } from './favorites.js?v=__APP_VERSION__';
import { api } from './api.js?v=__APP_VERSION__';
import { groupMealHistory, weekEnd } from './history-groups.js?v=__APP_VERSION__';

export function initSidebar({ onHistory, onFavorite }) {
  const panel = $('sidebarPanel'), content = $('sidebarContent');
  let tab = 'history';
  function activeTab() {
    $('sidebarHistory').setAttribute('aria-pressed', String(tab === 'history'));
    $('sidebarFavorites').setAttribute('aria-pressed', String(tab === 'favorites'));
  }
  function dateText(value) {
    const date = new Date(value);
    return Number.isFinite(date.getTime()) ? date.toLocaleString('zh-CN', {month:'numeric', day:'numeric', hour:'2-digit', minute:'2-digit'}) : '';
  }
  async function showHistory() {
    let archive=[], syncFailed=false;
    try {
      const result=await api.chatHistory();
      if (tab !== 'history' || !panel.open) return;
      store.mergeHistory(result.data);
      archive=result.data?.meal_archive || [];
    } catch { syncFailed=true; }
    if (tab !== 'history' || !panel.open) return;
    const groups=groupMealHistory(store.safeEntries(),archive,new Date(),store.historyCutoff());
    if (!groups.length) { content.replaceChildren(h('p', {class:'sidebar-empty', text:syncFailed ? '暂时无法读取同步记录，请稍后再试。' : '还没有聊天记录。来和米粒说说今天想吃什么吧！'})); return; }
    const heading = h('p', {class:'sidebar-note', text:syncFailed ? '同步暂时不可用，下面是本机记录。' : '一个月内按天整理，更早的按周汇总；聊天原文保留 90 天。'});
    const list=h('div',{class:'sidebar-list'});
    const shortDate = value => value.replace(/^(\d{4})-(\d{2})-(\d{2})$/, (_, y, m, d) => `${y}.${Number(m)}.${Number(d)}`);
    const mealText = meal => (meal.kind==='reported'?'吃过':'选中过')+(meal.meal ? `（${meal.meal}）` : '')+'：'+meal.name;
    const openEntry = entry => { if(entry){panel.close();onHistory(entry.id);} };
    for (const group of groups) {
      if (group.kind==='day') {
        const day=group.days[0], entry=day.entries[0];
        const preview=day.meals.length ? day.meals.slice(0,3).map(mealText).join(' · ') : (entry?.data?.text || '菜品记录');
        const row=h(entry?'button':'div', {type:entry?'button':null, class:'sidebar-history-item', ...(entry?{onClick:()=>openEntry(entry)}:{})}, [
          h('span',{class:'sidebar-item-title',text:shortDate(day.date)}),
          h('span',{class:'sidebar-item-meta',text:preview}),
        ]);
        list.append(row); continue;
      }
      const details=h('details',{class:'sidebar-week'});
      details.append(h('summary',{class:'sidebar-week-title',text:`${shortDate(group.start)} — ${shortDate(weekEnd(group.start))}`}));
      for(const day of group.days) {
        if(!day.meals.length) continue;
        const entry=day.entries[0], label=day.meals.map(mealText).join(' · ');
        details.append(h(entry?'button':'div',{type:entry?'button':null,class:'sidebar-history-item',...(entry?{onClick:()=>openEntry(entry)}:{})},[
          h('span',{class:'sidebar-item-title',text:shortDate(day.date)}),
          h('span',{class:'sidebar-item-meta',text:label}),
        ]));
      }
      const anchor=group.days.flatMap(day=>day.entries)[0];
      if(anchor) details.append(h('button',{type:'button',class:'sidebar-history-item sidebar-week-link',text:'回到这周的聊天',onClick:()=>openEntry(anchor)}));
      else details.append(h('p',{class:'sidebar-note',text:'仅保留菜品摘要，聊天原文已超过 90 天。'}));
      list.append(details);
    }
    content.replaceChildren(heading,list);
  }
  function showFavorites() {
    const favorites = favoriteItems();
    if (!favorites.length) { content.replaceChildren(h('p', {class:'sidebar-empty', text:'还没有收藏。选好菜后，点菜谱下方的星星就能收进来。'})); return; }
    const list = h('div', {class:'sidebar-list'});
    for (const item of favorites) {
      const remove = h('button', {type:'button', class:'sidebar-favorite-remove', 'aria-label':`取消收藏${item.recipe?.name || '菜谱'}`, text:'★',
        onClick:async () => {
          remove.disabled = true;
          try { await toggleFavorite(item); }
          catch (err) { $('sidebarError').textContent = err.message || '暂时无法取消收藏，请重试。'; }
          finally { remove.disabled = false; }
        }});
      list.append(h('div', {class:'sidebar-favorite-item'}, [
        h('button', {type:'button', class:'sidebar-favorite-open', onClick:() => { panel.close(); onFavorite(item); }}, [
          h('span', {class:'sidebar-item-title', text:item.recipe?.name || '收藏的菜谱'}),
          h('span', {class:'sidebar-item-meta', text:[item.meal, dateText(item.saved_at)].filter(Boolean).join(' · ')}),
        ]), remove,
      ]));
    }
    content.replaceChildren(h('p', {class:'sidebar-note', text:'收藏不会自动过期。登录账号后可长期保存；点菜名可查看做法和买菜清单。'}), h('p', {id:'sidebarError', class:'sidebar-error', role:'status'}), list);
  }
  async function render() {
    activeTab();
    if (tab === 'history') { await showHistory(); return; }
    content.replaceChildren(h('p', {class:'sidebar-note', text:'正在找你的收藏…'}));
    try { await loadFavorites(true); if (tab === 'favorites' && panel.open) showFavorites(); }
    catch { if (tab === 'favorites') content.replaceChildren(h('p', {class:'sidebar-error', text:'暂时无法读取收藏，请稍后再试。'})); }
  }
  $('btnSidebar').addEventListener('click', async () => {
    panel.showModal();
    content.replaceChildren(h('p', {class:'sidebar-note', text:'正在加载…'}));
    try {
      await ensureSession();
      $('sidebarAccount').textContent = isRegistered() ? '已登录 · 账号设置' : '访客 · 登录 / 注册';
      await render();
    } catch { content.replaceChildren(h('p', {class:'sidebar-error', text:'暂时无法确认账号，请稍后再试。'})); }
  });
  $('btnSidebarClose').addEventListener('click', () => panel.close());
  panel.addEventListener('click', event => { if (event.target === panel) panel.close(); });
  panel.addEventListener('close', () => $('btnSidebar').focus());
  $('sidebarHistory').addEventListener('click', () => { tab = 'history'; return render(); });
  $('sidebarFavorites').addEventListener('click', () => { tab = 'favorites'; return render(); });
  $('sidebarAccount').addEventListener('click', () => { panel.close(); $('btnAccount').click(); });
  window.addEventListener('meal-favorites-updated', () => {
    document.querySelectorAll('.meal-favorite').forEach(button => {
      const active = isFavorite(button.dataset.favoriteId);
      button.setAttribute('aria-pressed', String(active));
      button.setAttribute('aria-label', active ? '取消收藏这道菜' : '收藏这道菜');
      button.textContent = active ? '★ 已收藏' : '☆ 收藏';
    });
    if (panel.open && tab === 'favorites') showFavorites();
  });
}
