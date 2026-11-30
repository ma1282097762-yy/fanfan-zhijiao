import { api } from './api.js?v=__APP_VERSION__';
import { currentUserId } from './identity.js?v=__APP_VERSION__';

let owner = '', items = [], loaded = false;
let pending = null;
let revision = 0;
let generation = 0;
const mutations = new Set();

export function favoriteItems() { return owner === currentUserId() ? items.slice() : []; }
export function isFavorite(id) { return favoriteItems().some(item => item.recommendation_id === id); }

function notify() { window.dispatchEvent(new CustomEvent('meal-favorites-updated')); }

export async function loadFavorites(force = false) {
  const uid = currentUserId();
  if (uid !== owner) { owner = uid; items = []; loaded = false; pending = null; revision++; generation++; }
  if (loaded && !force) return favoriteItems();
  if (pending) return pending;
  const queryRevision = revision;
  const request = (async () => {
    const response = await api.favorites();
    if (uid !== currentUserId() || uid !== owner) return [];
    if (queryRevision !== revision) return favoriteItems();
    items = Array.isArray(response.data?.favorites) ? response.data.favorites : [];
    loaded = true;
    notify();
    return favoriteItems();
  })();
  pending = request;
  try { return await request; } finally { if (pending === request) pending = null; }
}

export async function toggleFavorite(card) {
  const uid = currentUserId();
  const id = card.recommendation_id;
  const key = uid + ':' + id;
  if (mutations.has(key)) throw new Error('正在更新收藏，请稍等。');
  mutations.add(key);
  try {
    const loading = loadFavorites();
    const startedGeneration = generation;
    await loading;
    if (uid !== currentUserId() || generation !== startedGeneration) throw new Error('账号或记录状态已变化，请重试。');
    if (isFavorite(id)) {
      await api.removeFavorite(id);
      if (uid !== currentUserId() || uid !== owner || generation !== startedGeneration) throw new Error('账号或记录状态已变化，请重试。');
      revision++;
      items = items.filter(item => item.recommendation_id !== id);
    } else {
      const result = await api.addFavorite(card.round_id, id);
      if (uid !== currentUserId() || uid !== owner || generation !== startedGeneration) throw new Error('账号或记录状态已变化，请重试。');
      revision++;
      items = [result.data.favorite, ...items.filter(item => item.recommendation_id !== id)];
    }
    notify();
  } finally { mutations.delete(key); }
}

export function resetFavorites() { owner = ''; items = []; loaded = false; pending = null; revision++; generation++; notify(); }
