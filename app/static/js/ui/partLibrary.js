/**
 * 車輛常用原廠零件庫元件（支援零件照片牆、料號複製、帶入保養表單、新增/編輯/刪除零件與多張零件照）
 */

import { api } from "../api.js";
import { removeOutboxItem } from "../offlineStore.js";
import { state, getActiveVehicle } from "../state.js";
import { icon } from "../icons.js";
import { escapeHtml, showToast } from "./toast.js";
import { openLightbox } from "./lightbox.js";
import { openRecordModal } from "./recordForm.js";
import { registerModal, openModal, closeModal } from "./focusManager.js";

let stagedPartFiles = [];
let keptExistingPartPhotos = [];
let onPartsChangedCallback = null;
let onSwitchToRecordsTabCallback = null;

// 清空待上傳零件照並釋放其 blob 預覽 URL（避免重繪 / 關窗時洩漏 object URL）
function discardStagedPartFiles() {
  stagedPartFiles.forEach((f) => {
    if (f._previewUrl) URL.revokeObjectURL(f._previewUrl);
  });
  stagedPartFiles = [];
}

export function initPartLibrary({ onPartsChanged, onSwitchToRecordsTab }) {
  onPartsChangedCallback = onPartsChanged;
  onSwitchToRecordsTabCallback = onSwitchToRecordsTab;

  document.getElementById("btn-open-add-part")?.addEventListener("click", () => openPartModal(null));
  document.getElementById("btn-open-add-part-inline")?.addEventListener("click", () => openPartModal(null));
  document.getElementById("btn-empty-add-part")?.addEventListener("click", () => openPartModal(null));

  document.getElementById("part-filter-category")?.addEventListener("change", () => renderPartLibrary());
  // 搜尋輸入 ~150ms debounce，避免逐字重繪整個零件牆
  let partSearchTimer = null;
  document.getElementById("part-search-input")?.addEventListener("input", () => {
    clearTimeout(partSearchTimer);
    partSearchTimer = setTimeout(renderPartLibrary, 150);
  });
  document.getElementById("part-filter-low-stock")?.addEventListener("change", () => renderPartLibrary());

  const photoInput = document.getElementById("p-photos");
  photoInput?.addEventListener("change", (e) => {
    const files = Array.from(e.target.files || []);
    if (files.length) {
      stagedPartFiles.push(...files);
      renderStagedPartPhotos();
    }
    photoInput.value = "";
  });

  document.getElementById("part-form")?.addEventListener("submit", handlePartFormSubmit);

  document.querySelectorAll('[data-close-modal="part-modal"]').forEach((btn) => {
    btn.addEventListener("click", closePartModal);
  });

  // 登記焦點管理：開啟移焦點、Esc 關閉、關閉還原焦點
  registerModal(document.getElementById("part-modal"), closePartModal);
}

export function syncPartFilterOptions() {
  const catFilter = document.getElementById("part-filter-category");
  if (!catFilter) return;

  const vehicle = getActiveVehicle();
  const cats = new Set(vehicle?.category_list || []);
  state.parts.forEach((p) => {
    if (p.category) cats.add(p.category);
  });

  const currentVal = catFilter.value;
  catFilter.innerHTML =
    `<option value="">全部保養類別</option>` +
    Array.from(cats)
      .map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`)
      .join("");

  if (Array.from(cats).includes(currentVal)) {
    catFilter.value = currentVal;
  } else {
    catFilter.value = "";
  }
}

export function renderPartLibrary() {
  const grid = document.getElementById("parts-grid");
  const emptyState = document.getElementById("parts-empty-state");
  if (!grid) return;

  const catVal = document.getElementById("part-filter-category")?.value || "";
  const kw = (document.getElementById("part-search-input")?.value || "").trim().toLowerCase();
  const lowOnly = document.getElementById("part-filter-low-stock")?.checked || false;

  const filtered = state.parts.filter((p) => {
    if (catVal && p.category !== catVal) return false;
    if (lowOnly && !(p.reorder_point > 0 && p.stock_qty <= p.reorder_point)) return false;
    if (kw) {
      const hay = `${p.name} ${p.part_number} ${p.category} ${p.spec} ${p.notes}`.toLowerCase();
      if (!hay.includes(kw)) return false;
    }
    return true;
  });

  if (state.parts.length === 0) {
    emptyState?.classList.remove("hidden");
    grid.innerHTML = "";
    return;
  }

  emptyState?.classList.add("hidden");
  grid.innerHTML = "";

  if (filtered.length === 0) {
    grid.innerHTML = `
      <div style="grid-column: 1 / -1; text-align:center; padding: 28px; color: #64748b;">
        找不到符合條件的原廠零件
      </div>
    `;
    return;
  }

  filtered.forEach((part) => {
    const card = document.createElement("article");
    card.className = "part-card";

    const photos = part.photo_urls || [];
    const mediaHtml =
      photos.length > 0
        ? `
          <img src="${escapeHtml(photos[0])}" loading="lazy" alt="${escapeHtml(part.name)}" title="點擊放大檢視零件與料號圖片" />
          <span class="part-photo-count">${icon("camera", 14)} ${photos.length} 張圖片</span>
        `
        : `
          <div class="part-card-no-photo">
            ${icon("package", 36)}
            <span>尚未上傳零件圖片</span>
          </div>
        `;

    const partNoHtml = part.part_number
      ? `
        <div class="part-number-box">
          <span>料號：<strong>${escapeHtml(part.part_number)}</strong></span>
          <button type="button" class="btn btn-sm btn-ghost btn-copy-pn" title="複製原廠料號">${icon("copy", 14)} 複製</button>
        </div>
      `
      : "";

    const lowStock = part.reorder_point > 0 && part.stock_qty <= part.reorder_point;
    const pendingTag = part._pending
      ? `<span class="badge badge-pending" style="margin-top:4px;" title="暫存於手機，筆電開機後自動上傳">待上傳</span>`
      : part._pendingEdit
        ? `<span class="badge badge-pending" style="margin-top:4px;" title="零件修改已暫存於手機，筆電開機後自動上傳">修改待上傳</span>`
        : part._pendingStock
          ? `<span class="badge badge-pending" style="margin-top:4px;" title="庫存調整已暫存於手機，筆電開機後自動上傳">庫存待上傳</span>`
          : "";
    const stockDisabled = part._saving ? "disabled" : "";
    const stockHtml = `
      <div class="part-stock-row">
        <span class="part-stock-label">${icon("package", 14)} 庫存</span>
        <div class="part-stock-adj">
          <button type="button" class="stock-adj-btn btn-stock-dec" ${stockDisabled} title="用掉一件（庫存 −1）">−</button>
          <span class="part-stock-qty">${Number(part.stock_qty || 0).toLocaleString()} 件</span>
          <button type="button" class="stock-adj-btn btn-stock-inc" ${stockDisabled} title="進貨一件（庫存 +1）">＋</button>
        </div>
        ${
          lowStock
            ? `<span class="badge badge-low-stock" title="目前庫存已低於補貨門檻（${part.reorder_point} 件），記得補貨">${icon("alert", 14)} 需補貨</span>`
            : ""
        }
      </div>
    `;

    card.innerHTML = `
      <div class="part-card-media">
        ${mediaHtml}
      </div>
      <div class="part-card-body">
        <div class="part-card-top">
          <div>
            <h4 class="part-card-title">${escapeHtml(part.name)}</h4>
            ${part.category ? `<span class="badge badge-category" style="margin-top:4px;">${escapeHtml(part.category)}</span>` : ""}
            ${pendingTag}
          </div>
          <span class="part-price-tag">${part.reference_price > 0 ? `$ ${Number(part.reference_price).toLocaleString()}` : "未定價"}</span>
        </div>
        ${partNoHtml}
        ${part.spec ? `<p class="part-meta-text">${icon("ruler", 14)} 規格：${escapeHtml(part.spec)}</p>` : ""}
        ${part.notes ? `<p class="part-notes-text">${icon("bulb", 14)} ${escapeHtml(part.notes)}</p>` : ""}
      </div>
      ${stockHtml}
      <div class="part-card-footer">
        <button type="button" class="btn btn-sm btn-primary btn-use-part" title="將此零件規格與單價帶入左側保養紀錄表單">
          ${icon("plus", 14)} 帶入保養表單
        </button>
        <div class="row-actions">
          <button type="button" class="btn btn-sm btn-outline btn-edit-part">${icon("pencil", 14)} 編輯</button>
          <button type="button" class="btn btn-sm btn-danger-outline btn-del-part" aria-label="${part._pending ? "移除待上傳零件" : part._pendingEdit ? "放棄待上傳修改" : "刪除零件"}" title="${part._pending ? "從手機待上傳區移除此零件" : part._pendingEdit ? "放棄手機上待上傳的修改" : "刪除此常用零件"}">${icon("trash", 14)}</button>
        </div>
      </div>
    `;

    // 點擊零件圖片開啟燈箱
    if (photos.length > 0) {
      const mediaEl = card.querySelector(".part-card-media");
      mediaEl.addEventListener("click", () => {
        const vehicle = getActiveVehicle();
        const title = `${vehicle ? vehicle.name : ""}｜${part.name}${part.part_number ? ` (${part.part_number})` : ""}`;
        openLightbox(photos, 0, title);
      });
    }

    // 複製原廠料號
    const copyBtn = card.querySelector(".btn-copy-pn");
    copyBtn?.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(part.part_number);
        showToast(`已複製料號：${part.part_number}`, "success");
      } catch (_) {
        showToast(`料號：${part.part_number}`, "success");
      }
    });

    // 帶入保養表單（直接彈出新增保養紀錄 Modal 並填入該零件）
    card.querySelector(".btn-use-part").addEventListener("click", () => {
      openRecordModal(null, part);
    });

    // 庫存快調（±1）：直接 PUT 新數值並就地更新 state，避免整車重新載入
    card.querySelector(".btn-stock-dec")?.addEventListener("click", () => adjustPartStock(part, -1));
    card.querySelector(".btn-stock-inc")?.addEventListener("click", () => adjustPartStock(part, +1));

    // 編輯零件
    card.querySelector(".btn-edit-part").addEventListener("click", () => {
      openPartModal(part);
    });

    // 刪除零件（若為手機待上傳的新零件或待上傳修改，先從 outbox 移除）
    card.querySelector(".btn-del-part").addEventListener("click", async () => {
      if (part._pending && part.client_uuid) {
        const ok = window.confirm(`確定要從手機待上傳清單移除零件「${part.name}」嗎？`);
        if (!ok) return;
        await removeOutboxItem(part.client_uuid);
        showToast("已從待上傳清單移除", "success");
        if (onPartsChangedCallback) await onPartsChangedCallback();
        return;
      }
      if (part._pendingEdit && part._editClientUuid) {
        const ok = window.confirm(`確定要放棄零件「${part.name}」在手機上尚未上傳的修改嗎？（主機原本的零件資料不會被刪除）`);
        if (!ok) return;
        await removeOutboxItem(part._editClientUuid);
        showToast("已放棄待上傳的零件修改", "success");
        if (onPartsChangedCallback) await onPartsChangedCallback();
        return;
      }
      const ok = window.confirm(`確定要刪除常用零件「${part.name}」嗎？\n（關聯的零件照片也會一併移除）`);
      if (!ok) return;
      try {
        const res = await api.deletePart(part.id);
        showToast(res.message || "已刪除零件", "success");
        if (onPartsChangedCallback) {
          await onPartsChangedCallback();
        }
      } catch (err) {
        showToast(err.message || "刪除失敗", "error");
      }
    });

    grid.appendChild(card);
  });
}

// 庫存 ±1 快調：以增減量（delta）呼叫後端（離線時自動排入手機待傳佇列）
async function adjustPartStock(part, delta) {
  if (part._saving) return;
  const next = (Number(part.stock_qty) || 0) + delta;
  if (next < 0) return;
  part._saving = true;
  renderPartLibrary();
  try {
    const res = await api.adjustPartStock(part.id, delta, {
      vehicleId: part.vehicle_id,
      partName: part.name,
    });
    const updated = res.part || {
      ...part,
      stock_qty: next,
      low_stock: part.reorder_point > 0 && next <= part.reorder_point,
      _pendingStock: Boolean(res.queued || part._pendingStock),
    };
    updated._saving = false;
    const idx = state.parts.findIndex((p) => p.id === part.id);
    if (idx !== -1) state.parts[idx] = updated;
    renderPartLibrary();
    if (res.queued) {
      showToast(res.message, "success");
    } else if (part.vehicle_id) {
      // 線上快調庫存成功後，背景刷新一次 dashboard 讓 Service Worker DATA_CACHE 保持最新庫存
      fetch(`/api/vehicles/${part.vehicle_id}/dashboard`).catch(() => {});
    }
    const lowNow = updated.reorder_point > 0 && updated.stock_qty <= updated.reorder_point;
    if (lowNow && (Number(part.stock_qty) || 0) > (Number(part.reorder_point) || 0)) {
      showToast(`「${part.name}」庫存已達補貨門檻（剩 ${updated.stock_qty} 件）`, "error");
    }
  } catch (err) {
    showToast(err.message || "庫存更新失敗", "error");
    part._saving = false;
    renderPartLibrary();
  }
}

export function openPartModal(part = null) {
  const vehicle = getActiveVehicle();
  if (!vehicle) return;

  state.editingPart = part;
  discardStagedPartFiles();
  keptExistingPartPhotos = part ? [...(part.photo_names || [])] : [];
  if (part && Array.isArray(part._offlinePhotos) && part._offlinePhotos.length) {
    stagedPartFiles = part._offlinePhotos
      .filter((ph) => ph && ph.blob)
      .map((ph) => new File([ph.blob], ph.name || "photo.jpg", { type: ph.type || "image/jpeg" }));
  }

  document.getElementById("part-modal-title").innerHTML = part
    ? `${icon("pencil", 15)} 編輯原廠零件（${escapeHtml(vehicle.name)}）`
    : `${icon("package", 15)} 新增常用原廠零件（${escapeHtml(vehicle.name)}）`;

  // 填入對應保養類別下拉選單
  const catSelect = document.getElementById("p-category");
  const cats = [...(vehicle.category_list || [])];
  if (part && part.category && !cats.includes(part.category)) {
    cats.push(part.category);
  }
  catSelect.innerHTML =
    `<option value="">— 未分類 —</option>` +
    cats.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("");

  document.getElementById("p-name").value = part ? part.name : "";
  document.getElementById("p-number").value = part ? part.part_number || "" : "";
  catSelect.value = part ? part.category || "" : cats[0] || "";
  document.getElementById("p-price").value = part ? part.reference_price ?? 0 : 0;
  document.getElementById("p-spec").value = part ? part.spec || "" : "";
  document.getElementById("p-notes").value = part ? part.notes || "" : "";
  document.getElementById("p-stock").value = part ? part.stock_qty ?? 0 : 0;
  document.getElementById("p-reorder").value = part ? part.reorder_point ?? 0 : 0;

  renderExistingPartPhotos();
  renderStagedPartPhotos();

  openModal(document.getElementById("part-modal"), () => document.getElementById("p-name"));
}

export function closePartModal() {
  closeModal(document.getElementById("part-modal"));
  state.editingPart = null;
  discardStagedPartFiles();
  keptExistingPartPhotos = [];
}

function renderExistingPartPhotos() {
  const group = document.getElementById("existing-part-photos-group");
  const container = document.getElementById("existing-part-photos-list");
  if (!group || !container) return;

  if (!state.editingPart || !keptExistingPartPhotos.length) {
    group.classList.add("hidden");
    container.innerHTML = "";
    return;
  }

  group.classList.remove("hidden");
  container.innerHTML = "";
  const urls = keptExistingPartPhotos.map((name) => `/media/${name}`);

  keptExistingPartPhotos.forEach((photoName, idx) => {
    const url = `/media/${photoName}`;
    const item = document.createElement("div");
    item.className = "photo-preview-item";
    item.innerHTML = `
      <img src="${escapeHtml(url)}" alt="${escapeHtml(photoName)}" />
      <button type="button" class="photo-preview-remove" title="移除此張零件照">✕</button>
      <span class="photo-preview-tag">已存 #${idx + 1}</span>
    `;
    item.querySelector("img").addEventListener("click", () => {
      openLightbox(urls, idx, state.editingPart.name);
    });
    item.querySelector(".photo-preview-remove").addEventListener("click", () => {
      keptExistingPartPhotos.splice(idx, 1);
      renderExistingPartPhotos();
    });
    container.appendChild(item);
  });
}

function renderStagedPartPhotos() {
  const container = document.getElementById("staged-part-photos-list");
  if (!container) return;
  container.innerHTML = "";

  stagedPartFiles.forEach((file, idx) => {
    // 每個 File 只建一次 blob URL，重繪預覽時重複使用（移除或清空時才釋放）
    if (!file._previewUrl) file._previewUrl = URL.createObjectURL(file);
    const url = file._previewUrl;
    const item = document.createElement("div");
    item.className = "photo-preview-item";
    item.innerHTML = `
      <img src="${escapeHtml(url)}" alt="${escapeHtml(file.name)}" />
      <button type="button" class="photo-preview-remove" title="取消上傳此張圖片">✕</button>
      <span class="photo-preview-tag">新上傳</span>
    `;
    item.querySelector("img").addEventListener("click", () => {
      openLightbox([url], 0, file.name);
    });
    item.querySelector(".photo-preview-remove").addEventListener("click", () => {
      URL.revokeObjectURL(url);
      delete file._previewUrl;
      stagedPartFiles.splice(idx, 1);
      renderStagedPartPhotos();
    });
    container.appendChild(item);
  });
}

async function handlePartFormSubmit(e) {
  e.preventDefault();
  const vehicle = getActiveVehicle();
  if (!vehicle) return;

  const name = document.getElementById("p-name").value.trim();
  if (!name) {
    showToast("請輸入零件名稱", "error");
    return;
  }

  const formData = new FormData();
  formData.append("vehicle_id", String(vehicle.id));
  formData.append("name", name);
  formData.append("part_number", document.getElementById("p-number").value.trim());
  formData.append("category", document.getElementById("p-category").value);
  formData.append("reference_price", String(document.getElementById("p-price").value || 0));
  formData.append("spec", document.getElementById("p-spec").value.trim());
  formData.append("notes", document.getElementById("p-notes").value.trim());
  formData.append("stock_qty", String(document.getElementById("p-stock").value || 0));
  formData.append("reorder_point", String(document.getElementById("p-reorder").value || 0));

  stagedPartFiles.forEach((file) => {
    formData.append("photos", file);
  });

  const saveBtn = document.getElementById("btn-save-part");
  saveBtn.disabled = true;

  try {
    let res;
    if (state.editingPart) {
      formData.append("keep_photos", JSON.stringify(keptExistingPartPhotos));
      res = await api.updatePart(state.editingPart.id, formData);
    } else {
      res = await api.createPart(vehicle.id, formData);
    }
    showToast(res.message || "零件已儲存", "success");
    closePartModal();
    if (onPartsChangedCallback) {
      await onPartsChangedCallback();
    }
  } catch (err) {
    showToast(err.message || "儲存失敗", "error");
  } finally {
    saveBtn.disabled = false;
  }
}

