/**
 * 保養紀錄模態視窗元件 (#record-modal)
 * 支援新增/編輯模式、單次多張照片預覽與刪減、從原廠零件庫快速帶入
 */

import { api } from "../api.js";
import { state, getActiveVehicle } from "../state.js";
import { icon } from "../icons.js";
import { escapeHtml, showToast, todayIsoString } from "./toast.js";
import { openLightbox } from "./lightbox.js";
import { registerModal, openModal, closeModal } from "./focusManager.js";

// 暫存待上傳的新照片 File 陣列（支援多次選檔累加與單張移除）
let stagedFiles = [];
// 編輯模式下保留的既有照片檔名陣列
let keptExistingPhotos = [];

let onRecordSavedCallback = null;
let onSwitchVehicleCallback = null;
let onGotoPartsTabCallback = null;

// 清空待上傳照片並釋放其 blob 預覽 URL（避免重繪 / 關窗時洩漏 object URL）
function discardStagedFiles() {
  stagedFiles.forEach((f) => {
    if (f._previewUrl) URL.revokeObjectURL(f._previewUrl);
  });
  stagedFiles = [];
}

export function initRecordForm({ onRecordSaved, onSwitchVehicle, onGotoPartsTab }) {
  onRecordSavedCallback = onRecordSaved;
  onSwitchVehicleCallback = onSwitchVehicle;
  onGotoPartsTabCallback = onGotoPartsTab;

  const vehicleSelect = document.getElementById("f-vehicle");
  const photoInput = document.getElementById("f-photos");
  const form = document.getElementById("record-form");
  const gotoPartsBtn = document.getElementById("btn-goto-parts-tab");

  // 綁定關閉模態視窗按鈕
  document.querySelectorAll('[data-close-modal="record-modal"]').forEach((btn) => {
    btn.addEventListener("click", () => closeRecordModal());
  });

  // 登記焦點管理：開啟移焦點、Esc 關閉、關閉還原焦點
  registerModal(document.getElementById("record-modal"), closeRecordModal);

  vehicleSelect?.addEventListener("change", async (e) => {
    const newVid = Number(e.target.value);
    if (state.editingRecord && state.editingRecord.vehicle_id !== newVid) {
      state.editingRecord = null;
    }
    if (onSwitchVehicleCallback) {
      await onSwitchVehicleCallback(newVid);
    }
    syncRecordFormForActiveVehicle(true);
  });

  photoInput?.addEventListener("change", (e) => {
    const files = Array.from(e.target.files || []);
    if (files.length) {
      stagedFiles.push(...files);
      renderStagedPhotos();
    }
    photoInput.value = "";
  });

  gotoPartsBtn?.addEventListener("click", () => {
    closeRecordModal();
    if (onGotoPartsTabCallback) onGotoPartsTabCallback();
  });

  form?.addEventListener("submit", handleFormSubmit);
}

export function openRecordModal(record = null, prefillPart = null) {
  const vehicle = getActiveVehicle();
  if (!vehicle) return;

  if (record) {
    state.editingRecord = record;
    discardStagedFiles();
    keptExistingPhotos = [...(record.photo_names || [])];
    if (Array.isArray(record._offlinePhotos) && record._offlinePhotos.length) {
      stagedFiles = record._offlinePhotos
        .filter((ph) => ph && ph.blob)
        .map((ph) => new File([ph.blob], ph.name || "photo.jpg", { type: ph.type || "image/jpeg" }));
    }
    syncRecordFormForActiveVehicle(false);
  } else {
    state.editingRecord = null;
    discardStagedFiles();
    keptExistingPhotos = [];
    syncRecordFormForActiveVehicle(true);
    if (prefillPart) {
      applyPartToRecordForm(prefillPart);
    }
  }

  openModal(document.getElementById("record-modal"), () => document.getElementById("f-date"));
}

export function closeRecordModal() {
  closeModal(document.getElementById("record-modal"));
  state.editingRecord = null;
  discardStagedFiles();
  keptExistingPhotos = [];
  if (onRecordSavedCallback) {
    onRecordSavedCallback(false);
  }
}

function renderStagedPhotos() {
  const container = document.getElementById("staged-record-photos-list");
  if (!container) return;
  container.innerHTML = "";

  stagedFiles.forEach((file, idx) => {
    // 每個 File 只建一次 blob URL，重繪預覽時重複使用（移除或清空時才釋放）
    if (!file._previewUrl) file._previewUrl = URL.createObjectURL(file);
    const url = file._previewUrl;
    const item = document.createElement("div");
    item.className = "photo-preview-item";
    item.innerHTML = `
      <img src="${escapeHtml(url)}" alt="${escapeHtml(file.name)}" title="點擊放大預覽" />
      <button type="button" class="photo-preview-remove" title="移除此張待上傳照片">✕</button>
      <span class="photo-preview-tag">新上傳</span>
    `;
    item.querySelector("img").addEventListener("click", () => {
      openLightbox([url], 0, `待上傳預覽：${file.name}`);
    });
    item.querySelector(".photo-preview-remove").addEventListener("click", () => {
      URL.revokeObjectURL(url);
      delete file._previewUrl;
      stagedFiles.splice(idx, 1);
      renderStagedPhotos();
    });
    container.appendChild(item);
  });
}

function renderExistingPhotos() {
  const group = document.getElementById("existing-record-photos-group");
  const container = document.getElementById("existing-record-photos-list");
  if (!group || !container) return;

  if (!state.editingRecord || !keptExistingPhotos.length) {
    group.classList.add("hidden");
    container.innerHTML = "";
    return;
  }

  group.classList.remove("hidden");
  container.innerHTML = "";
  const urls = keptExistingPhotos.map((name) => `/media/${name}`);

  keptExistingPhotos.forEach((photoName, idx) => {
    const url = `/media/${photoName}`;
    const item = document.createElement("div");
    item.className = "photo-preview-item";
    item.innerHTML = `
      <img src="${escapeHtml(url)}" alt="${escapeHtml(photoName)}" title="點擊放大檢視" />
      <button type="button" class="photo-preview-remove" title="從紀錄移除此張照片">✕</button>
      <span class="photo-preview-tag">已存 #${idx + 1}</span>
    `;
    item.querySelector("img").addEventListener("click", () => {
      openLightbox(urls, idx, `${state.editingRecord.label} 的照片`);
    });
    item.querySelector(".photo-preview-remove").addEventListener("click", () => {
      keptExistingPhotos.splice(idx, 1);
      renderExistingPhotos();
    });
    container.appendChild(item);
  });
}

export function renderQuickPartsChips() {
  const box = document.getElementById("quick-parts-box");
  const chipsContainer = document.getElementById("quick-parts-chips");
  if (!box || !chipsContainer) return;

  if (!state.parts || state.parts.length === 0) {
    box.classList.add("hidden");
    chipsContainer.innerHTML = "";
    return;
  }

  box.classList.remove("hidden");
  chipsContainer.innerHTML = "";

  state.parts.forEach((part) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "part-chip";
    const numText = part.part_number ? ` (${part.part_number})` : "";
    const priceText = part.reference_price > 0 ? ` $${part.reference_price}` : "";
    btn.textContent = `+ ${part.name}${numText}${priceText}`;
    btn.title = "點擊將此原廠零件帶入下方規格與金額";
    btn.addEventListener("click", () => {
      applyPartToRecordForm(part);
    });
    chipsContainer.appendChild(btn);
  });
}

// 保養項目清單（勾選式）：一次保養做幾項就勾幾項；清單以車輛設定為主，編輯時補上該紀錄的項目
function renderCategoryChecklist(selectedCats = []) {
  const box = document.getElementById("rec-cat-checklist");
  if (!box) return;
  const vehicle = getActiveVehicle();
  const cats = [...(vehicle?.category_list || [])];
  (selectedCats || []).forEach((c) => {
    if (c && !cats.includes(c)) cats.push(c);
  });

  const selSet = new Set((selectedCats || []).filter(Boolean));
  if (!cats.length) {
    box.innerHTML = `<span class="text-muted">此車尚未設定保養項目清單，可先到右上角「車輛管理」設定</span>`;
    return;
  }
  box.innerHTML = cats
    .map((c) => {
      const checked = selSet.has(c);
      return `
        <label class="cat-check-item ${checked ? "checked" : ""}">
          <input type="checkbox" value="${escapeHtml(c)}" ${checked ? "checked" : ""} />
          <span>${escapeHtml(c)}</span>
        </label>
      `;
    })
    .join("");
}

// 收集目前勾選的保養項目（含自訂項目輸入欄）
function getSelectedCategories() {
  const checked = Array.from(
    document.querySelectorAll('#rec-cat-checklist input[type="checkbox"]:checked')
  )
    .map((i) => i.value.trim())
    .filter(Boolean);
  const custom = (document.getElementById("rec-cat-custom")?.value || "").trim();
  if (custom && !checked.includes(custom)) checked.push(custom);
  return checked;
}

export function applyPartToRecordForm(part) {
  const specInput = document.getElementById("f-spec");
  const costInput = document.getElementById("f-cost");

  // 零件對應的保養項目自動勾選（清單沒有該項目時改填進自訂項目欄）
  if (part.category) {
    const box = document.getElementById("rec-cat-checklist");
    const cb = box?.querySelector(`input[type="checkbox"][value="${CSS.escape(part.category)}"]`);
    if (cb) {
      cb.checked = true;
      cb.closest(".cat-check-item")?.classList.add("checked");
    } else {
      const custom = document.getElementById("rec-cat-custom");
      if (custom && !custom.value.trim()) custom.value = part.category;
    }
  }

  const token = [part.name, part.part_number ? `[料號:${part.part_number}]` : "", part.spec || ""]
    .filter(Boolean)
    .join(" ");

  if (specInput) {
    const current = specInput.value.trim();
    const vehicle = getActiveVehicle();
    if (!current || (vehicle && current === vehicle.default_spec)) {
      specInput.value = token;
    } else if (!current.includes(part.name)) {
      specInput.value = `${current} + ${token}`;
    }
  }

  if (costInput && part.reference_price > 0) {
    const currentCost = parseFloat(costInput.value) || 0;
    costInput.value = (currentCost + Number(part.reference_price)).toFixed(1).replace(/\.0$/, "");
  }

  showToast(`已帶入零件【${part.name}】至保養表單`, "success");
}

export function syncRecordFormForActiveVehicle(resetValues = true, { skipIfOpen = false } = {}) {
  const vehicle = getActiveVehicle();
  if (!vehicle) return;

  const vehicleSelect = document.getElementById("f-vehicle");
  const badge = document.getElementById("record-form-vehicle-badge");
  const caption = document.getElementById("f-vehicle-caption");

  if (vehicleSelect) {
    vehicleSelect.innerHTML = state.vehicles
      .map((v) => `<option value="${v.id}" ${v.id === vehicle.id ? "selected" : ""}>${escapeHtml(v.name)}</option>`)
      .join("");
    vehicleSelect.disabled = Boolean(state.editingRecord);
  }

  if (badge) {
    badge.textContent = vehicle.name;
  }

  if (caption) {
    const gearText =
      vehicle.type === "機車" ? (vehicle.has_gear_oil ? "（有齒輪油）" : "（無齒輪油）") : "";
    caption.textContent = `目前車種類型：${vehicle.type}${gearText}`;
  }

  // 保養項目清單在 populate / reset 時依「編輯中的紀錄」或「車輛預設」渲染
  renderQuickPartsChips();

  // 若保養紀錄視窗正開啟中且為背景刷新（例如重連同步），不可覆蓋使用者尚未儲存的輸入與照片
  const modalEl = document.getElementById("record-modal");
  const isModalOpen = modalEl && !modalEl.classList.contains("hidden");
  if (skipIfOpen && isModalOpen) return;

  if (state.editingRecord && state.editingRecord.vehicle_id === vehicle.id) {
    populateFormWithRecord(state.editingRecord);
  } else if (resetValues) {
    resetFormToVehicleDefaults(vehicle);
  }
}

function resetFormToVehicleDefaults(vehicle) {
  state.editingRecord = null;
  discardStagedFiles();
  keptExistingPhotos = [];

  document.getElementById("record-form-title").innerHTML = icon("plus", 15) + " 新增保養紀錄";
  document.getElementById("edit-record-banner").classList.add("hidden");
  document.getElementById("btn-save-record").innerHTML = icon("save", 15) + " 儲存本次保養紀錄";

  document.getElementById("f-date").value = todayIsoString();
  document.getElementById("f-odometer").value = state.stats.latest_odometer || 0;
  // 預設勾選第一項（使用者可取消或增減勾選）
  renderCategoryChecklist(vehicle.category_list?.length ? [vehicle.category_list[0]] : []);
  if (document.getElementById("rec-cat-custom")) document.getElementById("rec-cat-custom").value = "";
  document.getElementById("f-spec").value = vehicle.default_spec || "";
  document.getElementById("f-cost").value = 0;
  document.getElementById("f-notes").value = "";

  renderExistingPhotos();
  renderStagedPhotos();
}

function populateFormWithRecord(rec) {
  document.getElementById("record-form-title").innerHTML = icon("pencil", 15) + " 編輯保養紀錄";
  document.getElementById("edit-record-banner").classList.remove("hidden");
  const displayId = String(rec.id).startsWith("pending-") ? "待上傳" : `#${rec.id}`;
  document.getElementById("edit-record-label").textContent = `${displayId}｜${rec.label}`;
  document.getElementById("btn-save-record").innerHTML = icon("save", 15) + " 儲存編輯修改";

  document.getElementById("f-date").value = rec.date;
  document.getElementById("f-odometer").value = rec.odometer;
  renderCategoryChecklist(rec.categories || (rec.category ? [rec.category] : []));
  if (document.getElementById("rec-cat-custom")) document.getElementById("rec-cat-custom").value = "";
  document.getElementById("f-spec").value = rec.oil_spec || "";
  document.getElementById("f-cost").value = rec.cost ?? 0;
  document.getElementById("f-notes").value = rec.notes || "";

  renderExistingPhotos();
  renderStagedPhotos();
}

export function startEditRecord(record) {
  openRecordModal(record, null);
}

export function cancelEditRecord(rerenderList = true) {
  closeModal(document.getElementById("record-modal"));
  state.editingRecord = null;
  discardStagedFiles();
  keptExistingPhotos = [];
  if (rerenderList && onRecordSavedCallback) {
    onRecordSavedCallback(false);
  }
}

async function handleFormSubmit(e) {
  e.preventDefault();
  const vehicleId = Number(document.getElementById("f-vehicle").value);
  const dateVal = document.getElementById("f-date").value;
  const odometerVal = document.getElementById("f-odometer").value;
  const catList = getSelectedCategories();
  const specVal = document.getElementById("f-spec").value;
  const costVal = document.getElementById("f-cost").value;
  const notesVal = document.getElementById("f-notes").value;

  if (!dateVal) {
    showToast("請選擇保養日期", "error");
    return;
  }

  if (!catList.length) {
    showToast("請至少勾選一個保養項目", "error");
    return;
  }

  const formData = new FormData();
  formData.append("vehicle_id", String(vehicleId));
  formData.append("date", dateVal);
  formData.append("odometer", String(odometerVal || 0));
  formData.append("categories", JSON.stringify(catList));
  formData.append("oil_spec", specVal || "");
  formData.append("cost", String(costVal || 0));
  formData.append("notes", notesVal || "");

  stagedFiles.forEach((file) => {
    formData.append("photos", file);
  });

  const submitBtn = document.getElementById("btn-save-record");
  submitBtn.disabled = true;

  try {
    let res;
    if (state.editingRecord) {
      formData.append("keep_photos", JSON.stringify(keptExistingPhotos));
      res = await api.updateRecord(state.editingRecord.id, formData);
    } else {
      res = await api.createRecord(vehicleId, formData);
    }

    showToast(res.message || "儲存成功！", "success");
    closeModal(document.getElementById("record-modal"));
    state.editingRecord = null;
    discardStagedFiles();
    keptExistingPhotos = [];

    if (onRecordSavedCallback) {
      await onRecordSavedCallback(true);
    }
  } catch (err) {
    showToast(err.message || "儲存失敗", "error");
  } finally {
    submitBtn.disabled = false;
  }
}
