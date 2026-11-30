import { $, toast } from "./core.js?v=__APP_VERSION__";
import { api, friendlyError } from "./api.js?v=__APP_VERSION__";
import { store } from "./store.js?v=__APP_VERSION__";
import { updatePetSettings } from "./pet-widget.js?v=__APP_VERSION__&pet=3";

export function initMealSettings({ onClear = () => {}, onLocalClear = () => {} } = {}) {
  const panel = $("mealSettings"), status = $("mealSettingsStatus"), form = $("mealSettingsForm");
  const split = (value) => value.split(/[,，、\n]/).map((x) => x.trim()).filter(Boolean);
  const showError = (err) => { status.textContent = err.message || friendlyError(err).text; };
  $("btnMealSettings").addEventListener("click", async () => {
    panel.showModal(); status.textContent = "正在读取饮食设置…";
    try {
      const profile = (await api.mealProfile()).data.profile || {};
      $("mealPeople").value = profile.household_size || "";
      $("mealDislikes").value = (profile.dislikes || []).join("，");
      $("mealTaste").value = profile.taste || "不辣";
      const pet = (await api.petSettings()).data;
      $("petPageVisible").checked = pet.page_visible;
      $("petDesktopVisible").checked = pet.desktop_visible;
      $("petSettingsStatus").textContent = '';
      status.textContent = "";
    } catch (err) { showError(err); }
  });
  $("btnMealSettingsClose").addEventListener("click", () => panel.close());
  panel.addEventListener("close", () => $("btnMealSettings").focus());
  panel.addEventListener("click", (e) => { if (e.target === panel) panel.close(); });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const button = form.querySelector("button[type=submit]"); button.disabled = true;
    try {
      await api.saveMealProfile({ household_size: Number($("mealPeople").value), dislikes: split($("mealDislikes").value), taste: $("mealTaste").value.trim() });
      status.textContent = "饮食设置已保存。"; toast("饮食设置已保存");
    } catch (err) { showError(err); }
    finally { button.disabled = false; }
  });
  $("mealClear").addEventListener("click", async () => {
    if (!window.confirm("同步聊天、菜品摘要、饮食设置、推荐记录和收藏删了就找不回，确定吗？账号和其他功能数据会保留。")) return;
    try {
      const result = await api.clearMealData();
      onClear(result.data.epoch);
      $("mealPeople").value = ""; $("mealDislikes").value = ""; $("mealTaste").value = "不辣";
      status.textContent = "已清空聊天、菜品摘要、饮食设置、推荐记录和收藏。";
    } catch (err) { showError(err); }
  });
  $("clearOldLocalChat").addEventListener("click", () => {
    const date = $("localChatCutoff").value;
    const cutoff = Date.parse(date + 'T00:00:00');
    if (!date || !Number.isFinite(cutoff)) { status.textContent = '请先选择日期。'; return; }
    const count = store.countLocalBefore(cutoff);
    if (!window.confirm(`将从这台浏览器清除 ${date} 之前的 ${count} 条聊天记录，保留当天及服务器记录。确定吗？`)) return;
    try {
      store.clearLocalBefore(cutoff);
      onLocalClear();
      status.textContent = `已从本机清理 ${date} 之前的 ${count} 条聊天记录。`;
    } catch { status.textContent = '未能清理，请检查浏览器存储是否可用。'; }
  });
  for (const [id, key] of [['petPageVisible','page_visible'], ['petDesktopVisible','desktop_visible']]) {
    $(id).addEventListener('change', async event => {
      const input = event.currentTarget, wanted = input.checked;
      input.disabled = true;
      try {
        const result = await api.savePetSettings({[key]:wanted});
        const settings = result.data;
        updatePetSettings(settings);
        if (key === 'desktop_visible' && wanted) {
          $('petSettingsStatus').textContent = '正在检查桌面米粒的连接…';
          let connected=false;
          for (let attempt=0; attempt<4 && !connected; attempt++) {
            if (attempt) await new Promise(resolve=>window.setTimeout(resolve,1000));
            try { connected=Boolean((await api.petDesktopStatus()).data.connected); } catch { break; }
          }
          $('petSettingsStatus').textContent = connected
            ? '桌面米粒已连接，正在显示。'
            : result.desktop_launch === 'started'
              ? '已尝试启动桌宠；若未显示，请获取连接码，在桌宠里连接当前账号。'
              : '设置已保存。请先启动 Mac 桌宠，再用连接码连接当前账号。';
        } else $('petSettingsStatus').textContent = '米粒的显示设置已保存。';
      } catch (err) { input.checked = !wanted; $('petSettingsStatus').textContent = err.message || '设置没保存成功，请再试一次。'; }
      finally { input.disabled = false; }
    });
  }
  $('petPair').addEventListener('click', async event => {
    const button = event.currentTarget; button.disabled = true;
    try {
      const result = await api.petPair();
      $('petSettingsStatus').textContent = `连接码：${result.data.code}（3 分钟内在本机桌宠输入，请勿分享）`;
    } catch (err) { $('petSettingsStatus').textContent = err.message || '连接码暂时无法生成，请稍后再试。'; }
    finally { button.disabled = false; }
  });
}
