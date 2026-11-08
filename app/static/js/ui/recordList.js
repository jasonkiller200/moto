/**
 * 保養履歷列表元件（支援分類篩選、關鍵字搜尋、多張照片預覽與燈箱檢視、開啟模態視窗編輯與刪除）
 */

import { api } from "../api.js";
import { state, getActiveVehicle } from "../state.js";
import { escapeHtml, showToast } from "./toast.js";
import { openLightbox } from "./lightbox.js";
import { openRecordModal, startEditRecord, cancelEditRecord } from "./recordForm.js";

let onRecordsChangedCallback = null;

export function initRecordList({ onRecordsChanged }) {
  onRecordsChangedCallback = onRecordsChanged;

  const catFilter = document.getElementById("record-filter-category");
  const searchInput = document.getElementById("record-search-input");
  const emptyAddBtn = document.getElementById("btn-empty-add-record");

  catFilter?.addEventListener("change", () => renderRecordList());
  searchInput?.addEventListener("input", () => renderRecordList());
  emptyAddBtn?.addEventListener("click", () => openRecordModal(null));
}

export function syncRecordFilterOptions() {
  const catFilter = document.getElementById("record-filter-category");
  if (!catFilter) return;

  const vehicle = getActiveVehicle();
  const cats = new Set(vehicle?.category_list || []);
  state.records.forEach((r) => {
    if (r.category) cats.add(r.category);
  });

  const currentVal = catFilter.value;
  catFilter.innerHTML =
    `<option value="">全部保養項目</option>` +
    Array.from(cats)
      .map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`)
      .join("");

  if (Array.from(cats).includes(currentVal)) {
    catFilter.value = currentVal;
  } else {
    catFilter.value = "";
  }
}

export function renderRecordList() {
  const tbody = document.getElementById("records-tbody");
  const emptyState = document.getElementById("records-empty-state");
  const tableWrapper = document.getElementById("records-table-wrapper");
  const summaryEl = document.getElementById("record-filtered-summary");
  if (!tbody) return;

  const catVal = document.getElementById("record-filter-category")?.value || "";
  const kw = (document.getElementById("record-search-input")?.value || "").trim().toLowerCase();

  const filtered = state.records.filter((r) => {
    if (catVal && r.category !== catVal) return false;
    if (kw) {
      const hay = `${r.date} ${r.odometer} ${r.category} ${r.oil_spec} ${r.notes}`.toLowerCase();
      if (!hay.includes(kw)) return false;
    }
    return true;
  });

  if (summaryEl) {
    const subtotal = filtered.reduce((acc, r) => acc + (Number(r.cost) || 0), 0);
    summaryEl.textContent =
      filtered.length !== state.records.length
        ? `篩選結果：共 ${filtered.length} 筆｜小計 $ ${subtotal.toLocaleString("zh-TW", { maximumFractionDigits: 1 })} 元`
        : `共 ${state.records.length} 筆紀錄`;
  }

  if (state.records.length === 0) {
    emptyState?.classList.remove("hidden");
    tableWrapper?.classList.add("hidden");
    tbody.innerHTML = "";
    return;
  }

  emptyState?.classList.add("hidden");
  tableWrapper?.classList.remove("hidden");
  tbody.innerHTML = "";

  if (filtered.length === 0) {
    tbody.innerHTML = `
      <tr>
        <td colspan="8" style="text-align:center; padding: 24px; color: #64748b;">
          找不到符合篩選條件的保養紀錄
        </td>
      </tr>
    `;
    return;
  }

  filtered.forEach((rec) => {
    const tr = document.createElement("tr");
    if (state.editingRecord && state.editingRecord.id === rec.id) {
      tr.classList.add("editing-row");
    }

    const photos = rec.photo_urls || [];
    let photoCellHtml = `<span class="text-muted">—</span>`;
    if (photos.length > 0) {
      const previewThumbs = photos
        .slice(0, 3)
        .map(
          (url, idx) =>
            `<img src="${url}" class="table-thumb" data-photo-idx="${idx}" alt="憑證 ${idx + 1}" title="點擊放大檢視 (${idx + 1}/${photos.length})" />`
        )
        .join("");
      const moreBadge =
        photos.length > 3
          ? `<button type="button" class="photo-more-badge" data-photo-idx="3">+${photos.length - 3} 張</button>`
          : `<span class="badge badge-info" style="cursor:pointer;" data-photo-idx="0">📷 ${photos.length} 張</span>`;
      photoCellHtml = `<div class="table-photo-stack">${previewThumbs}${moreBadge}</div>`;
    }

    tr.innerHTML = `
      <td>${escapeHtml(rec.date)}</td>
      <td class="odo-cell"><span class="odo-badge">${Number(rec.odometer).toLocaleString()} km</span></td>
      <td><span class="badge badge-category">${escapeHtml(rec.category)}</span></td>
      <td>${escapeHtml(rec.oil_spec || "—")}</td>
      <td class="cost-cell">$ ${Number(rec.cost || 0).toLocaleString("zh-TW", { maximumFractionDigits: 1 })}</td>
      <td class="photo-cell">${photoCellHtml}</td>
      <td class="notes-cell">${escapeHtml(rec.notes || "")}</td>
      <td class="text-right">
        <div class="row-actions">
          <button type="button" class="btn btn-sm btn-outline btn-edit-rec" title="編輯此筆紀錄">✏️ 編輯</button>
          <button type="button" class="btn btn-sm btn-danger-outline btn-del-rec" title="刪除此筆紀錄">🗑</button>
        </div>
      </td>
    `;

    // 綁定多張照片檢視燈箱
    tr.querySelectorAll("[data-photo-idx]").forEach((el) => {
      el.addEventListener("click", () => {
        const idx = Number(el.getAttribute("data-photo-idx") || 0);
        const vehicle = getActiveVehicle();
        openLightbox(photos, idx, `${vehicle ? vehicle.name : ""}｜${rec.label}`);
      });
    });

    // 綁定編輯按鈕（直接開啟保養紀錄 Modal）
    tr.querySelector(".btn-edit-rec").addEventListener("click", () => {
      startEditRecord(rec);
      renderRecordList();
    });

    // 綁定刪除按鈕
    tr.querySelector(".btn-del-rec").addEventListener("click", async () => {
      const ok = window.confirm(`確定要刪除「${rec.label}」這筆保養紀錄嗎？\n（關聯的 ${photos.length} 張照片也會一併刪除）`);
      if (!ok) return;
      try {
        const res = await api.deleteRecord(rec.id);
        showToast(res.message || "已刪除紀錄", "success");
        if (state.editingRecord && state.editingRecord.id === rec.id) {
          cancelEditRecord(false);
        }
        if (onRecordsChangedCallback) {
          await onRecordsChangedCallback();
        }
      } catch (err) {
        showToast(err.message || "刪除失敗", "error");
      }
    });

    tbody.appendChild(tr);
  });
}
