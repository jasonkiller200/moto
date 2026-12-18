/**
 * 保養履歷列表元件（支援分類篩選、關鍵字搜尋、多張照片預覽與燈箱檢視、開啟模態視窗編輯與刪除）
 */

import { api } from "../api.js";
import { removeOutboxItem } from "../offlineStore.js";
import { state, getActiveVehicle } from "../state.js";
import { icon } from "../icons.js";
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
  // 搜尋輸入 ~150ms debounce，避免逐字重繪整表
  let searchTimer = null;
  searchInput?.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(renderRecordList, 150);
  });
  emptyAddBtn?.addEventListener("click", () => openRecordModal(null));

  // 表頭點擊排序：日期 / 里程數（點同一欄位再切換升冪降冪；鍵盤 Enter / 空白鍵同效）
  [["th-records-date", "date"], ["th-records-odo", "odo"]].forEach(([id, field]) => {
    const th = document.getElementById(id);
    th?.addEventListener("click", () => toggleRecordSort(field));
    th?.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        toggleRecordSort(field);
      }
    });
  });
}

function toggleRecordSort(field) {
  const s = state.recordSort;
  if (s.field === field) {
    s.dir = s.dir === "desc" ? "asc" : "desc";
  } else {
    s.field = field;
    s.dir = "desc"; // 首次點新欄位：由新到舊（降冪）
  }
  renderRecordList();
}

export function syncRecordFilterOptions() {
  const catFilter = document.getElementById("record-filter-category");
  if (!catFilter) return;

  const vehicle = getActiveVehicle();
  const cats = new Set(vehicle?.category_list || []);
  state.records.forEach((r) => {
    (r.categories || (r.category ? [r.category] : [])).forEach((c) => cats.add(c));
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
    const recCats = r.categories || (r.category ? [r.category] : []);
    // 多項目紀錄：只要任一勾選項目符合即納入
    if (catVal && !recCats.includes(catVal)) return false;
    if (kw) {
      const hay = `${r.date} ${r.odometer} ${recCats.join(" ")} ${r.oil_spec} ${r.notes}`.toLowerCase();
      if (!hay.includes(kw)) return false;
    }
    return true;
  });

  // 表頭排序箭頭（active = 目前排序欄位；同時同步 aria-sort 供螢幕讀取器）
  const setArrow = (arrowId, field, thId) => {
    const el = document.getElementById(arrowId);
    if (!el) return;
    const active = state.recordSort.field === field;
    el.textContent = active ? (state.recordSort.dir === "desc" ? "↓" : "↑") : "↕";
    el.classList.toggle("active", active);
    document.getElementById(thId)?.setAttribute("aria-sort", active ? (state.recordSort.dir === "desc" ? "descending" : "ascending") : "none");
  };
  setArrow("sort-arrow-date", "date", "th-records-date");
  setArrow("sort-arrow-odo", "odo", "th-records-odo");

  // 排序（預設依里程降冪與後端一致；ISO 日期字串可直接字典序比較）
  const { field: sortField, dir: sortDir } = state.recordSort;
  const mul = sortDir === "asc" ? 1 : -1;
  const sorted = [...filtered].sort((a, b) => {
    const av = sortField === "date" ? a.date : Number(a.odometer) || 0;
    const bv = sortField === "date" ? b.date : Number(b.odometer) || 0;
    if (av === bv) return 0;
    return (av > bv ? 1 : -1) * mul;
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

  sorted.forEach((rec) => {
    const tr = document.createElement("tr");
    tr.classList.add("record-main-row");
    if (state.editingRecord && state.editingRecord.id === rec.id) {
      tr.classList.add("editing-row");
    }

    // 無障礙：整列可聚焦、Enter / 空白鍵展開明細
    tr.setAttribute("tabindex", "0");

    const recCats = rec.categories || (rec.category ? [rec.category] : []);
    const photos = rec.photo_urls || [];
    let photoCellHtml = `<span class="text-muted">—</span>`;
    if (photos.length > 0) {
      const previewThumbs = photos
        .slice(0, 3)
        .map(
          (url, idx) =>
            `<img src="${escapeHtml(url)}" loading="lazy" class="table-thumb" data-photo-idx="${idx}" alt="憑證 ${idx + 1}" title="點擊放大檢視 (${idx + 1}/${photos.length})" />`
        )
        .join("");
      const moreBadge =
        photos.length > 3
          ? `<button type="button" class="photo-more-badge" data-photo-idx="3">+${photos.length - 3} 張</button>`
          : `<button type="button" class="badge badge-info" style="cursor:pointer;" data-photo-idx="0">${icon("camera", 14)} ${photos.length} 張</button>`;
      photoCellHtml = `<div class="table-photo-stack">${previewThumbs}${moreBadge}</div>`;
    }

    const expanded = state.expandedRecordId === rec.id;
    tr.setAttribute("aria-expanded", String(expanded));
    const catBadges = recCats.length
      ? recCats.map((c) => `<span class="badge badge-category" style="margin: 0 4px 2px 0;">${escapeHtml(c)}</span>`).join("")
      : `<span class="text-muted">—</span>`;
    const pendingBadge =
      rec._pending || rec._pendingEdit
        ? rec._syncStatus === "failed"
          ? ` <span class="badge badge-sync-error" title="${escapeHtml(rec._syncError || "同步失敗")}">同步失敗</span>`
          : rec._pendingEdit
            ? ` <span class="badge badge-pending" title="修改已暫存於手機，筆電開機後自動上傳">修改待上傳</span>`
            : ` <span class="badge badge-pending" title="暫存於手機，筆電開機後自動上傳">待上傳</span>`
        : "";

    tr.innerHTML = `
      <td data-label="日期"><span class="rec-row-caret ${expanded ? "open" : ""}" aria-hidden="true">▸</span>${escapeHtml(rec.date)}${pendingBadge}</td>
      <td class="odo-cell" data-label="里程數"><span class="odo-badge">${Number(rec.odometer).toLocaleString()} km</span></td>
      <td data-label="保養項目">${catBadges}</td>
      <td data-label="油品 / 零件規格">${escapeHtml(rec.oil_spec || "—")}</td>
      <td class="cost-cell" data-label="花費">$ ${Number(rec.cost || 0).toLocaleString("zh-TW", { maximumFractionDigits: 1 })}</td>
      <td class="photo-cell" data-label="憑證照片">${photoCellHtml}</td>
      <td class="notes-cell" data-label="備註">${escapeHtml(rec.notes || "")}</td>
      <td class="text-right" data-label="操作">
        <div class="row-actions">
          <button type="button" class="btn btn-sm btn-outline btn-edit-rec" title="編輯此筆紀錄">${icon("pencil", 14)} 編輯</button>
          <button type="button" class="btn btn-sm btn-danger-outline btn-del-rec" aria-label="${rec._pending ? "移除待上傳紀錄" : rec._pendingEdit ? "放棄待上傳修改" : "刪除紀錄"}" title="${rec._pending ? "從手機待上傳區移除此筆紀錄" : rec._pendingEdit ? "放棄手機上待上傳的修改" : "刪除此筆紀錄"}">${icon("trash", 14)}</button>
        </div>
      </td>
    `;

    // 綁定多張照片檢視燈箱
    tr.querySelectorAll("[data-photo-idx]").forEach((el) => {
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        const idx = Number(el.getAttribute("data-photo-idx") || 0);
        const vehicle = getActiveVehicle();
        openLightbox(photos, idx, `${vehicle ? vehicle.name : ""}｜${rec.label}`);
      });
    });

    // 點擊列展開 / 收合明細（按鈕、照片、連結不觸發）
    tr.addEventListener("click", (e) => {
      if (e.target.closest("button, a, img, label, input, select, textarea")) return;
      state.expandedRecordId = expanded ? null : rec.id;
      renderRecordList();
    });

    // 鍵盤展開 / 收合明細（Enter / 空白鍵，與點擊同效）
    tr.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" && e.key !== " ") return;
      if (e.target.closest("button, a, img, label, input, select, textarea")) return;
      e.preventDefault();
      state.expandedRecordId = expanded ? null : rec.id;
      renderRecordList();
    });

    // 綁定編輯按鈕（直接開啟保養紀錄 Modal）
    tr.querySelector(".btn-edit-rec").addEventListener("click", () => {
      startEditRecord(rec);
      renderRecordList();
    });

    // 綁定刪除按鈕（若為手機待上傳紀錄或待上傳修改，先從 outbox 移除）
    tr.querySelector(".btn-del-rec").addEventListener("click", async () => {
      if (rec._pending && rec.client_uuid) {
        const ok = window.confirm(`確定要從手機待上傳清單移除「${rec.label}」嗎？`);
        if (!ok) return;
        await removeOutboxItem(rec.client_uuid);
        showToast("已從待上傳清單移除", "success");
        if (onRecordsChangedCallback) await onRecordsChangedCallback();
        return;
      }
      if (rec._pendingEdit && rec._editClientUuid) {
        const ok = window.confirm(`確定要放棄「${rec.label}」在手機上尚未上傳的修改嗎？（主機原本的紀錄不會被刪除）`);
        if (!ok) return;
        await removeOutboxItem(rec._editClientUuid);
        showToast("已放棄待上傳的修改", "success");
        if (onRecordsChangedCallback) await onRecordsChangedCallback();
        return;
      }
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

    // 展開狀態：緊接主列插入明細列（全部照片、規格、花費、備註）
    if (expanded) {
      const detailTr = document.createElement("tr");
      detailTr.className = "rec-detail-row";
      detailTr.innerHTML = buildRecordDetailHtml(rec, recCats, photos);
      detailTr.querySelectorAll("[data-photo-idx]").forEach((el) => {
        el.addEventListener("click", () => {
          const idx = Number(el.getAttribute("data-photo-idx") || 0);
          const vehicle = getActiveVehicle();
          openLightbox(photos, idx, `${vehicle ? vehicle.name : ""}｜${rec.label}`);
        });
      });
      tbody.appendChild(detailTr);
    }
  });
}

// 展開列的明細內容：本次保養項目、規格、花費、完整備註與全部照片
function buildRecordDetailHtml(rec, recCats, photos) {
  const photoHtml = photos.length
    ? `
      <div class="rec-detail-section">
        <span class="rec-detail-label">${icon("camera", 14)} 憑證照片（共 ${photos.length} 張，點擊放大）</span>
        <div class="rec-detail-photos">
          ${photos.map((url, idx) => `<img src="${escapeHtml(url)}" loading="lazy" data-photo-idx="${idx}" alt="照片 ${idx + 1}" title="點擊放大 (${idx + 1}/${photos.length})" />`).join("")}
        </div>
      </div>
    `
    : "";

  return `
    <td colspan="8">
      <div class="rec-detail">
        <div class="rec-detail-section">
          <span class="rec-detail-label">${icon("wrench", 14)} 本次保養項目：</span>
          ${
            recCats.length
              ? recCats.map((c) => `<span class="badge badge-category" style="margin: 0 4px 0 0;">${escapeHtml(c)}</span>`).join("")
              : `<span class="text-muted">未分類</span>`
          }
        </div>
        <div class="rec-detail-section">
          <span class="rec-detail-label">${icon("droplet", 14)} 油品 / 零件規格：</span>
          <span>${escapeHtml(rec.oil_spec || "未填寫")}</span>
        </div>
        <div class="rec-detail-section">
          <span class="rec-detail-label">${icon("wallet", 14)} 本次花費：</span>
          <span class="odo-badge">$ ${Number(rec.cost || 0).toLocaleString("zh-TW", { maximumFractionDigits: 1 })} 元</span>
        </div>
        <div class="rec-detail-section">
          <span class="rec-detail-label">${icon("stickyNote", 14)} 備註：</span>
          <div class="rec-detail-notes">${escapeHtml(rec.notes || "無")}</div>
        </div>
        ${photoHtml}
      </div>
    </td>
  `;
}
