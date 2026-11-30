import { $, toast } from "./core.js?v=__APP_VERSION__";
import { ensureSession, isRegistered, switchAccount } from "./identity.js?v=__APP_VERSION__";

export function initAccount() {
  const panel = $("accountPanel"), form = $("accountForm"), status = $("accountStatus");
  const reset = $("resetForm"), model = $("modelForm");
  let providers = [], pendingUser = "";
  async function api(path, method, body) {
    const res = await fetch("/api/account/" + path, {method, credentials:"same-origin",
      headers: body ? {"Content-Type":"application/json"} : {}, body: body ? JSON.stringify(body) : undefined});
    const data = await res.json();
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "操作失败，请检查输入后重试。");
    return data;
  }
  function mode(view) {
    form.hidden = $("guestAccountHelp").hidden = view !== "login";
    reset.hidden = view !== "reset";
    $("signedAccount").hidden = view !== "signed";
    $("recoveryResult").hidden = view !== "code";
  }
  function showCode(code, uid = "") {
    pendingUser = uid;
    $("issuedRecovery").value = code;
    status.textContent = "";
    mode("code");
  }
  async function loadModel() {
    const data = await api("model", "GET");
    providers = data.providers;
    model.reset();
    model.elements.provider.replaceChildren(...providers.map(p => new Option(p.label, p.id)));
    model.elements.provider.value = data.provider || providers[0].id;
    model.elements.model.value = data.model || providers[0].model;
    $("modelState").textContent = data.provider
      ? "已配置 " + data.model + (data.image_configured ? " 和菜谱配图" : "") + "。保存会替换当前整套配置。"
      : "请填写服务商签发的 Key。模型调用计入你的服务商账户。";
    $("deleteModel").hidden = !data.provider;
  }
  async function emailState() {
    const data = await api("email-status", "GET");
    $("emailState").textContent = data.email;
  }
  $("btnAccount").addEventListener("click", async () => {
    panel.showModal(); status.textContent = "";
    try { await ensureSession(); } catch { /* Login can recover an expired session. */ }
    $("accountState").textContent = isRegistered() ? "个人账号与模型配置" : "登录后使用自己的 API Key 聊天。";
    mode(isRegistered() ? "signed" : "login");
    if (isRegistered()) {
      try { await Promise.all([loadModel(), emailState()]); } catch (err) { status.textContent = err.message; }
    }
  });
  $("forgotPassword").onclick = () => { reset.reset(); reset.elements.email.value = $("accountEmail").value; status.textContent = ""; mode("reset"); };
  $("backToLogin").onclick = () => { reset.reset(); status.textContent = ""; mode("login"); };
  $("recoveryDone").onclick = () => { $("issuedRecovery").value = ""; if (pendingUser) switchAccount(pendingUser); else mode("signed"); };
  panel.addEventListener("close", () => {
    form.reset(); reset.reset(); model.reset(); $("issuedRecovery").value = "";
    if (pendingUser) switchAccount(pendingUser);
  });
  model.elements.provider.onchange = () => {
    model.elements.key.value = "";
    model.elements.model.value = providers.find(p => p.id === model.elements.provider.value).model;
  };
  async function perform(button, action) {
    button.disabled = true;
    try { await action(); } catch (err) { status.textContent = err.message; }
    finally { button.disabled = false; }
  }
  reset.onsubmit = e => {
    e.preventDefault();
    perform(e.submitter, async () => {
      const data = await api("reset-password", "POST", Object.fromEntries(new FormData(reset)));
      reset.reset(); showCode(data.data.recovery_code, data.data.user_id);
    });
  };
  model.onsubmit = e => {
    e.preventDefault();
    perform(e.submitter, async () => {
      await api("model", "PUT", Object.fromEntries(new FormData(model)));
      await loadModel(); status.textContent = "已保存，可以开始聊天。";
    });
  };
  $("deleteModel").onclick = e => {
    if (window.confirm("删除此账号保存的模型与配图密钥？")) perform(e.currentTarget, async () => {
      await api("model", "DELETE"); await loadModel(); status.textContent = "配置已删除。";
    });
  };
  $("rotateRecovery").onclick = e => {
    if (window.confirm("生成新恢复码后，旧码会失效。继续吗？")) perform(e.currentTarget, async () =>
      showCode((await api("recovery-code", "POST")).recovery_code));
  };
  $("btnAccountClose").addEventListener("click", () => panel.close());
  panel.addEventListener("click", e => { if (e.target === panel) panel.close(); });
  panel.addEventListener("close", () => $("btnAccount").focus());
  form.addEventListener("submit", async e => {
    e.preventDefault();
    const action = e.submitter?.value || "login";
    const email = $("accountEmail").value.trim(), password = $("accountPassword").value;
    if (action === "login" && !isRegistered() && !window.confirm("登录会切换账号。当前访客记录不会合并，切换后可能无法再找回；如需保留，请先为当前访客注册账号。继续登录吗？")) return;
    const buttons = [...form.querySelectorAll("button")]; buttons.forEach(b => b.disabled = true);
    status.textContent = action === "login" ? "正在登录…" : "正在注册…";
    try {
      const payload = {email, password};
      const response = await fetch(`/api/account/${action}`, {method:"POST", credentials:"same-origin",
        headers:{"Content-Type":"application/json"}, body:JSON.stringify(payload)});
      const data = await response.json();
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "请检查邮箱和密码后重试。");
      $("accountPassword").value = "";
      if (data.data.recovery_code) showCode(data.data.recovery_code, data.data.user_id);
      else switchAccount(data.data.user_id);
    } catch (err) { status.textContent = err.message || "暂时无法连接，请稍后再试。"; }
    finally { buttons.forEach(b => b.disabled = false); }
  });
  $("accountLogout").addEventListener("click", async () => {
    try {
      const response = await fetch("/api/account/logout", {method:"POST", credentials:"same-origin"});
      if (!response.ok) throw new Error();
      switchAccount("");
    } catch { toast("退出失败，请稍后重试"); }
  });
}
