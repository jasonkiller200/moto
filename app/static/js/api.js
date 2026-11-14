/**
 * API 封裝模組：負責與後端 Flask REST API 通訊
 */

import { enqueueMutation, newClientUuid, updateOutboxItem } from "./offlineStore.js";

// 單一請求逾時（含大照片上傳與 AI 啟動），避免斷線時 fetch 永遠 pending
const REQUEST_TIMEOUT_MS = 60000;
// 可離線暫存的寫入操作逾時（筆電關機時不必苦等 60 秒即可轉存手機）
const OFFLINE_CAPABLE_TIMEOUT_MS = 6000;

// 連線狀態事件：讓 UI 顯示「離線檢視模式」（資料來自 Service Worker 快取）
function emitConnectivity(offline, cachedAt = null) {
  window.dispatchEvent(new CustomEvent("garage:connectivity", { detail: { offline, cachedAt } }));
}

async function requestJson(url, options = {}) {
  const timeoutMs = options.timeoutMs || REQUEST_TIMEOUT_MS;
  const fetchOptions = { ...options };
  delete fetchOptions.timeoutMs;

  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  let res;
  try {
    res = await fetch(url, { ...fetchOptions, signal: ctrl.signal });
  } catch (err) {
    emitConnectivity(true);
    // fetch 本身的網路層錯誤（斷線 / 主機關機 / 逾時），轉為清楚的中文提示並標記 isNetworkError
    const netErr = new Error(
      err && err.name === "AbortError"
        ? "請求逾時，請確認車庫主機連線是否正常"
        : "網路連線中斷，請確認 Wi-Fi 是否連在區網、車庫主機是否啟動"
    );
    netErr.isNetworkError = true;
    throw netErr;
  } finally {
    clearTimeout(timer);
  }
  if (res.headers.get("X-SW-From-Cache") === "1") {
    emitConnectivity(true, res.headers.get("X-SW-Cached-At"));
  } else if (res.headers.get("X-SW-Offline") === "1") {
    emitConnectivity(true);
  } else {
    emitConnectivity(false);
  }
  let data = {};
  try {
    data = await res.json();
  } catch (_) {
    // ignore non-json
  }
  if (!res.ok) {
    const httpErr = new Error(data.error || `請求失敗 (${res.status})`);
    httpErr.status = res.status;
    throw httpErr;
  }
  return data;
}

export const api = {
  async checkHealth(timeoutMs = 2500) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const res = await fetch("/api/health", { cache: "no-store", signal: ctrl.signal });
      return res.ok;
    } catch (_) {
      return false;
    } finally {
      clearTimeout(timer);
    }
  },

  getBootstrap() {
    return requestJson("/api/bootstrap");
  },

  getVehicleDashboard(vehicleId) {
    return requestJson(`/api/vehicles/${vehicleId}/dashboard`);
  },

  createVehicle(payload) {
    return requestJson("/api/vehicles", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  updateVehicle(vehicleId, payload) {
    return requestJson(`/api/vehicles/${vehicleId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  deleteVehicle(vehicleId) {
    return requestJson(`/api/vehicles/${vehicleId}`, {
      method: "DELETE",
    });
  },

  async updateVehicleOdometer(vehicleId, odometer) {
    const clientUuid = newClientUuid();
    const isKnownOffline = document.body.classList.contains("is-offline") || navigator.onLine === false;
    try {
      return await requestJson(`/api/vehicles/${vehicleId}/odometer`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ odometer }),
        timeoutMs: isKnownOffline ? 2000 : OFFLINE_CAPABLE_TIMEOUT_MS,
      });
    } catch (err) {
      if (!err.isNetworkError) throw err;
      await enqueueMutation({
        client_uuid: clientUuid,
        type: "update_odometer",
        vehicle_id: vehicleId,
        payload: { odometer: Number(odometer) || 0 },
      });
      return {
        queued: true,
        message: "主機未連線，里程更新已暫存於手機（筆電開機後自動上傳）",
      };
    }
  },

  async createRecord(vehicleId, formData) {
    const clientUuid = formData.get("client_uuid") || newClientUuid();
    formData.set("client_uuid", clientUuid);
    const files = formData.getAll("photos").filter((f) => f && f.size > 0);
    const isKnownOffline = document.body.classList.contains("is-offline") || navigator.onLine === false;
    const timeoutMs = isKnownOffline ? 2000 : files.length ? 15000 : OFFLINE_CAPABLE_TIMEOUT_MS;
    try {
      return await requestJson(`/api/vehicles/${vehicleId}/records`, {
        method: "POST",
        body: formData,
        timeoutMs,
      });
    } catch (err) {
      if (!err.isNetworkError) throw err;
      let cats = [];
      try {
        cats = JSON.parse(formData.get("categories") || "[]");
      } catch (_) {
        cats = [];
      }
      await enqueueMutation({
        client_uuid: clientUuid,
        type: "create_record",
        vehicle_id: vehicleId,
        payload: {
          date: formData.get("date") || "",
          odometer: Number(formData.get("odometer") || 0),
          categories: cats,
          oil_spec: formData.get("oil_spec") || "",
          cost: Number(formData.get("cost") || 0),
          notes: formData.get("notes") || "",
        },
        files,
      });
      return {
        queued: true,
        message: "主機未連線，保養紀錄與照片已暫存於手機（筆電開機後自動上傳）",
      };
    }
  },

  async updateRecord(recordId, formData) {
    const vehicleId = Number(formData.get("vehicle_id") || 0);
    const files = formData.getAll("photos").filter((f) => f && f.size > 0);
    let cats = [];
    try {
      cats = JSON.parse(formData.get("categories") || "[]");
    } catch (_) {
      cats = [];
    }
    let keepPhotos = [];
    try {
      keepPhotos = JSON.parse(formData.get("keep_photos") || "[]");
    } catch (_) {
      keepPhotos = [];
    }
    const payload = {
      date: formData.get("date") || "",
      odometer: Number(formData.get("odometer") || 0),
      categories: cats,
      oil_spec: formData.get("oil_spec") || "",
      cost: Number(formData.get("cost") || 0),
      notes: formData.get("notes") || "",
    };

    if (String(recordId).startsWith("pending-")) {
      const clientUuid = String(recordId).slice("pending-".length);
      await updateOutboxItem(clientUuid, {
        vehicle_id: vehicleId,
        payload,
        files,
      });
      return {
        queued: true,
        message: "已更新手機上的待上傳保養紀錄（筆電開機後自動上傳）",
      };
    }

    const isKnownOffline = document.body.classList.contains("is-offline") || navigator.onLine === false;
    const timeoutMs = isKnownOffline ? 2000 : files.length ? 15000 : OFFLINE_CAPABLE_TIMEOUT_MS;
    try {
      return await requestJson(`/api/records/${recordId}`, {
        method: "PUT",
        body: formData,
        timeoutMs,
      });
    } catch (err) {
      if (!err.isNetworkError) throw err;
      await enqueueMutation({
        type: "update_record",
        vehicle_id: vehicleId,
        payload: {
          ...payload,
          record_id: Number(recordId),
          keep_photos: keepPhotos,
        },
        files,
      });
      return {
        queued: true,
        message: "主機未連線，保養紀錄修改已暫存於手機（筆電開機後自動上傳）",
      };
    }
  },

  deleteRecord(recordId) {
    return requestJson(`/api/records/${recordId}`, {
      method: "DELETE",
    });
  },

  async createPart(vehicleId, formData) {
    const clientUuid = formData.get("client_uuid") || newClientUuid();
    formData.set("client_uuid", clientUuid);
    const files = formData.getAll("photos").filter((f) => f && f.size > 0);
    const isKnownOffline = document.body.classList.contains("is-offline") || navigator.onLine === false;
    const timeoutMs = isKnownOffline ? 2000 : files.length ? 15000 : OFFLINE_CAPABLE_TIMEOUT_MS;
    try {
      return await requestJson(`/api/vehicles/${vehicleId}/parts`, {
        method: "POST",
        body: formData,
        timeoutMs,
      });
    } catch (err) {
      if (!err.isNetworkError) throw err;
      await enqueueMutation({
        client_uuid: clientUuid,
        type: "create_part",
        vehicle_id: vehicleId,
        payload: {
          name: formData.get("name") || "",
          part_number: formData.get("part_number") || "",
          category: formData.get("category") || "",
          reference_price: Number(formData.get("reference_price") || 0),
          spec: formData.get("spec") || "",
          notes: formData.get("notes") || "",
          stock_qty: Number(formData.get("stock_qty") || 0),
          reorder_point: Number(formData.get("reorder_point") || 0),
        },
        files,
      });
      return {
        queued: true,
        message: "主機未連線，新零件已暫存於手機（筆電開機後自動上傳）",
      };
    }
  },

  async updatePart(partId, formData) {
    const vehicleId = Number(formData.get("vehicle_id") || 0);
    const files = formData.getAll("photos").filter((f) => f && f.size > 0);
    let keepPhotos = [];
    try {
      keepPhotos = JSON.parse(formData.get("keep_photos") || "[]");
    } catch (_) {
      keepPhotos = [];
    }
    const payload = {
      name: formData.get("name") || "",
      part_number: formData.get("part_number") || "",
      category: formData.get("category") || "",
      reference_price: Number(formData.get("reference_price") || 0),
      spec: formData.get("spec") || "",
      notes: formData.get("notes") || "",
      stock_qty: Number(formData.get("stock_qty") || 0),
      reorder_point: Number(formData.get("reorder_point") || 0),
    };

    if (String(partId).startsWith("pending-")) {
      const clientUuid = String(partId).slice("pending-".length);
      await updateOutboxItem(clientUuid, {
        vehicle_id: vehicleId,
        payload,
        files,
      });
      return {
        queued: true,
        message: "已更新手機上的待上傳零件（筆電開機後自動上傳）",
      };
    }

    const isKnownOffline = document.body.classList.contains("is-offline") || navigator.onLine === false;
    const timeoutMs = isKnownOffline ? 2000 : files.length ? 15000 : OFFLINE_CAPABLE_TIMEOUT_MS;
    try {
      return await requestJson(`/api/parts/${partId}`, {
        method: "PUT",
        body: formData,
        timeoutMs,
      });
    } catch (err) {
      if (!err.isNetworkError) throw err;
      await enqueueMutation({
        type: "update_part",
        vehicle_id: vehicleId,
        payload: {
          ...payload,
          part_id: Number(partId),
          keep_photos: keepPhotos,
        },
        files,
      });
      return {
        queued: true,
        message: "主機未連線，零件修改已暫存於手機（筆電開機後自動上傳）",
      };
    }
  },

  deletePart(partId) {
    return requestJson(`/api/parts/${partId}`, {
      method: "DELETE",
    });
  },

  setPartStock(partId, stockQty) {
    return requestJson(`/api/parts/${partId}/stock`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ stock_qty: stockQty }),
    });
  },

  async adjustPartStock(partId, delta, meta = {}) {
    if (String(partId).startsWith("pending-")) {
      const clientUuid = String(partId).slice("pending-".length);
      await updateOutboxItem(clientUuid, {
        stockDelta: Number(delta) || 0,
      });
      return {
        queued: true,
        message: "已更新手機上的待上傳零件庫存",
      };
    }
    const clientUuid = newClientUuid();
    const isKnownOffline = document.body.classList.contains("is-offline") || navigator.onLine === false;
    try {
      return await requestJson(`/api/parts/${partId}/stock`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ delta, client_uuid: clientUuid }),
        timeoutMs: isKnownOffline ? 2000 : OFFLINE_CAPABLE_TIMEOUT_MS,
      });
    } catch (err) {
      if (!err.isNetworkError) throw err;
      await enqueueMutation({
        client_uuid: clientUuid,
        type: "adjust_stock",
        vehicle_id: meta.vehicleId,
        payload: {
          part_id: partId,
          delta: Number(delta) || 0,
          part_name: meta.partName || "",
        },
      });
      return {
        queued: true,
        message: "主機未連線，庫存調整已暫存於手機（筆電開機後自動上傳）",
      };
    }
  },

  async syncSingleOutboxItem(item) {
    const { client_uuid, type, vehicle_id, payload = {}, photos = [] } = item;
    if (type === "create_record") {
      const fd = new FormData();
      fd.append("client_uuid", client_uuid);
      fd.append("vehicle_id", String(vehicle_id));
      fd.append("date", payload.date || "");
      fd.append("odometer", String(payload.odometer || 0));
      fd.append("categories", JSON.stringify(payload.categories || []));
      fd.append("oil_spec", payload.oil_spec || "");
      fd.append("cost", String(payload.cost || 0));
      fd.append("notes", payload.notes || "");
      for (const ph of photos) {
        if (ph && ph.blob) {
          fd.append("photos", ph.blob, ph.name || "photo.jpg");
        }
      }
      return requestJson(`/api/vehicles/${vehicle_id}/records`, {
        method: "POST",
        body: fd,
      });
    }
    if (type === "update_record") {
      const fd = new FormData();
      fd.append("vehicle_id", String(vehicle_id));
      fd.append("date", payload.date || "");
      fd.append("odometer", String(payload.odometer || 0));
      fd.append("categories", JSON.stringify(payload.categories || []));
      fd.append("oil_spec", payload.oil_spec || "");
      fd.append("cost", String(payload.cost || 0));
      fd.append("notes", payload.notes || "");
      fd.append("keep_photos", JSON.stringify(payload.keep_photos || []));
      for (const ph of photos) {
        if (ph && ph.blob) {
          fd.append("photos", ph.blob, ph.name || "photo.jpg");
        }
      }
      return requestJson(`/api/records/${payload.record_id}`, {
        method: "PUT",
        body: fd,
      });
    }
    if (type === "create_part") {
      const fd = new FormData();
      fd.append("client_uuid", client_uuid);
      fd.append("vehicle_id", String(vehicle_id));
      fd.append("name", payload.name || "");
      fd.append("part_number", payload.part_number || "");
      fd.append("category", payload.category || "");
      fd.append("reference_price", String(payload.reference_price || 0));
      fd.append("spec", payload.spec || "");
      fd.append("notes", payload.notes || "");
      fd.append("stock_qty", String(payload.stock_qty || 0));
      fd.append("reorder_point", String(payload.reorder_point || 0));
      for (const ph of photos) {
        if (ph && ph.blob) {
          fd.append("photos", ph.blob, ph.name || "photo.jpg");
        }
      }
      return requestJson(`/api/vehicles/${vehicle_id}/parts`, {
        method: "POST",
        body: fd,
      });
    }
    if (type === "update_part") {
      const fd = new FormData();
      fd.append("vehicle_id", String(vehicle_id));
      fd.append("name", payload.name || "");
      fd.append("part_number", payload.part_number || "");
      fd.append("category", payload.category || "");
      fd.append("reference_price", String(payload.reference_price || 0));
      fd.append("spec", payload.spec || "");
      fd.append("notes", payload.notes || "");
      fd.append("stock_qty", String(payload.stock_qty || 0));
      fd.append("reorder_point", String(payload.reorder_point || 0));
      fd.append("keep_photos", JSON.stringify(payload.keep_photos || []));
      for (const ph of photos) {
        if (ph && ph.blob) {
          fd.append("photos", ph.blob, ph.name || "photo.jpg");
        }
      }
      return requestJson(`/api/parts/${payload.part_id}`, {
        method: "PUT",
        body: fd,
      });
    }
    if (type === "adjust_stock") {
      return requestJson(`/api/parts/${payload.part_id}/stock`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ delta: payload.delta, client_uuid }),
      });
    }
    if (type === "update_odometer") {
      return requestJson(`/api/vehicles/${vehicle_id}/odometer`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ odometer: payload.odometer }),
      });
    }
    throw new Error(`未知的待傳類型：${type}`);
  },

  createBackup() {
    return requestJson("/api/backup", {
      method: "POST",
    });
  },

  getAiConfig() {
    return requestJson("/api/ai/config");
  },

  updateAiConfig(payload) {
    return requestJson("/api/ai/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  sendAiChat(payloadOrFormData) {
    if (payloadOrFormData instanceof FormData) {
      return requestJson("/api/ai/chat", {
        method: "POST",
        body: payloadOrFormData,
      });
    }
    return requestJson("/api/ai/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payloadOrFormData),
    });
  },

  startAiChatAsync(payloadOrFormData) {
    if (payloadOrFormData instanceof FormData) {
      return requestJson("/api/ai/chat/async", {
        method: "POST",
        body: payloadOrFormData,
      });
    }
    return requestJson("/api/ai/chat/async", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payloadOrFormData),
    });
  },

  getAiChatJobStatus(jobId) {
    return requestJson(`/api/ai/chat/job/${encodeURIComponent(jobId)}`);
  },

  listAiSessions(vehicleId) {
    return requestJson(`/api/vehicles/${vehicleId}/ai/sessions`);
  },

  createAiSession(vehicleId, title = "新對話") {
    return requestJson(`/api/vehicles/${vehicleId}/ai/sessions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title }),
    });
  },

  getAiSessionDetail(sessionId) {
    return requestJson(`/api/ai/sessions/${sessionId}`);
  },

  deleteAiSession(sessionId) {
    return requestJson(`/api/ai/sessions/${sessionId}`, {
      method: "DELETE",
    });
  },
};

