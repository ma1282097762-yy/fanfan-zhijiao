import { currentUserId, sessionReady } from "./identity.js?v=__APP_VERSION__";

const PREFIX = "ja.transcript.v1:";
const MAX_ENTRIES = 160;
const RETENTION_MS = 90 * 24 * 60 * 60 * 1000;
const EXPIRING_TYPES = new Set(["user", "assistant", "system", "meal", "meal_pick"]);
const EPOCH_PREFIX = "ja.chat.epoch.v1:";
const LOCAL_CUTOFF_PREFIX = "ja.chat.local_cutoff.v1:";
const SENSITIVE_LABEL = /密码|口令|验证码|短信码|动态码|\b(?:password|passwd|pwd|otp|token|api[ _-]?key|secret|cookie|session[_-]?id|access[_-]?token|bearer)\b/i;
const SENSITIVE_VALUE = new RegExp(`(?:${SENSITIVE_LABEL.source})\\s*(?:[:：=]|是|为|\\bis\\b|\\s)\\s*\\S+`, "i");
const SENSITIVE_CODE = /(?:验证码|短信码|动态码|\botp\b)\s*(?:是|为|[:：=])?\s*\d{4,8}\b/i;
const privateEntries = new WeakSet();

let cache = null;
let cacheKey = "";

function privateUserText(entry, previous) {
  if (entry.type !== "user") return false;
  const text = String(entry.data?.text || "");
  if (SENSITIVE_VALUE.test(text) || SENSITIVE_CODE.test(text)) return true;
  const prompt = previous?.data;
  return /^\s*\d{4,8}\s*$/.test(text) && SENSITIVE_LABEL.test(
    prompt?.text || prompt?.card?.question || prompt?.card?.label || ""
  );
}

function serializedTranscript() {
  // Raw text remains available to the current tab; every storage write uses
  // the placeholder, including later updates and the quota-recovery path.
  return JSON.stringify(cache.map(entry => privateEntries.has(entry)
    ? { ...entry, data: { ...entry.data, text: "[已隐藏敏感内容]", omitted: 0, redacted: true } }
    : entry));
}

function storageKey() {
  return PREFIX + currentUserId();
}

function localCutoff() {
  try { return Number(localStorage.getItem(LOCAL_CUTOFF_PREFIX + currentUserId()) || 0); }
  catch { return 0; }
}

function beforeCutoff(entry, cutoff) {
  const timestamp = Date.parse(entry.at);
  return EXPIRING_TYPES.has(entry.type) && Number.isFinite(timestamp) && timestamp < cutoff;
}

function load() {
  const key = storageKey();
  if (cache && cacheKey === key) {
    pruneExpired();
    return cache;
  }
  cacheKey = key;
  try {
    const parsed = JSON.parse(localStorage.getItem(key) || "[]");
    cache = Array.isArray(parsed) ? parsed : [];
  } catch {
    cache = [];
  }
  pruneExpired();
  return cache;
}

function pruneExpired() {
  if (!sessionReady() || currentUserId() === "pending") return;
  const cutoff = Date.now() - RETENTION_MS;
  const retained = cache.filter(entry => {
    const timestamp = Date.parse(entry.at);
    return (!EXPIRING_TYPES.has(entry.type) || !Number.isFinite(timestamp) || timestamp >= cutoff) &&
      !beforeCutoff(entry, localCutoff());
  });
  if (retained.length !== cache.length) {
    cache = retained;
    persist();
  }
}

function persist() {
  // Never write a transcript under a session that is not confirmed yet
  // ("pending" or a uid the server no longer recognises).
  if (!sessionReady() || currentUserId() === "pending") return false;
  try {
    localStorage.setItem(cacheKey, serializedTranscript());
    return true;
  } catch {
    // Quota: keep every confirm card (they never expire) plus the most recent tail.
    const tail = cache.slice(-40);
    cache = cache.filter((e) => e.type === "confirm" || tail.includes(e));
    try {
      localStorage.setItem(cacheKey, serializedTranscript());
      return true;
    } catch {
      /* storage unavailable: transcript lives for this tab only */
      return false;
    }
  }
}

export const store = {
  historyCutoff() { return localCutoff(); },
  safeEntries() {
    load();
    return JSON.parse(serializedTranscript());
  },
  importableHistory() {
    load();
    try { if (localStorage.getItem(EPOCH_PREFIX + currentUserId()) !== null) return []; }
    catch { return []; }
    return JSON.parse(serializedTranscript()).filter(e => ['user', 'assistant', 'meal'].includes(e.type)).slice(-160);
  },
  mergeHistory(history) {
    load();
    if (!sessionReady()) return;
    const key = EPOCH_PREFIX + currentUserId();
    const epoch = String(history?.epoch || "");
    try {
      const previous = localStorage.getItem(key);
      if (previous !== null && previous !== epoch) cache = cache.filter(e => !EXPIRING_TYPES.has(e.type));
      localStorage.setItem(key, epoch);
    } catch { /* tab only */ }
    for (const entry of (history?.entries || [])) {
      if (!entry || !EXPIRING_TYPES.has(entry.type)) continue;
      if (beforeCutoff(entry, localCutoff())) continue;
      const duplicate = cache.some(local => {
        if (local.id === entry.id) {
          if (entry.type === 'meal' && entry.data?.result === '已选择') local.data.result = '已选择';
          return true;
        }
        if (String(local.id || '').startsWith('server-') || String(local.id || '').startsWith('legacy-')) return false;
        if (local.type !== entry.type) return false;
        if (entry.type === 'meal') {
          const same = !!entry.data?.card?.recommendation_id &&
            local.data?.card?.recommendation_id === entry.data.card.recommendation_id;
          if (same && entry.data?.result === '已选择') local.data.result = '已选择';
          return same;
        }
        return ['user', 'assistant'].includes(entry.type) && local.data?.text === entry.data?.text &&
          Math.abs(Date.parse(local.at) - Date.parse(entry.at)) < 300000;
      });
      if (!duplicate) cache.push(entry);
    }
    cache.sort((a, b) => (Date.parse(a.at) || 0) - (Date.parse(b.at) || 0));
    persist();
  },
  clearChat(epoch) {
    load();
    cache = cache.filter(e => !EXPIRING_TYPES.has(e.type));
    try { localStorage.setItem(EPOCH_PREFIX + currentUserId(), String(epoch || '')); } catch { /* tab only */ }
    persist();
  },
  countLocalBefore(cutoff) {
    return load().filter(e => beforeCutoff(e, cutoff)).length;
  },
  clearLocalBefore(cutoff) {
    load();
    if (!sessionReady() || !Number.isFinite(cutoff) || cutoff <= 0) throw new Error('请先确认账号和日期。');
    // Set the marker first: synced copies must not reappear on this browser.
    localStorage.setItem(LOCAL_CUTOFF_PREFIX + currentUserId(), String(Math.max(cutoff, localCutoff())));
    cache = cache.filter(e => !beforeCutoff(e, cutoff));
    if (!persist()) throw new Error('浏览器存储不可用。');
  },
  entries() {
    return load().slice();
  },
  add(entry) {
    const entries = load();
    if (privateUserText(entry, entries.at(-1))) privateEntries.add(entry);
    entries.push(entry);
    if (cache.length > MAX_ENTRIES) cache.splice(0, cache.length - MAX_ENTRIES);
    persist();
    return entry;
  },
  get(id) {
    return load().find((e) => e.id === id) || null;
  },
  update(id, patch) {
    const entry = load().find((e) => e.id === id);
    if (!entry) return null;
    Object.assign(entry.data, patch);
    persist();
    return entry;
  },
  find(predicate) {
    return load().filter(predicate);
  },
  clear() {
    load();
    cache = [];
    try {
      localStorage.removeItem(cacheKey);
    } catch {
      /* ignore */
    }
  },
  reload() {
    cache = null;
    cacheKey = "";
  },
};
