/**
 * PWA 與離線同步模組：
 * - Service Worker 註冊與新版本提示
 * - 「安裝 App」按鈕（Android Chrome / 桌機 Chrome、Edge）
 * - 離線檢視 / 待上傳佇列狀態列
 * - 自動同步待傳佇列（IndexedDB outbox → 車庫主機）
 * - 主畫面長按捷徑動作
 */

import { api } from "../api.js";
import {
  listOutbox,
  removeOutboxItem,
  markOutboxItemFailed,
  resetFailedOutboxItems,
  clearFailedOutboxItems,
} from "../offlineStore.js";
import { icon } from "../icons.js";
import { showToast } from "./toast.js";

let deferredInstallPrompt = null;
let onReconnectCallback = null;
let isOffline = false;
let lastCachedAt = null;
let isSyncing = false;

export function initPwa({ onReconnect } = {}) {
  onReconnectCallback = onReconnect || null;
  registerServiceWorker();
  initInstallButton();
  initConnectivityAndSync();
  requestPersistentStorage();
}

// ---------- Service Worker ----------
function registerServiceWorker() {
  if (!("serviceWorker" in navigator)) return;
  if (!window.isSecureContext) return;

  const hadController = !!navigator.serviceWorker.controller;

  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js", { scope: "/", type: "module" }).catch((err) => {
      console.warn("[PWA] Service Worker 註冊失敗：", err);
    });
  });

  // 接收來自 Service Worker（例如 Android Background Sync 觸發）的同步通知
  navigator.serviceWorker.addEventListener("message", (event) => {
    const data = event.data || {};
    if (data.type === "TRIGGER_OUTBOX_SYNC") {
      syncOutbox({ silent: true });
    } else if (data.type === "OUTBOX_SYNCED") {
      refreshBanner();
      if (onReconnectCallback) onReconnectCallback();
    }
  });

  let notified = false;
  navigator.serviceWorker.addEventListener("controllerchange", () => {
    if (!hadController || notified) return;
    notified = true;
    showUpdateBar();
  });
}

function showUpdateBar() {
  if (document.getElementById("pwa-update-bar")) return;
  const bar = document.createElement("div");
  bar.id = "pwa-update-bar";
  bar.className = "pwa-update-bar";
  bar.setAttribute("role", "status");
  bar.innerHTML = `
    <span>系統已更新到新版本</span>
    <button type="button" class="btn btn-sm btn-primary">重新整理</button>
  `;
  bar.querySelector("button").addEventListener("click", () => window.location.reload());
  document.body.appendChild(bar);
}

// ---------- 安裝 App（Android Chrome / 桌機 Chrome、Edge） ----------
function initInstallButton() {
  const btn = document.getElementById("btn-install-app");
  if (!btn) return;

  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    deferredInstallPrompt = e;
    btn.classList.remove("hidden");
  });

  btn.addEventListener("click", async () => {
    if (!deferredInstallPrompt) return;
    deferredInstallPrompt.prompt();
    const { outcome } = await deferredInstallPrompt.userChoice;
    deferredInstallPrompt = null;
    btn.classList.add("hidden");
    if (outcome === "accepted") showToast("已安裝，可從手機桌面開啟", "success");
  });

  window.addEventListener("appinstalled", () => {
    deferredInstallPrompt = null;
    btn.classList.add("hidden");
  });
}

// ---------- 離線檢視與待傳佇列狀態列 ----------
function formatCachedAt(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n) => String(n).padStart(2, "0");
  const today = new Date();
  const sameDay = d.toDateString() === today.toDateString();
  const time = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  return sameDay ? `今天 ${time}` : `${d.getMonth() + 1}/${d.getDate()} ${time}`;
}

async function refreshBanner() {
  const banner = document.getElementById("offline-banner");
  const textEl = document.getElementById("offline-banner-text");
  const retryBtn = document.getElementById("btn-offline-retry");
  if (!banner || !textEl) return;

  document.body.classList.toggle("is-offline", isOffline);

  const items = await listOutbox();
  const pendingItems = items.filter((i) => i.status !== "failed");
  const failedItems = items.filter((i) => i.status === "failed");

  if (isSyncing) {
    if (pendingItems.length > 0) {
      textEl.textContent = `正在將手機暫存的 ${pendingItems.length} 筆資料上傳至車庫主機...`;
      if (retryBtn) retryBtn.disabled = true;
      banner.classList.remove("hidden");
    }
    return;
  }

  if (retryBtn) retryBtn.disabled = false;

  if (failedItems.length > 0) {
    const firstErr = failedItems[0].error || "資料驗證失敗";
    textEl.textContent = `有 ${failedItems.length} 筆離線資料同步失敗（${firstErr}），可點右側重試或按 Shift+點擊清除失敗項目`;
    if (retryBtn) {
      retryBtn.innerHTML = `${icon("refresh", 14)} 重試同步`;
      retryBtn.title = "重試失敗項目（按住 Shift 點擊可清除失敗項目）";
    }
    banner.classList.remove("hidden");
    return;
  }
  if (retryBtn) retryBtn.title = "";

  if (isOffline) {
    const when = formatCachedAt(lastCachedAt);
    if (pendingItems.length > 0) {
      textEl.textContent = `離線模式：手機已暫存 ${pendingItems.length} 筆待上傳資料（筆電開機後將自動同步）`;
    } else if (when) {
      textEl.textContent = `離線模式：車庫主機未連線，顯示 ${when} 的資料（仍可離線新增保養、更新里程與庫存）`;
    } else {
      textEl.textContent = "離線模式：車庫主機未連線（仍可離線新增保養、更新里程與庫存，筆電開機後自動上傳）";
    }
    if (retryBtn) retryBtn.innerHTML = `${icon("refresh", 14)} 連線同步`;
    banner.classList.remove("hidden");
    return;
  }

  if (pendingItems.length > 0) {
    textEl.textContent = `手機有 ${pendingItems.length} 筆待上傳資料，可點右側立即同步至車庫主機`;
    if (retryBtn) retryBtn.innerHTML = `${icon("refresh", 14)} 立即同步`;
    banner.classList.remove("hidden");
    return;
  }

  banner.classList.add("hidden");
}

function setOfflineState(offline, cachedAt) {
  const wasOffline = isOffline;
  isOffline = offline;
  if (offline && cachedAt) {
    lastCachedAt = cachedAt;
  } else if (!offline) {
    lastCachedAt = null;
  }
  refreshBanner();
  if (wasOffline && !offline) {
    showToast("已連上車庫主機", "success");
    syncOutbox({ silent: true });
  }
}

/**
 * 將 IndexedDB outbox 中的待傳項目依建立順序逐筆上傳至主機。
 *
 * isSyncing 在任何 await 之前就同步設定，避免 TOCTOU：
 * 多個觸發（online + visibilitychange + SW 訊息）同時發生時，
 * 不會再有第二個呼叫闖進「guard 檢查」與「設 flag」之間的空窗。
 * 另以 navigator.locks（支援時）互斥多分頁，防止兩個 tab 平行 flush。
 */
export async function syncOutbox({ silent = false } = {}) {
  if (isSyncing) return false;
  isSyncing = true;
  try {
    const run = () => runSyncOutbox(silent);
    if (navigator.locks && typeof navigator.locks.request === "function") {
      return await navigator.locks.request("garage-outbox-sync", run);
    }
    return await run();
  } finally {
    isSyncing = false;
    await refreshBanner();
  }
}

async function runSyncOutbox(silent) {
  const allItems = await listOutbox();
  const pending = allItems.filter((i) => i.status !== "failed");

  const ok = await api.checkHealth();
  if (!ok) {
    setOfflineState(true);
    if (!silent) {
      showToast("目前連不到車庫主機（筆電尚未開機或未連上區網 / Tailscale）", "error");
    }
    return false;
  }

  const wasOffline = isOffline;
  isOffline = false;
  lastCachedAt = null;

  if (!pending.length) {
    await refreshBanner();
    if (wasOffline || !silent) {
      if (onReconnectCallback) await onReconnectCallback();
      if (!silent) showToast("已連上車庫主機，資料已是最新", "success");
    }
    return true;
  }

  await refreshBanner();

  let syncedCount = 0;
  for (const item of pending) {
    try {
      await api.syncSingleOutboxItem(item);
      await removeOutboxItem(item.client_uuid);
      syncedCount++;
    } catch (err) {
      if (err && err.isNetworkError) {
        // 傳輸中途斷線，保留剩餘項目等下次再傳
        isOffline = true;
        break;
      }
      if (err && err.status >= 400 && err.status < 500) {
        // 4xx 為資料驗證或目標不存在錯誤，標記失敗避免卡住後面項目
        await markOutboxItemFailed(item.client_uuid, err.message || "資料驗證失敗");
      } else {
        // 5xx 保留待下次重試
        break;
      }
    }
  }

  await refreshBanner();

  if (syncedCount > 0) {
    showToast(`已成功將 ${syncedCount} 筆離線資料同步至車庫主機！`, "success");
  }
  if (onReconnectCallback) {
    await onReconnectCallback();
  }
  return syncedCount > 0;
}

function initConnectivityAndSync() {
  window.addEventListener("garage:connectivity", (e) => {
    const { offline, cachedAt } = e.detail || {};
    if (offline) setOfflineState(true, cachedAt);
    else if (isOffline) setOfflineState(false);
  });

  window.addEventListener("garage:outbox-changed", () => {
    refreshBanner();
  });

  document.getElementById("btn-offline-retry")?.addEventListener("click", async (e) => {
    if (e.shiftKey) {
      const ok = window.confirm("確定要清除所有同步失敗的離線佇列項目嗎？");
      if (!ok) return;
      await clearFailedOutboxItems();
      showToast("已清除失敗的離線項目", "success");
      if (onReconnectCallback) await onReconnectCallback();
      return;
    }
    await resetFailedOutboxItems();
    await syncOutbox({ silent: false });
  });

  // 手機網路恢復 / App 切回前景 / 初始啟動時，若手機有待傳資料或處於離線狀態，自動嘗試同步
  window.addEventListener("online", () => {
    syncOutbox({ silent: true });
  });

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      syncOutbox({ silent: true });
    }
  });

  // 啟動後檢查一次是否有上次未傳完的離線資料
  setTimeout(() => {
    listOutbox().then((items) => {
      refreshBanner();
      if (items.some((i) => i.status !== "failed")) {
        syncOutbox({ silent: true });
      }
    });
  }, 800);
}

export function isAppOffline() {
  return isOffline;
}

// ---------- 永久儲存（避免瀏覽器清掉離線資料） ----------
async function requestPersistentStorage() {
  try {
    if (navigator.storage && navigator.storage.persist) {
      const already = await navigator.storage.persisted();
      if (!already) await navigator.storage.persist();
    }
  } catch (_) {
    // ignore
  }
}

// ---------- 主畫面長按捷徑：/?action=add_record | open_ai ----------
export function consumeLaunchAction() {
  const params = new URLSearchParams(window.location.search);
  const action = params.get("action");
  if (!action) return null;
  params.delete("action");
  const qs = params.toString();
  window.history.replaceState(null, "", window.location.pathname + (qs ? `?${qs}` : "") + window.location.hash);
  return action;
}
