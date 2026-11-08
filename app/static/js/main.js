/**
 * 主程式入口 (main.js)：協調全站狀態、車輛分頁、保養履歷與常用原廠零件庫
 */

import { api } from "./api.js";
import { state, getActiveVehicle } from "./state.js";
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

function renderVehicleTabs() {
  const nav = document.getElementById("vehicle-tabs");
  if (!nav) return;

  if (!state.vehicles.length) {
    nav.innerHTML = `<span style="padding:10px 0; color:#94a3b8;">尚無車輛，請點擊右上角「🚗 車輛管理」新增車輛</span>`;
    return;
  }

  nav.innerHTML = state.vehicles
    .map((v) => {
      const icon = v.type === "汽車" ? "🚗" : "🏍️";
      const activeClass = v.id === Number(state.activeVehicleId) ? "active" : "";
      const tagText = v.license_plate ? v.license_plate : v.type;
      return `
        <button type="button" class="vehicle-tab ${activeClass}" data-vid="${v.id}">
          <span>${icon} ${escapeHtml(v.name)}</span>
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
    if (metaRowEl) metaRowEl.innerHTML = `<span class="vehicle-hero-spec">請點擊右上角「🚗 車輛管理」新增車輛</span>`;
    return;
  }

  if (iconEl) iconEl.textContent = vehicle.type === "汽車" ? "🚗" : "🏍️";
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
    if (vehicle.default_spec) {
      items.push(`<span class="hero-meta-item">🛢️ 預設規格：<strong>${escapeHtml(vehicle.default_spec)}</strong></span>`);
    }
    if (vehicle.engine_number) {
      items.push(
        `<span class="hero-meta-item hero-meta-copy" data-copy="${escapeHtml(vehicle.engine_number)}" title="點擊複製引擎號碼">⚙️ 引擎號碼：<strong>${escapeHtml(vehicle.engine_number)}</strong> 📋</span>`
      );
    }
    if (vehicle.manufacture_date) {
      items.push(`<span class="hero-meta-item">🏭 出廠年月：<strong>${escapeHtml(vehicle.manufacture_date)}</strong></span>`);
    }
    if (vehicle.issue_date) {
      items.push(`<span class="hero-meta-item">📅 發照日期：<strong>${escapeHtml(vehicle.issue_date)}</strong></span>`);
    }
    if (!items.length) {
      items.push(`<span class="vehicle-hero-spec">可在右上角「🚗 車輛管理」設定車牌、引擎號碼、出廠年月與發照日期</span>`);
    }
    metaRowEl.innerHTML = items.join("");

    metaRowEl.querySelectorAll("[data-copy]").forEach((el) => {
      el.addEventListener("click", async () => {
        const val = el.getAttribute("data-copy") || "";
        try {
          await navigator.clipboard.writeText(val);
          showToast(`📋 已複製引擎號碼：${val}`, "success");
        } catch (_) {
          showToast(`引擎號碼：${val}`, "success");
        }
      });
    });
  }
}

function renderKpiStats() {
  const { total_records, total_cost, latest_odometer, total_parts } = state.stats;
  document.getElementById("kpi-records-count").textContent = `${total_records} 次`;
  document.getElementById("kpi-total-cost").textContent = `$ ${Number(total_cost || 0).toLocaleString("zh-TW", {
    maximumFractionDigits: 1,
  })} 元`;
  document.getElementById("kpi-latest-odometer").textContent = `${Number(latest_odometer || 0).toLocaleString()} km`;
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
    const data = await api.getVehicleDashboard(vid);
    if (isStaleDashboardRequest(mySeq, vid)) return; // 過期回應，直接丟棄
    state.records = data.records || [];
    state.parts = data.parts || [];
    state.stats = data.stats || { total_records: 0, total_cost: 0, latest_odometer: 0, total_parts: 0 };

    const idx = state.vehicles.findIndex((v) => v.id === data.vehicle.id);
    if (idx !== -1) {
      state.vehicles[idx] = data.vehicle;
    }

    renderVehicleTabs();
    renderVehicleHeroBar();
    renderKpiStats();
    syncRecordFilterOptions();
    renderRecordList();
    syncPartFilterOptions();
    renderPartLibrary();
    syncRecordFormForActiveVehicle(resetFormValues);
    syncAiAssistantVehicleHeader();
  } catch (err) {
    if (isStaleDashboardRequest(mySeq, vid)) return; // 過期請求的錯誤不再干擾新車
    showToast(err.message || "載入車輛資料失敗", "error");
  }
}

async function switchVehicle(vehicleId) {
  state.activeVehicleId = Number(vehicleId);
  state.editingRecord = null;
  await loadActiveVehicleDashboard(true);
}

async function refreshBootstrapAndSelect(preferredVehicleId = null) {
  const boot = await api.getBootstrap();
  state.vehicles = boot.vehicles || [];
  if (!state.vehicles.length) {
    state.activeVehicleId = null;
    renderVehicleTabs();
    renderVehicleHeroBar();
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

  // 綁定「➕ 新增保養紀錄」與「🔩 新增原廠零件」快捷按鈕
  document.getElementById("btn-hero-add-record")?.addEventListener("click", () => openRecordModal(null));
  document.getElementById("btn-subtab-add-record")?.addEventListener("click", () => openRecordModal(null));
  document.getElementById("btn-hero-add-part")?.addEventListener("click", () => openPartModal(null));

  // 綁定子分頁切換按鈕
  document.querySelectorAll(".subtab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      switchSubTab(btn.getAttribute("data-subtab"));
    });
  });

  // 點擊 KPI 卡片切換對應分頁
  document.getElementById("kpi-records-card")?.addEventListener("click", () => {
    switchSubTab("records");
  });
  document.getElementById("kpi-parts-card")?.addEventListener("click", () => {
    switchSubTab("parts");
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
}

function showBootstrapError(err) {
  const card = document.getElementById("bootstrap-error-card");
  if (!card) return;
  const msgEl = document.getElementById("bootstrap-error-msg");
  if (msgEl) {
    msgEl.textContent = `⚠️ ${err?.message || "無法載入車庫資料，請確認車庫主機是否啟動"}（可檢查 Wi-Fi 是否連在區網、或重新整理頁面）`;
  }
  card.classList.remove("hidden");
}

document.addEventListener("DOMContentLoaded", initApp);
