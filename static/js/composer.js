import { $ } from "./core.js?v=__APP_VERSION__";

const DEFAULT_PLACEHOLDER = "今天吃啥？也可以告诉米粒你的想法…";
const MOBILE_PLACEHOLDER = "今天吃点什么？";
const defaultPlaceholder = () => window.matchMedia("(max-width: 640px)").matches ? MOBILE_PLACEHOLDER : DEFAULT_PLACEHOLDER;

let busy = false;
let pendingChatTurns = 0;
let submitHandler = null;

export function initComposer({ onSubmit }) {
  submitHandler = onSubmit;
  const input = $("composerInput");
  input.placeholder = defaultPlaceholder();
  input.addEventListener("input", () => {
    hideComposerError();
    autoGrow();
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
      e.preventDefault();
      submit();
    }
  });
  input.addEventListener("blur", () => {
    if (!input.value) input.placeholder = defaultPlaceholder();
  });
  $("composer").addEventListener("submit", (e) => {
    e.preventDefault();
    submit();
  });
  window.addEventListener("resize", () => {
    if ([DEFAULT_PLACEHOLDER, MOBILE_PLACEHOLDER].includes(input.placeholder)) input.placeholder = defaultPlaceholder();
    autoGrow();
  });
}

export function focusComposer(placeholder = "") {
  const input = $("composerInput");
  input.placeholder = placeholder || defaultPlaceholder();
  input.focus();
}

let lastPrefill = "";

/**
 * Put an editable starter sentence in the composer, caret at the end. Never clobbers text the
 * user typed themselves (only an empty box or our own previous prefill). Returns true if filled.
 */
export function prefillComposer(text, placeholder = "") {
  const input = $("composerInput");
  const current = input.value;
  if (current.trim() && current !== lastPrefill) {
    focusComposer(placeholder);
    return false;
  }
  input.value = text;
  lastPrefill = text;
  input.placeholder = placeholder || defaultPlaceholder();
  hideComposerError();
  autoGrow();
  input.focus();
  input.setSelectionRange(text.length, text.length);
  return true;
}

export function showComposerError(text) {
  const box = $("composerError");
  box.textContent = text;
  box.hidden = false;
}

export function hideComposerError() {
  const box = $("composerError");
  box.hidden = true;
  box.textContent = "";
}

export function setComposerBusy(value) {
  busy = value;
  const send = $("btnSend");
  send.disabled = value;
  send.classList.toggle("is-loading", value);
  send.setAttribute("aria-label", value ? "正在处理上一条" : "发送");
  $("composer").setAttribute("aria-busy", String(value));
  updateQuickButtons();
}

function updateQuickButtons() {
  $("composer").querySelectorAll("[data-quick-prompt]").forEach(button => { button.disabled = busy || pendingChatTurns > 0; });
}

export function lockQuickActions() {
  pendingChatTurns += 1;
  updateQuickButtons();
  return () => { pendingChatTurns = Math.max(0, pendingChatTurns - 1); updateQuickButtons(); };
}

/** Quick actions do not replace or submit text the user has already typed. */
export async function submitQuick(text) {
  if (busy || pendingChatTurns || !submitHandler) return;
  hideComposerError();
  setComposerBusy(true);
  try { await submitHandler({ text, attachments: [] }); }
  finally { setComposerBusy(false); }
}

function autoGrow() {
  const input = $("composerInput");
  const max = window.innerHeight < 700 ? 132 : 180;
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, max)}px`;
}

async function submit() {
  const input = $("composerInput");
  const text = input.value.trim();
  if (busy) {
    showComposerError("上一条还在处理，稍等一下再发。");
    return;
  }
  if (!text) {
    showComposerError("先输入点内容再发送。");
    input.focus();
    return;
  }
  hideComposerError();
  input.value = "";
  input.placeholder = defaultPlaceholder();
  autoGrow();
  setComposerBusy(true);
  try {
    await submitHandler({ text, attachments: [] });
  } finally {
    setComposerBusy(false);
  }
}
