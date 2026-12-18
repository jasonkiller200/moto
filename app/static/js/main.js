/**
 * 主程式入口 (main.js)：協調全站狀態、車輛分頁、保養履歷與常用原廠零件庫
 */

import { api } from "./api.js";
import { state, getActiveVehicle } from "./state.js";
import { icon } from "./icons.js";
import { escapeHtml, showToast } from "./ui/toast.js";
import { initLightbox } from "./ui/lightbox.js";
import {
  initRecordForm,
  openRecordModal,
  syncRecordFormForActiveVehicle,
  renderQuickPartsChips,
} from "./ui/recordForm.js";
import { initRecordList, syncRecordFilterOptions, renderRecordList } from "./ui/recordList.js";
import { initPartLibrary, openPartModal, syncPartFilterOptions, renderPartLibrary } from "./ui/partLibrary.js";
import { initVehicleModal, openVehicleModal } from "./ui/vehicleModal.js";
import { initAiAssistant, syncAiAssistantVehicleHeader } from "./ui/aiAssistant.js";
import { initPwa, consumeLaunchAction } from "./ui/pwa.js";
import { applyOutboxOverlay } from "./offlineStore.js";

function renderVehicleTabs() {
  const nav = document.getElementById("vehicle-tabs");
  if (!nav) return;

  if (!state.vehicles.length) {
    nav.innerHTML = `<span style="padding:10px 0; color:#94a3b8;">尚無車輛，請點擊右上角「車輛管理」新增車輛</span>`;
    return;
  }

  nav.innerHTML = state.vehicles
    .map((v) => {
      const typeIcon = icon(v.type === "汽車" ? "car" : "bike", 15);
      const activeClass = v.id === Number(state.activeVehicleId) ? "active" : "";
      const tagText = v.license_plate ? v.license_plate : v.type;
      return `
        <button type="button" class="vehicle-tab ${activeClass}" data-vid="${v.id}">
          <span>${typeIcon} ${escapeHtml(v.name)}</span>
          <span class="vehicle-tab-tag">${escapeHtml(tagText)}</span>
        </button>
      `;
    })
    .join("");

  nav.querySelectorAll(".vehicle-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      const vid = Number(btn.getAttribute("data-vid"));
      if (vid !== state.activeVehicleId) {
        switchVehicle(vid);
      }
    });
  });
}

function renderVehicleHeroBar() {
  const vehicle = getActiveVehicle();
  const iconEl = document.getElementById("hero-vehicle-icon");
  const nameEl = document.getElementById("hero-vehicle-name");
  const plateEl = document.getElementById("hero-vehicle-plate-badge");
  const badgeEl = document.getElementById("hero-vehicle-type-badge");
  const metaRowEl = document.getElementById("hero-vehicle-meta-row");

  if (!vehicle) {
    if (nameEl) nameEl.textContent = "尚無車輛";
    if (plateEl) plateEl.classList.add("hidden");
    if (badgeEl) badgeEl.textContent = "";
    if (metaRowEl) metaRowEl.innerHTML = `<span class="vehicle-hero-spec">請點擊右上角「車輛管理」新增車輛</span>`;
    return;
  }

  if (iconEl) iconEl.innerHTML = icon(vehicle.type === "汽車" ? "car" : "bike", 30);
  if (nameEl) nameEl.textContent = vehicle.name;

  if (plateEl) {
    if (vehicle.license_plate) {
      plateEl.textContent = vehicle.license_plate;
      plateEl.classList.remove("hidden");
    } else {
      plateEl.textContent = "";
      plateEl.classList.add("hidden");
    }
  }

  if (badgeEl) {
    const gearNote =
      vehicle.type === "機車" ? (vehicle.has_gear_oil ? "・有齒輪油" : "・無齒輪油") : "";
    badgeEl.textContent = `${vehicle.type}${gearNote}`;
  }

  if (metaRowEl) {
    const items = [];
    const odo = Number(vehicle.current_odometer || 0);
    const odoPendingBadge = vehicle._pendingOdo
      ? ` <span class="badge badge-pending" title="此里程更新已暫存於手機，筆電開機後自動上傳">待上傳</span>`
      : "";
    items.push(
      `<span class="hero-meta-item">${icon("gauge", 14)} 目前里程：<strong>${odo.toLocaleString()} km</strong>${odoPendingBadge} <button type="button" class="btn btn-sm btn-outline" id="btn-update-odo">更新</button></span>`
    );
    if (vehicle.default_spec) {
      items.push(`<span class="hero-meta-item">${icon("droplet", 14)} 預設規格：<strong>${escapeHtml(vehicle.default_spec)}</strong></span>`);
    }
    if (vehicle.engine_number) {
      items.push(
        `<span class="hero-meta-item hero-meta-copy" data-copy="${escapeHtml(vehicle.engine_number)}" title="點擊複製引擎號碼">${icon("settings", 14)} 引擎號碼：<strong>${escapeHtml(vehicle.engine_number)}</strong> ${icon("copy", 14)}</span>`
      );
    }
    if (vehicle.manufacture_date) {
      items.push(`<span class="hero-meta-item">${icon("factory", 14)} 出廠年月：<strong>${escapeHtml(vehicle.manufacture_date)}</strong></span>`);
    }
    if (vehicle.issue_date) {
      items.push(`<span class="hero-meta-item">${icon("calendar", 14)} 發照日期：<strong>${escapeHtml(vehicle.issue_date)}</strong></span>`);
    }
    if (!items.length) {
      items.push(`<span class="vehicle-hero-spec">可在右上角「車輛管理」設定車牌、引擎號碼、出廠年月與發照日期</span>`);
    }
    metaRowEl.innerHTML = items.join("");

    metaRowEl.querySelectorAll("[data-copy]").forEach((el) => {
      // 無障礙：可聚焦，Enter / 空白鍵與點擊同效
      el.setAttribute("role", "button");
      el.setAttribute("tabindex", "0");
      const copyEngineNo = async () => {
        const val = el.getAttribute("data-copy") || "";
        try {
          await navigator.clipboard.writeText(val);
          showToast(`已複製引擎號碼：${val}`, "success");
        } catch (_) {
          showToast(`引擎號碼：${val}`, "success");
        }
      };
      el.addEventListener("click", copyEngineNo);
      el.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          copyEngineNo();
        }
      });
    });

    // 目前里程：點擊「更新」→ 原地變成數字輸入框，存 / 取消（Enter 存、Esc 取消）
    const odoBtn = metaRowEl.querySelector("#btn-update-odo");
    if (odoBtn) {
      odoBtn.addEventListener("click", () => {
        const itemEl = odoBtn.closest(".hero-meta-item");
        if (!itemEl) return;
        itemEl.innerHTML = `
          ${icon("gauge", 14)} 目前里程：
          <input type="number" min="0" step="1" id="odo-edit-input" class="form-control odo-edit-input" value="${odo}" />
          <span class="odo-edit-unit">km</span>
          <button type="button" class="btn btn-sm btn-primary" id="odo-edit-save">存</button>
          <button type="button" class="btn btn-sm btn-outline" id="odo-edit-cancel">取消</button>`;
        const inputEl = itemEl.querySelector("#odo-edit-input");
        inputEl.focus();
        inputEl.select();
        const saveOdo = async () => {
          const val = Number(inputEl.value);
          if (!Number.isFinite(val) || val < 0) {
            showToast("里程數需為 0 以上的數字", "error");
            return;
          }
          try {
            const res = await api.updateVehicleOdometer(vehicle.id, val);
            showToast(res.message || "已更新目前里程", "success");
            await loadActiveVehicleDashboard(false); // 重算到期提醒與 KPI
          } catch (err) {
            showToast(err.message || "更新里程失敗", "error");
          }
        };
        itemEl.querySelector("#odo-edit-save").addEventListener("click", saveOdo);
        itemEl.querySelector("#odo-edit-cancel").addEventListener("click", () => renderVehicleHeroBar());
        inputEl.addEventListener("keydown", (e) => {
          if (e.key === "Enter") saveOdo();
          else if (e.key === "Escape") renderVehicleHeroBar();
        });
      });
    }
  }
}

// 保養到期提醒：hero 列下方的狀態 chip（ok / soon / overdue），點擊可跳轉並篩選該項目紀錄
function renderDueChips() {
  const el = document.getElementById("hero-due-chips");
  if (!el) return;

  const items = state.dueItems || [];
  const chips = items
    .map((it) => {
      const statusIcon =
        it.status === "overdue" ? icon("alert", 14) : it.status === "soon" ? icon("clock", 14) : icon("check", 14);
      const statusText = it.status === "overdue" ? "已到期" : it.status === "soon" ? "快到期" : "正常";
      const parts = [];
      if (it.km_interval > 0) {
        parts.push(`${it.km_since.toLocaleString()} / ${it.km_interval.toLocaleString()} km`);
      }
      if (it.day_interval > 0) {
        parts.push(`${it.days_since} / ${it.day_interval} 天`);
      }
      return `
        <button type="button" class="due-chip due-chip-${it.status}" data-due-cat="${escapeHtml(it.category)}"
          title="上次：${escapeHtml(it.last_date)}（${Number(it.last_odometer).toLocaleString()} km）— 點擊檢視此項目紀錄">
          ${statusIcon} ${escapeHtml(it.category)}：${escapeHtml(parts.join("・"))}（${statusText}）
        </button>
      `;
    });

  // 定期檢驗到期 chip：依道路交通安全規則第 44 條現行規定（滿 5 年起每年車檢、10 年以上每半年；
  // ≤250cc 機車無定期車檢，僅 EPA 排氣檢驗滿 5 年每年），未填初登記日時後端回傳 null 不顯示
  const insp = state.inspection;
  if (insp) {
    const statusIcon =
      insp.status === "overdue" ? icon("alert", 14) : insp.status === "soon" ? icon("clock", 14) : icon("check", 14);
    const statusText = insp.status === "overdue" ? "已到期" : insp.status === "soon" ? "快到期" : "正常";
    const leftText = insp.days_left < 0 ? `已逾 ${Math.abs(insp.days_left)} 天` : `距到期 ${insp.days_left} 天`;
    const kindLabel = insp.kind === "排氣檢驗" ? "排氣檢驗" : "定期車檢";
    chips.push(`
      <button type="button" class="due-chip due-chip-${insp.status}" id="due-chip-inspection"
        title="依道路交通安全規則第 44 條計算（滿 5 年起每年車檢、10 年以上每半年；≤250cc 機車滿 5 年每年排氣檢驗）— 點擊到車輛管理更新最近車檢完成日">
        ${statusIcon} ${kindLabel}：${escapeHtml(insp.due_date)} 到期（${leftText}，${statusText}）
      </button>
    `);
  }

  if (!chips.length) {
    el.innerHTML = "";
    el.classList.add("hidden");
    return;
  }
  el.classList.remove("hidden");
  el.innerHTML = chips.join("");

  el.querySelectorAll("[data-due-cat]").forEach((chip) => {
    chip.addEventListener("click", () => {
      const cat = chip.getAttribute("data-due-cat");
      switchSubTab("records");
      const sel = document.getElementById("record-filter-category");
      if (sel) {
        sel.value = cat;
        renderRecordList();
      }
    });
  });

  // 車檢 chip：點擊開啟車輛管理（更新「最近車檢完成日」即可刷新到期日）
  document.getElementById("due-chip-inspection")?.addEventListener("click", () => openVehicleModal());
}

function renderKpiStats() {
  const { total_records, total_cost, last_maintenance_odometer, total_parts } = state.stats;
  document.getElementById("kpi-records-count").textContent = `${total_records} 次`;
  document.getElementById("kpi-total-cost").textContent = `$ ${Number(total_cost || 0).toLocaleString("zh-TW", {
    maximumFractionDigits: 1,
  })} 元`;
  // KPI「最近保養里程」= 最近一次保養紀錄的里程（非目前里程）
  document.getElementById("kpi-latest-odometer").textContent = `${Number(last_maintenance_odometer || 0).toLocaleString()} km`;
  document.getElementById("kpi-parts-count").textContent = `${total_parts} 項`;
  document.getElementById("subtab-parts-badge").textContent = String(total_parts);
}

export function switchSubTab(tabName) {
  state.activeSubTab = tabName;

  document.querySelectorAll(".subtab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.getAttribute("data-subtab") === tabName);
  });

  document.getElementById("subtab-panel-records")?.classList.toggle("hidden", tabName !== "records");
  document.getElementById("subtab-panel-parts")?.classList.toggle("hidden", tabName !== "parts");
  document.getElementById("btn-subtab-add-record")?.classList.toggle("hidden", tabName !== "records");
  document.getElementById("btn-open-add-part")?.classList.toggle("hidden", tabName !== "parts");
}

// 請求序列號：快速切換車輛時丟棄過期回應，避免較慢回傳的舊車資料覆蓋新車 state
let dashboardSeq = 0;

function isStaleDashboardRequest(mySeq, vid) {
  return mySeq !== dashboardSeq || vid !== state.activeVehicleId;
}

async function loadActiveVehicleDashboard(resetFormValues = true) {
  if (!state.activeVehicleId) return;
  const vid = state.activeVehicleId;
  const mySeq = ++dashboardSeq;
  try {
    const rawData = await api.getVehicleDashboard(vid);
    if (isStaleDashboardRequest(mySeq, vid)) return; // 過期回應，直接丟棄（避免誤銷毀現行車輛的離線照片 blob URL）
    const data = await applyOutboxOverlay(vid, rawData);
    if (isStaleDashboardRequest(mySeq, vid)) return;
    state.records = data.records || [];
    state.parts = data.parts || [];
    state.dueItems = data.due_items || [];
    state.inspection = data.inspection || null;
    state.stats = data.stats || { total_records: 0, total_cost: 0, latest_odometer: 0, last_maintenance_odometer: 0, total_parts: 0 };

    const idx = state.vehicles.findIndex((v) => v.id === data.vehicle.id);
    if (idx !== -1) {
      state.vehicles[idx] = data.vehicle;
    }

    renderVehicleTabs();
    renderVehicleHeroBar();
    renderKpiStats();
    renderDueChips();
    syncRecordFilterOptions();
    renderRecordList();
    syncPartFilterOptions();
    renderPartLibrary();
    syncRecordFormForActiveVehicle(resetFormValues, { skipIfOpen: true });
    syncAiAssistantVehicleHeader();
  } catch (err) {
    if (isStaleDashboardRequest(mySeq, vid)) return; // 過期請求的錯誤不再干擾新車
    showToast(err.message || "載入車輛資料失敗", "error");
  }
}

async function switchVehicle(vehicleId) {
  state.activeVehicleId = Number(vehicleId);
  state.editingRecord = null;
  state.expandedRecordId = null;
  await loadActiveVehicleDashboard(true);
}

async function refreshBootstrapAndSelect(preferredVehicleId = null) {
  const boot = await api.getBootstrap();
  state.vehicles = boot.vehicles || [];
  if (!state.vehicles.length) {
    state.activeVehicleId = null;
    state.records = [];
    state.parts = [];
    state.dueItems = [];
    state.inspection = null;
    state.stats = { total_records: 0, total_cost: 0, latest_odometer: 0, last_maintenance_odometer: 0, total_parts: 0 };
    renderVehicleTabs();
    renderVehicleHeroBar();
    renderKpiStats();
    renderDueChips();
    renderRecordList();
    renderPartLibrary();
    openVehicleModal();
    return;
  }

  const target =
    state.vehicles.find((v) => v.id === Number(preferredVehicleId)) ||
    state.vehicles.find((v) => v.id === Number(state.activeVehicleId)) ||
    state.vehicles[0];

  state.activeVehicleId = target.id;
  await loadActiveVehicleDashboard(true);
}

async function initApp() {
  initLightbox();

  // PWA：SW 註冊、安裝按鈕、離線狀態列；重新連上主機時重抓最新資料
  initPwa({
    onReconnect: async () => {
      document.getElementById("bootstrap-error-card")?.classList.add("hidden");
      try {
        await refreshBootstrapAndSelect(state.activeVehicleId);
      } catch (err) {
        showBootstrapError(err);
      }
    },
  });

  initRecordForm({
    onRecordSaved: async (reloadFromApi = true) => {
      if (reloadFromApi) {
        await loadActiveVehicleDashboard(true);
      } else {
        renderRecordList();
      }
    },
    onSwitchVehicle: async (newVid) => {
      await switchVehicle(newVid);
    },
    onGotoPartsTab: () => {
      switchSubTab("parts");
    },
  });

  initRecordList({
    onRecordsChanged: async () => {
      await loadActiveVehicleDashboard(true);
    },
  });

  initPartLibrary({
    onPartsChanged: async () => {
      await loadActiveVehicleDashboard(false);
      renderQuickPartsChips();
    },
    onSwitchToRecordsTab: () => {
      switchSubTab("records");
    },
  });

  initVehicleModal({
    onVehiclesChanged: async (preferredVid) => {
      await refreshBootstrapAndSelect(preferredVid);
    },
  });

  initAiAssistant();

  // 綁定「新增保養紀錄」與「新增原廠零件」快捷按鈕
  document.getElementById("btn-hero-add-record")?.addEventListener("click", () => openRecordModal(null));
  document.getElementById("btn-subtab-add-record")?.addEventListener("click", () => openRecordModal(null));
  document.getElementById("btn-hero-add-part")?.addEventListener("click", () => openPartModal(null));

  // 綁定子分頁切換按鈕
  document.querySelectorAll(".subtab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      switchSubTab(btn.getAttribute("data-subtab"));
    });
  });

  // 點擊 KPI 卡片切換對應分頁（鍵盤 Enter / 空白鍵同效）
  [["kpi-records-card", "records"], ["kpi-parts-card", "parts"]].forEach(([id, tab]) => {
    const card = document.getElementById(id);
    if (!card) return;
    card.addEventListener("click", () => switchSubTab(tab));
    card.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        switchSubTab(tab);
      }
    });
  });

  // 保養履歷工具列：CSV 匯出 / 列印履歷單
  document.getElementById("btn-export-csv")?.addEventListener("click", () => {
    if (state.activeVehicleId) {
      window.open(`/api/vehicles/${state.activeVehicleId}/records.csv`, "_blank");
    }
  });
  document.getElementById("btn-print-history")?.addEventListener("click", () => {
    if (state.activeVehicleId) {
      window.open(`/api/vehicles/${state.activeVehicleId}/print`, "_blank");
    }
  });

  // 頂欄：一鍵備份（建立 zip 並直接下載）
  document.getElementById("btn-backup")?.addEventListener("click", async () => {
    const btn = document.getElementById("btn-backup");
    btn.disabled = true;
    const oldLabel = btn.innerHTML;
    btn.innerHTML = icon("clock", 14) + " 備份中...";
    try {
      const res = await api.createBackup();
      showToast(res.message || "備份完成", "success");
      const a = document.createElement("a");
      a.href = `/api/backup/${encodeURIComponent(res.backup.filename)}`;
      a.download = res.backup.filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
    } catch (err) {
      showToast(err.message || "備份失敗", "error");
    } finally {
      btn.disabled = false;
      btn.innerHTML = oldLabel;
    }
  });

  // 開頁時區網斷線 / 主機未啟動：顯示錯誤卡 + 重試，而非永遠卡在「載入中...」
  document.getElementById("btn-retry-bootstrap")?.addEventListener("click", () => {
    document.getElementById("bootstrap-error-card")?.classList.add("hidden");
    refreshBootstrapAndSelect().catch((e2) => showBootstrapError(e2));
  });

  try {
    await refreshBootstrapAndSelect();
  } catch (err) {
    showBootstrapError(err);
  }

  // 主畫面長按捷徑（manifest shortcuts）
  const launchAction = consumeLaunchAction();
  if (launchAction === "add_record" && state.activeVehicleId) {
    openRecordModal(null);
  } else if (launchAction === "open_ai") {
    document.getElementById("btn-topbar-ai")?.click();
  }
}

function showBootstrapError(err) {
  const card = document.getElementById("bootstrap-error-card");
  if (!card) return;
  const msgEl = document.getElementById("bootstrap-error-msg");
  if (msgEl) {
    msgEl.innerHTML =
      icon("alert", 14) + " " + escapeHtml(err?.message || "無法載入車庫資料，請確認車庫主機是否啟動") + "（可檢查 Wi-Fi 是否連在區網、或重新整理頁面）";
  }
  card.classList.remove("hidden");
}

document.addEventListener("DOMContentLoaded", initApp);
