import { initSchedules } from "./schedules.js?v=__APP_VERSION__";
import { initMealSettings } from "./meal-settings.js?v=__APP_VERSION__&pet=3";
import { initAccount } from "./account.js?v=__APP_VERSION__";
import { initSidebar } from "./sidebar.js?v=__APP_VERSION__";
import { initPetWidget } from "./pet-widget.js?v=__APP_VERSION__&pet=3";
import { loadFavorites, resetFavorites } from "./favorites.js?v=__APP_VERSION__";
import { $, h, DEBUG, VERSION, toast } from "./core.js?v=__APP_VERSION__";
import { api } from "./api.js?v=__APP_VERSION__";
import { currentUserId, ensureSession } from "./identity.js?v=__APP_VERSION__";
import { store } from "./store.js?v=__APP_VERSION__";
import { initThread } from "./thread.js?v=__APP_VERSION__";
import { initComposer, focusComposer, submitQuick } from "./composer.js?v=__APP_VERSION__&mobile=2";
import { initDrawer, loadProfile, resetDrawer } from "./drawer.js?v=__APP_VERSION__";
import {
  sendComposer,
  askMemory,
  restoreTranscript,
  showHero,
  resetThread,
  loadProactive,
  noteProfileEdited,
  revealHistoryEntry,
  showFavoriteRecipe,
} from "./flows.js?v=__APP_VERSION__&image=3";

let health = null;
let lastUserId = currentUserId();

function badge(text, cls = "") {
  return h("span", { class: `badge${cls ? ` ${cls}` : ""}` }, [h("span", { class: "dot", "aria-hidden": "true" }), text]);
}

function renderDebugBadges() {
  if (!DEBUG) return;
  const box = $("debugBadges");
  box.replaceChildren();
  if (!health) {
    box.append(badge("服务离线", "is-off"), badge(`ui ${VERSION}`), badge(`user ${currentUserId()}`));
    return;
  }
  const fast = health.fast || (health.routing && health.routing.fast) || {};
  const strong = health.strong || (health.routing && health.routing.strong) || {};
  box.append(
    badge(
      `llm ${health.llm || "?"} · fast ${fast.provider || "?"}/${fast.model || "?"} · strong ${strong.provider || "?"}/${strong.model || "?"}`,
      health.llm === "live" ? "is-live" : "is-mock"
    ),
    badge(`api ${health.version || "?"} · ui ${VERSION}`),
    badge(`user ${currentUserId()}`)
  );
}

async function loadHealth() {
  try {
    health = await api.health();
  } catch {
    health = null;
  }
  renderDebugBadges();
}

function startConversation() {
  if (!restoreTranscript()) showHero();
  loadProactive();
}

function onUserChange() {
  const uid = currentUserId();
  if (uid === lastUserId) return;
  lastUserId = uid;
  store.reload();
  resetThread();
  resetDrawer();
  startConversation();
  renderDebugBadges();
  toast("已切换账号，档案和对话记录随之切换");
}

function onClearLocal() {
  store.clear();
  resetThread();
  showHero();
  toast("已清除这台设备上的对话记录");
  focusComposer();
}

async function boot() {
  if (DEBUG) document.body.classList.add("is-debug");
  initThread();
  initSchedules();
  initMealSettings({ onLocalClear: () => {
    resetThread();
    if (!restoreTranscript()) showHero();
  }, onClear: (epoch) => {
    resetFavorites();
    api.resetChatThread();
    store.clearChat(epoch);
    resetThread();
    showHero();
  } });
  initAccount();
  initSidebar({ onHistory: revealHistoryEntry, onFavorite: showFavoriteRecipe });
  initComposer({ onSubmit: sendComposer });
  initPetWidget();
  document.querySelectorAll("[data-quick-prompt]").forEach(button => {
    button.addEventListener("click", () => submitQuick(button.dataset.quickPrompt));
  });
  initDrawer({ onUserChange, onProfileEdited: noteProfileEdited, onClearLocal });
  $("btnMemory").addEventListener("click", () => askMemory());

  try {
    await ensureSession();
    try {
      let history = await api.chatHistory();
      const oldEntries = store.importableHistory();
      if (!history.data.epoch && oldEntries.length) {
        await api.importChatHistory(history.data.epoch, oldEntries);
        history = await api.chatHistory();
      }
      store.mergeHistory(history.data);
    } catch {
      toast("聊天记录暂时无法同步，本机记录仍可查看。");
    }
    try { await loadFavorites(); } catch { /* sidebar can retry on demand */ }
  } catch {
    /* requests retry the session themselves */
  }
  onUserChange();
  const healthReady = loadHealth();
  loadProfile();
  await Promise.race([healthReady, new Promise((resolve) => window.setTimeout(resolve, 1500))]);
  startConversation();
  if (window.matchMedia("(pointer: fine)").matches) focusComposer();
}

boot();
