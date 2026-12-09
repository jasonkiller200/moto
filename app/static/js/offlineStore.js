/**
 * 離線資料儲存與待傳佇列（IndexedDB）
 *
 * 負責在筆電主機關機 / 無網路時：
 * 1. 將手機端新增的保養紀錄（含壓縮後照片 Blob）、新增零件、里程更新、庫存增減存入 IndexedDB `outbox`
 * 2. 在顯示儀表板時，將該車尚未上傳的佇列項目疊加（overlay）到畫面上，標示「待上傳」
 * 3. 支援在上傳前從手機端取消（刪除）尚未上傳的項目
 */

const DB_NAME = "garage_offline_db";
const DB_VERSION = 1;
const STORE_OUTBOX = "outbox";

// 追蹤為離線預覽建立的 blob URL，避免記憶體洩漏
let activeBlobUrls = [];

export function newClientUuid() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

function openOfflineDb() {
  return new Promise((resolve, reject) => {
    if (typeof indexedDB === "undefined") {
      reject(new Error("瀏覽器不支援 IndexedDB"));
      return;
    }
    const req = indexedDB.open(DB_NAME, DB_VERSION);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(STORE_OUTBOX)) {
        const store = db.createObjectStore(STORE_OUTBOX, { keyPath: "client_uuid" });
        store.createIndex("created_at", "created_at", { unique: false });
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error || new Error("無法開啟離線資料庫"));
  });
}

/**
 * 壓縮手機相機拍攝的大圖（長邊上限 1600px、JPEG 品質 0.84），減少手機儲存空間與之後上傳時間。
 * 小於 500KB 或壓縮失敗時直接回傳原檔。
 */
export async function compressPhotoBlob(file, maxSide = 1600, quality = 0.84) {
  if (!file || typeof file.size !== "number" || file.size <= 500 * 1024) {
    return {
      name: file?.name || "photo.jpg",
      type: file?.type || "image/jpeg",
      blob: file,
    };
  }
  try {
    const bitmap = await createImageBitmap(file);
    const { width, height } = bitmap;
    const scale = Math.min(1, maxSide / Math.max(width, height));
    const targetW = Math.max(1, Math.round(width * scale));
    const targetH = Math.max(1, Math.round(height * scale));

    const canvas = document.createElement("canvas");
    canvas.width = targetW;
    canvas.height = targetH;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(bitmap, 0, 0, targetW, targetH);
    if (typeof bitmap.close === "function") bitmap.close();

    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", quality));
    if (!blob || blob.size >= file.size) {
      return { name: file.name || "photo.jpg", type: file.type || "image/jpeg", blob: file };
    }
    const baseName = (file.name || "photo").replace(/\.[^.]+$/, "");
    return {
      name: `${baseName}.jpg`,
      type: "image/jpeg",
      blob,
    };
  } catch (_) {
    return {
      name: file.name || "photo.jpg",
      type: file.type || "image/jpeg",
      blob: file,
    };
  }
}

function notifyOutboxChanged() {
  window.dispatchEvent(new CustomEvent("garage:outbox-changed"));
  // Android Chrome：註冊 Background Sync，讓網路恢復時即使 App 在背景也能嘗試同步
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.ready
      .then((reg) => {
        if (reg && "sync" in reg) {
          return reg.sync.register("garage-outbox-sync");
        }
      })
      .catch(() => {});
  }
}

export async function enqueueMutation({ client_uuid, type, vehicle_id, payload, files = [] }) {
  const photos = [];
  for (const f of files || []) {
    if (f) {
      photos.push(await compressPhotoBlob(f));
    }
  }
  const db = await openOfflineDb();
  let finalUuid = client_uuid || newClientUuid();

  // 若針對同一筆既有紀錄 / 零件重複離線編輯，直接覆寫佇列中的同一筆修改項目
  if (type === "update_record" || type === "update_part" || type === "update_odometer") {
    const existing = await new Promise((resolve) => {
      const tx = db.transaction(STORE_OUTBOX, "readonly");
      const req = tx.objectStore(STORE_OUTBOX).getAll();
      req.onsuccess = () => resolve(req.result || []);
      req.onerror = () => resolve([]);
    });
    const match = existing.find((it) => {
      if (it.type !== type) return false;
      if (type === "update_record") return Number(it.payload?.record_id) === Number(payload?.record_id);
      if (type === "update_part") return Number(it.payload?.part_id) === Number(payload?.part_id);
      if (type === "update_odometer") return Number(it.vehicle_id) === Number(vehicle_id);
      return false;
    });
    if (match) {
      finalUuid = match.client_uuid;
    }
  }

  const item = {
    client_uuid: finalUuid,
    type,
    vehicle_id: Number(vehicle_id),
    payload: payload || {},
    photos,
    created_at: new Date().toISOString(),
    status: "pending",
    error: "",
  };
  await new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_OUTBOX, "readwrite");
    tx.objectStore(STORE_OUTBOX).put(item);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
  db.close();
  notifyOutboxChanged();
  return item;
}

/**
 * 直接更新手機待上傳佇列中的既有項目（例如離線新增後又點「編輯」修改內容或照片）
 */
export async function updateOutboxItem(client_uuid, { vehicle_id, payload, files = null, stockDelta = null }) {
  let compressedPhotos = null;
  if (Array.isArray(files)) {
    compressedPhotos = [];
    for (const f of files) {
      if (f) {
        compressedPhotos.push(await compressPhotoBlob(f));
      }
    }
  }

  const db = await openOfflineDb();
  const updated = await new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_OUTBOX, "readwrite");
    const store = tx.objectStore(STORE_OUTBOX);
    const getReq = store.get(client_uuid);
    let resultItem = null;
    getReq.onsuccess = () => {
      const existing = getReq.result;
      if (!existing) return;
      if (vehicle_id !== undefined && vehicle_id !== null) {
        existing.vehicle_id = Number(vehicle_id);
      }
      if (payload) {
        existing.payload = { ...(existing.payload || {}), ...payload };
      }
      if (stockDelta !== null && existing.payload) {
        existing.payload.stock_qty = Math.max(0, (Number(existing.payload.stock_qty) || 0) + Number(stockDelta));
      }
      if (compressedPhotos !== null) {
        existing.photos = compressedPhotos;
      }
      existing.status = "pending";
      existing.error = "";
      store.put(existing);
      resultItem = existing;
    };
    tx.oncomplete = () => resolve(resultItem);
    tx.onerror = () => reject(tx.error);
  });
  db.close();
  notifyOutboxChanged();
  return updated;
}

export async function listOutbox() {
  try {
    const db = await openOfflineDb();
    const items = await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE_OUTBOX, "readonly");
      const req = tx.objectStore(STORE_OUTBOX).getAll();
      req.onsuccess = () => resolve(req.result || []);
      req.onerror = () => reject(req.error);
    });
    db.close();
    items.sort((a, b) => (a.created_at < b.created_at ? -1 : a.created_at > b.created_at ? 1 : 0));
    return items;
  } catch (_) {
    return [];
  }
}

export async function removeOutboxItem(client_uuid) {
  const db = await openOfflineDb();
  await new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_OUTBOX, "readwrite");
    tx.objectStore(STORE_OUTBOX).delete(client_uuid);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
  db.close();
  notifyOutboxChanged();
}

export async function markOutboxItemFailed(client_uuid, errorMsg) {
  const db = await openOfflineDb();
  await new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_OUTBOX, "readwrite");
    const store = tx.objectStore(STORE_OUTBOX);
    const getReq = store.get(client_uuid);
    getReq.onsuccess = () => {
      const val = getReq.result;
      if (val) {
        val.status = "failed";
        val.error = String(errorMsg || "同步失敗");
        store.put(val);
      }
    };
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
  db.close();
  notifyOutboxChanged();
}

export async function resetFailedOutboxItems() {
  const db = await openOfflineDb();
  await new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_OUTBOX, "readwrite");
    const store = tx.objectStore(STORE_OUTBOX);
    const req = store.getAll();
    req.onsuccess = () => {
      for (const it of req.result || []) {
        if (it.status === "failed") {
          it.status = "pending";
          it.error = "";
          store.put(it);
        }
      }
    };
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
  db.close();
  notifyOutboxChanged();
}

/**
 * 將該車在 outbox 中尚未上傳的項目疊加到 dashboard 資料上，
 * 讓使用者離線新增後立刻在保養列表、零件庫、KPI 與目前里程看到變化。
 */
export async function applyOutboxOverlay(vehicleId, data) {
  // 釋放上一輪為離線照片建立的 blob URL
  activeBlobUrls.forEach((u) => URL.revokeObjectURL(u));
  activeBlobUrls = [];

  const allItems = await listOutbox();
  const vItems = allItems.filter((it) => Number(it.vehicle_id) === Number(vehicleId));
  if (!vItems.length) return data;

  const existingRecordUuids = new Set((data.records || []).map((r) => r.client_uuid).filter(Boolean));
  const existingPartUuids = new Set((data.parts || []).map((p) => p.client_uuid).filter(Boolean));

  const pendingRecords = [];
  const pendingParts = [];

  for (const it of vItems) {
    if (it.type === "create_record") {
      if (existingRecordUuids.has(it.client_uuid)) continue;
      const p = it.payload || {};
      const cats = Array.isArray(p.categories) ? p.categories : p.category ? [p.category] : [];
      const photoUrls = (it.photos || []).map((ph) => {
        const u = URL.createObjectURL(ph.blob);
        activeBlobUrls.push(u);
        return u;
      });
      const odo = Number(p.odometer) || 0;
      const cost = Number(p.cost) || 0;
      pendingRecords.push({
        id: `pending-${it.client_uuid}`,
        client_uuid: it.client_uuid,
        vehicle_id: Number(vehicleId),
        date: p.date || "",
        odometer: odo,
        category: cats[0] || "",
        categories: cats,
        oil_spec: p.oil_spec || "",
        cost,
        photo_names: [],
        photo_urls: photoUrls,
        _offlinePhotos: it.photos || [],
        notes: p.notes || "",
        label: `${p.date || ""}｜${cats.join("、") || "未分類"}｜${odo} km`,
        _pending: true,
        _syncStatus: it.status,
        _syncError: it.error || "",
      });
    } else if (it.type === "update_record") {
      const p = it.payload || {};
      const target = (data.records || []).find((r) => Number(r.id) === Number(p.record_id));
      if (target) {
        const cats = Array.isArray(p.categories) ? p.categories : p.category ? [p.category] : target.categories || [];
        const odo = Number(p.odometer ?? target.odometer) || 0;
        const cost = Number(p.cost ?? target.cost) || 0;
        const keptNames = Array.isArray(p.keep_photos) ? p.keep_photos : target.photo_names || [];
        const offlineUrls = (it.photos || []).map((ph) => {
          const u = URL.createObjectURL(ph.blob);
          activeBlobUrls.push(u);
          return u;
        });
        target.date = p.date || target.date;
        target.odometer = odo;
        target.category = cats[0] || "";
        target.categories = cats;
        target.oil_spec = p.oil_spec ?? target.oil_spec;
        target.cost = cost;
        target.notes = p.notes ?? target.notes;
        target.photo_names = keptNames;
        target.photo_urls = [...keptNames.map((n) => `/media/${n}`), ...offlineUrls];
        target._offlinePhotos = it.photos || [];
        target.label = `${target.date || ""}｜${cats.join("、") || "未分類"}｜${odo} km`;
        target._pendingEdit = true;
        target._editClientUuid = it.client_uuid;
        target._syncStatus = it.status;
        target._syncError = it.error || "";
      }
    } else if (it.type === "create_part") {
      if (existingPartUuids.has(it.client_uuid)) continue;
      const p = it.payload || {};
      const photoUrls = (it.photos || []).map((ph) => {
        const u = URL.createObjectURL(ph.blob);
        activeBlobUrls.push(u);
        return u;
      });
      const stockQty = Math.max(0, Number(p.stock_qty) || 0);
      const reorderPoint = Math.max(0, Number(p.reorder_point) || 0);
      pendingParts.push({
        id: `pending-${it.client_uuid}`,
        client_uuid: it.client_uuid,
        vehicle_id: Number(vehicleId),
        name: p.name || "",
        part_number: p.part_number || "",
        category: p.category || "",
        spec: p.spec || "",
        reference_price: Number(p.reference_price) || 0,
        photo_names: [],
        photo_urls: photoUrls,
        _offlinePhotos: it.photos || [],
        notes: p.notes || "",
        stock_qty: stockQty,
        reorder_point: reorderPoint,
        low_stock: reorderPoint > 0 && stockQty <= reorderPoint,
        _pending: true,
        _syncStatus: it.status,
        _syncError: it.error || "",
      });
    } else if (it.type === "update_part") {
      const p = it.payload || {};
      const target = (data.parts || []).find((pt) => Number(pt.id) === Number(p.part_id));
      if (target) {
        const keptNames = Array.isArray(p.keep_photos) ? p.keep_photos : target.photo_names || [];
        const offlineUrls = (it.photos || []).map((ph) => {
          const u = URL.createObjectURL(ph.blob);
          activeBlobUrls.push(u);
          return u;
        });
        const stockQty = Math.max(0, Number(p.stock_qty ?? target.stock_qty) || 0);
        const reorderPoint = Math.max(0, Number(p.reorder_point ?? target.reorder_point) || 0);
        target.name = p.name || target.name;
        target.part_number = p.part_number ?? target.part_number;
        target.category = p.category ?? target.category;
        target.spec = p.spec ?? target.spec;
        target.reference_price = Number(p.reference_price ?? target.reference_price) || 0;
        target.notes = p.notes ?? target.notes;
        target.stock_qty = stockQty;
        target.reorder_point = reorderPoint;
        target.low_stock = reorderPoint > 0 && stockQty <= reorderPoint;
        target.photo_names = keptNames;
        target.photo_urls = [...keptNames.map((n) => `/media/${n}`), ...offlineUrls];
        target._offlinePhotos = it.photos || [];
        target._pendingEdit = true;
        target._editClientUuid = it.client_uuid;
        target._syncStatus = it.status;
        target._syncError = it.error || "";
      }
    } else if (it.type === "adjust_stock") {
      const p = it.payload || {};
      const target = (data.parts || []).find((pt) => Number(pt.id) === Number(p.part_id));
      if (target) {
        target.stock_qty = Math.max(0, (Number(target.stock_qty) || 0) + (Number(p.delta) || 0));
        target.low_stock = target.reorder_point > 0 && target.stock_qty <= target.reorder_point;
        target._pendingStock = true;
      }
    } else if (it.type === "update_odometer") {
      const p = it.payload || {};
      const odo = Number(p.odometer) || 0;
      if (data.vehicle) {
        data.vehicle.current_odometer = odo;
        data.vehicle._pendingOdo = true;
      }
    }
  }

  const allRecords = [...pendingRecords, ...(data.records || [])];
  allRecords.sort((a, b) => (Number(b.odometer) || 0) - (Number(a.odometer) || 0));
  const allParts = [...pendingParts, ...(data.parts || [])];

  const lastMaintOdo = allRecords.length ? Number(allRecords[0].odometer) || 0 : 0;
  const curOdo = Number(data.vehicle?.current_odometer) || 0;
  const latestOdo = Math.max(lastMaintOdo, curOdo);
  if (data.vehicle && lastMaintOdo > curOdo) {
    data.vehicle = { ...data.vehicle, current_odometer: latestOdo };
  }
  const totalCost = allRecords.reduce((acc, r) => acc + (Number(r.cost) || 0), 0);

  return {
    ...data,
    records: allRecords,
    parts: allParts,
    stats: {
      ...(data.stats || {}),
      total_records: allRecords.length,
      total_cost: Math.round(totalCost * 10) / 10,
      latest_odometer: latestOdo,
      last_maintenance_odometer: lastMaintOdo,
      total_parts: allParts.length,
    },
  };
}
