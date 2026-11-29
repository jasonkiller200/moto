/**
 * 車輛管理 Modal 元件（新增車輛、修改設定、刪除車輛）
 * 支援欄位：車輛名稱、車種、車牌號碼、引擎號碼、出廠年月、發照日期、初登記日、最近車檢完成日、
 * 排氣量（cc）、保養項目清單、預設油品規格、齒輪油
 */

import { api } from "../api.js";
import { state, getVehicleById } from "../state.js";
import { escapeHtml, showToast } from "./toast.js";
import { icon } from "../icons.js";
import { registerModal, openModal, closeModal } from "./focusManager.js";

let onVehiclesChangedCallback = null;

function addMaintenanceRow(category = "", rule = {}) {
  const rowsEl = document.getElementById("vm-maintenance-rows");
  if (!rowsEl) return;

  const row = document.createElement("div");
  row.className = "maintenance-rule-row";
  row.innerHTML = `
    <label class="maintenance-rule-name">
      <span class="maintenance-mobile-label">保養項目</span>
      <input type="text" class="form-control" data-maintenance-name aria-label="保養項目" required maxlength="80"
        value="${escapeHtml(category)}" placeholder="例：機油" />
    </label>
    <label>
      <span class="maintenance-mobile-label">里程間距（km）</span>
      <input type="number" class="form-control" data-maintenance-km aria-label="里程間距（km）" min="0" step="1" required
        value="${Number.isInteger(Number(rule.km)) && Number(rule.km) >= 0 ? Number(rule.km) : 0}" />
    </label>
    <label>
      <span class="maintenance-mobile-label">時間間距（天）</span>
      <input type="number" class="form-control" data-maintenance-days aria-label="時間間距（天）" min="0" step="1" required
        value="${Number.isInteger(Number(rule.days)) && Number(rule.days) >= 0 ? Number(rule.days) : 0}" />
    </label>
    <button type="button" class="btn btn-secondary btn-sm maintenance-rule-remove"
      data-remove-maintenance aria-label="移除保養項目 ${escapeHtml(category)}" title="移除項目">
      ${icon("trash", 14)}
    </button>
  `;
  row.querySelector("[data-remove-maintenance]")?.addEventListener("click", () => row.remove());
  rowsEl.append(row);
}

function populateMaintenanceRows(vehicle) {
  const rowsEl = document.getElementById("vm-maintenance-rows");
  if (!rowsEl) return;
  rowsEl.replaceChildren();

  const categories = [...new Set([
    ...(vehicle.category_list || []),
    ...Object.keys(vehicle.maintenance_rules || {}),
  ].map((category) => String(category).trim()).filter(Boolean))];
  const rules = vehicle.maintenance_rules || {};
  categories.forEach((category) => addMaintenanceRow(category, rules[category] || {}));
  rowsEl.dataset.originalCategoryList = JSON.stringify(categories);
}

function collectMaintenanceSettings() {
  const rowsEl = document.getElementById("vm-maintenance-rows");
  const categoryList = [];
  const maintenanceRules = {};

  for (const row of rowsEl?.querySelectorAll(".maintenance-rule-row") || []) {
    const category = row.querySelector("[data-maintenance-name]").value.trim();
    const kmRaw = row.querySelector("[data-maintenance-km]").value;
    const daysRaw = row.querySelector("[data-maintenance-days]").value;
    const km = Number(kmRaw);
    const days = Number(daysRaw);
    if (
      !category ||
      !kmRaw ||
      !daysRaw ||
      !Number.isSafeInteger(km) ||
      !Number.isSafeInteger(days) ||
      km < 0 ||
      days < 0
    ) {
      showToast("請確認保養項目、公里間距與天數皆已正確填寫", "error");
      return null;
    }
    if (Object.prototype.hasOwnProperty.call(maintenanceRules, category)) {
      showToast(`保養項目「${category}」重複，請合併或修改名稱`, "error");
      return null;
    }
    categoryList.push(category);
    maintenanceRules[category] = { km, days };
  }

  if (categoryList.length === 0) {
    showToast("請至少保留一個保養項目", "error");
    return null;
  }
  return { categoryList, maintenanceRules };
}

export function initVehicleModal({ onVehiclesChanged }) {
  onVehiclesChangedCallback = onVehiclesChanged;

  document.getElementById("btn-open-vehicle-modal")?.addEventListener("click", openVehicleModal);
  document.querySelectorAll('[data-close-modal="vehicle-modal"]').forEach((btn) => {
    btn.addEventListener("click", closeVehicleModal);
  });

  // 登記焦點管理：開啟移焦點、Esc 關閉、關閉還原焦點
  registerModal(document.getElementById("vehicle-modal"), closeVehicleModal);

  // 新增車輛：車種切換時控制齒輪油勾選框與排氣量欄位
  const addTypeSelect = document.getElementById("vm-add-type");
  const addGearCheckbox = document.getElementById("vm-add-gear");
  const addCcInput = document.getElementById("vm-add-cc");
  addTypeSelect?.addEventListener("change", () => {
    const isScooter = addTypeSelect.value === "機車";
    addGearCheckbox.disabled = !isScooter;
    if (!isScooter) addGearCheckbox.checked = false;
    else addGearCheckbox.checked = true;
    if (addCcInput) {
      addCcInput.disabled = !isScooter;
      if (!isScooter) addCcInput.value = "";
    }
  });

  // 修改設定：切換選擇的車輛時即時同步表單欄位
  const editSelect = document.getElementById("vm-edit-select");
  editSelect?.addEventListener("change", () => {
    populateEditVehicleFields(Number(editSelect.value));
  });
  document.getElementById("vm-add-maintenance-row")?.addEventListener("click", () => {
    addMaintenanceRow();
    document.querySelector("#vm-maintenance-rows").lastElementChild
      ?.querySelector("[data-maintenance-name]")?.focus();
  });

  // 新增車輛送出
  document.getElementById("form-add-vehicle")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = document.getElementById("vm-add-name").value.trim();
    const type = document.getElementById("vm-add-type").value;
    const hasGearOil = document.getElementById("vm-add-gear").checked && type === "機車";
    const licensePlate = document.getElementById("vm-add-plate")?.value.trim() || "";
    const engineNumber = document.getElementById("vm-add-engine")?.value.trim() || "";
    const manufactureDate = document.getElementById("vm-add-mfg-date")?.value.trim() || "";
    const issueDate = document.getElementById("vm-add-issue-date")?.value.trim() || "";
    const firstRegDate = document.getElementById("vm-add-reg-date")?.value.trim() || "";
    const lastInspectDate = document.getElementById("vm-add-inspect-date")?.value.trim() || "";
    const ccRaw = document.getElementById("vm-add-cc")?.value.trim() || "";
    const cc = Math.max(0, parseInt(ccRaw, 10) || 0);

    if (!name) {
      showToast("請輸入車輛名稱", "error");
      return;
    }

    try {
      const res = await api.createVehicle({
        name,
        type,
        has_gear_oil: hasGearOil,
        license_plate: licensePlate,
        engine_number: engineNumber,
        manufacture_date: manufactureDate,
        issue_date: issueDate,
        first_reg_date: firstRegDate,
        last_inspect_date: lastInspectDate,
        cc,
      });
      showToast(res.message || "已新增車輛", "success");
      document.getElementById("vm-add-name").value = "";
      if (document.getElementById("vm-add-plate")) document.getElementById("vm-add-plate").value = "";
      if (document.getElementById("vm-add-engine")) document.getElementById("vm-add-engine").value = "";
      if (document.getElementById("vm-add-mfg-date")) document.getElementById("vm-add-mfg-date").value = "";
      if (document.getElementById("vm-add-issue-date")) document.getElementById("vm-add-issue-date").value = "";
      if (document.getElementById("vm-add-reg-date")) document.getElementById("vm-add-reg-date").value = "";
      if (document.getElementById("vm-add-inspect-date")) document.getElementById("vm-add-inspect-date").value = "";
      if (document.getElementById("vm-add-cc")) document.getElementById("vm-add-cc").value = "";

      if (onVehiclesChangedCallback) {
        await onVehiclesChangedCallback(res.vehicle?.id);
      }
      syncVehicleModalOptions();
    } catch (err) {
      showToast(err.message || "新增失敗", "error");
    }
  });

  // 修改車輛設定送出
  document.getElementById("form-edit-vehicle")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const vid = Number(document.getElementById("vm-edit-select").value);
    const name = document.getElementById("vm-edit-name").value.trim();
    const licensePlate = document.getElementById("vm-edit-plate")?.value.trim() || "";
    const engineNumber = document.getElementById("vm-edit-engine")?.value.trim() || "";
    const manufactureDate = document.getElementById("vm-edit-mfg-date")?.value.trim() || "";
    const issueDate = document.getElementById("vm-edit-issue-date")?.value.trim() || "";
    const firstRegDate = document.getElementById("vm-edit-reg-date")?.value.trim() || "";
    const lastInspectDate = document.getElementById("vm-edit-inspect-date")?.value.trim() || "";
    const ccRaw = document.getElementById("vm-edit-cc")?.value.trim() || "";
    const cc = Math.max(0, parseInt(ccRaw, 10) || 0);
    const spec = document.getElementById("vm-edit-spec").value.trim();
    const hasGearOil = document.getElementById("vm-edit-gear").checked;
    const maintenanceSettings = collectMaintenanceSettings();
    if (!maintenanceSettings) return;

    const rowsEl = document.getElementById("vm-maintenance-rows");
    const originalCategories = JSON.parse(rowsEl?.dataset.originalCategoryList || "[]");
    const currentCategories = new Set(maintenanceSettings.categoryList);
    const removedCategories = originalCategories.filter((category) => !currentCategories.has(category));
    if (removedCategories.length > 0 && !window.confirm(
        "有保養項目被移除或改名。既有紀錄不會跟著改名，相關提醒可能無法沿用舊名稱的紀錄作為基準。確定要儲存嗎？",
    )) {
      return;
    }

    try {
      const res = await api.updateVehicle(vid, {
        name,
        has_gear_oil: hasGearOil,
        category_list: maintenanceSettings.categoryList,
        default_spec: spec,
        license_plate: licensePlate,
        engine_number: engineNumber,
        manufacture_date: manufactureDate,
        issue_date: issueDate,
        first_reg_date: firstRegDate,
        last_inspect_date: lastInspectDate,
        cc,
        maintenance_rules: maintenanceSettings.maintenanceRules,
      });
      showToast(res.message || "已更新設定", "success");
      if (onVehiclesChangedCallback) {
        await onVehiclesChangedCallback(vid);
      }
      syncVehicleModalOptions();
    } catch (err) {
      showToast(err.message || "儲存設定失敗", "error");
    }
  });

  // 刪除車輛送出
  document.getElementById("form-delete-vehicle")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const selVal = document.getElementById("vm-del-select").value;
    if (!selVal) {
      // 未選擇車輛時 Number("") 會得 NaN → 送出 404，先擋下
      showToast("請先選擇要刪除的車輛", "error");
      return;
    }
    const vid = Number(selVal);
    const confirmed = document.getElementById("vm-del-confirm").checked;
    if (!confirmed) {
      showToast("請先勾選「我確認刪除這輛車及其所有資料」", "error");
      return;
    }

    const v = getVehicleById(vid);
    try {
      const res = await api.deleteVehicle(vid);
      showToast(res.message || `已刪除車輛 ${v ? v.name : ""}`, "success");
      document.getElementById("vm-del-confirm").checked = false;
      if (onVehiclesChangedCallback) {
        await onVehiclesChangedCallback(null);
      }
      syncVehicleModalOptions();
    } catch (err) {
      showToast(err.message || "刪除失敗", "error");
    }
  });
}

export function syncVehicleModalOptions() {
  const editSelect = document.getElementById("vm-edit-select");
  const delSelect = document.getElementById("vm-del-select");
  if (!editSelect || !delSelect) return;

  const optionsHtml = state.vehicles
    .map((v) => {
      const plateNote = v.license_plate ? ` [${v.license_plate}]` : "";
      return `<option value="${v.id}">${escapeHtml(v.name)}${escapeHtml(plateNote)} (${escapeHtml(v.type)})</option>`;
    })
    .join("");

  editSelect.innerHTML = optionsHtml;
  delSelect.innerHTML = optionsHtml;

  const targetId = state.activeVehicleId || state.vehicles[0]?.id;
  if (targetId) {
    editSelect.value = String(targetId);
    delSelect.value = String(targetId);
    populateEditVehicleFields(targetId);
  }
}

function populateEditVehicleFields(vehicleId) {
  const v = getVehicleById(vehicleId);
  if (!v) return;

  document.getElementById("vm-edit-name").value = v.name || "";
  if (document.getElementById("vm-edit-plate")) {
    document.getElementById("vm-edit-plate").value = v.license_plate || "";
  }
  if (document.getElementById("vm-edit-engine")) {
    document.getElementById("vm-edit-engine").value = v.engine_number || "";
  }
  if (document.getElementById("vm-edit-mfg-date")) {
    document.getElementById("vm-edit-mfg-date").value = v.manufacture_date || "";
  }
  if (document.getElementById("vm-edit-issue-date")) {
    document.getElementById("vm-edit-issue-date").value = v.issue_date || "";
  }
  if (document.getElementById("vm-edit-reg-date")) {
    document.getElementById("vm-edit-reg-date").value = v.first_reg_date || "";
  }
  if (document.getElementById("vm-edit-inspect-date")) {
    document.getElementById("vm-edit-inspect-date").value = v.last_inspect_date || "";
  }
  const ccEl = document.getElementById("vm-edit-cc");
  if (ccEl) {
    ccEl.value = v.cc ? String(v.cc) : "";
    ccEl.disabled = v.type !== "機車";
  }
  populateMaintenanceRows(v);
  document.getElementById("vm-edit-spec").value = v.default_spec || "";

  const gearCheckbox = document.getElementById("vm-edit-gear");
  gearCheckbox.checked = Boolean(v.has_gear_oil);
  gearCheckbox.disabled = v.type !== "機車";
}

export function openVehicleModal() {
  syncVehicleModalOptions();
  openModal(document.getElementById("vehicle-modal"), () => document.getElementById("vm-add-name"));
}

export function closeVehicleModal() {
  closeModal(document.getElementById("vehicle-modal"));
}
