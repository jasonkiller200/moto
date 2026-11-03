/**
 * 主程式入口 (main.js)：協調全站狀態、車輛分頁、保養履歷與常用原廠零件庫
 */

import { api } from "./api.js";
import { state } from "./state.js";
import { escapeHtml, showToast } from "./ui/toast.js";
import { initLightbox } from "./ui/lightbox.js";
import { initRecordForm, syncRecordFormForActiveVehicle, renderQuickPartsChips } from "./ui/recordForm.js";
import { initRecordList, syncRecordFilterOptions, renderRecordList } from "./ui/recordList.js";
import { initPartLibrary, syncPartFilterOptions, renderPartLibrary } from "./ui/partLibrary.js";
import { initVehicleModal, openVehicleModal } from "./ui/vehicleModal.js";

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
      return `
        <button type="button" class="vehicle-tab ${activeClass}" data-vid="${v.id}">
          <span>${icon} ${escapeHtml(v.name)}</span>
          <span class="vehicle-tab-tag">${escapeHtml(v.type)}</span>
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
  document.getElementById("btn-open-add-part")?.classList.toggle("hidden", tabName !== "parts");
}

async function loadActiveVehicleDashboard(resetFormValues = true) {
  if (!state.activeVehicleId) return;
  try {
    const data = await api.getVehicleDashboard(state.activeVehicleId);
    state.records = data.records || [];
    state.parts = data.parts || [];
    state.stats = data.stats || { total_records: 0, total_cost: 0, latest_odometer: 0, total_parts: 0 };

    // 同步更新 state.vehicles 中的該車資訊
    const idx = state.vehicles.findIndex((v) => v.id === data.vehicle.id);
    if (idx !== -1) {
      state.vehicles[idx] = data.vehicle;
    }

    renderVehicleTabs();
    renderKpiStats();
    syncRecordFilterOptions();
    renderRecordList();
    syncPartFilterOptions();
    renderPartLibrary();
    syncRecordFormForActiveVehicle(resetFormValues);
  } catch (err) {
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

  // 綁定子分頁切換按鈕
  document.querySelectorAll(".subtab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      switchSubTab(btn.getAttribute("data-subtab"));
    });
  });

  // 點擊 KPI 的「常用原廠零件庫」卡片直接跳到零件庫分頁
  document.getElementById("kpi-parts-card")?.addEventListener("click", () => {
    switchSubTab("parts");
  });

  // 手機版頂部「➕ 新增保養」按鈕捲動至表單
  document.getElementById("btn-mobile-add-record")?.addEventListener("click", () => {
    document.getElementById("record-form-panel")?.scrollIntoView({ behavior: "smooth", block: "start" });
  });

  await refreshBootstrapAndSelect();
}

document.addEventListener("DOMContentLoaded", initApp);

