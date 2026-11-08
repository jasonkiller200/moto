/**
 * API 封裝模組：負責與後端 Flask REST API 通訊
 */

// 單一請求逾時（含大照片上傳與 AI 啟動），避免斷線時 fetch 永遠 pending
const REQUEST_TIMEOUT_MS = 60000;

async function requestJson(url, options = {}) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), REQUEST_TIMEOUT_MS);
  let res;
  try {
    res = await fetch(url, { ...options, signal: ctrl.signal });
  } catch (err) {
    // fetch 本身的網路層錯誤（斷線 / 主機關機 / 逾時），轉為清楚的中文提示
    if (err && err.name === "AbortError") {
      throw new Error("請求逾時，請確認車庫主機連線是否正常");
    }
    throw new Error("網路連線中斷，請確認 Wi-Fi 是否連在區網、車庫主機是否啟動");
  } finally {
    clearTimeout(timer);
  }
  let data = {};
  try {
    data = await res.json();
  } catch (_) {
    // ignore non-json
  }
  if (!res.ok) {
    throw new Error(data.error || `請求失敗 (${res.status})`);
  }
  return data;
}

export const api = {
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

  updateVehicleOdometer(vehicleId, odometer) {
    return requestJson(`/api/vehicles/${vehicleId}/odometer`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ odometer }),
    });
  },

  createRecord(vehicleId, formData) {
    return requestJson(`/api/vehicles/${vehicleId}/records`, {
      method: "POST",
      body: formData,
    });
  },

  updateRecord(recordId, formData) {
    return requestJson(`/api/records/${recordId}`, {
      method: "PUT",
      body: formData,
    });
  },

  deleteRecord(recordId) {
    return requestJson(`/api/records/${recordId}`, {
      method: "DELETE",
    });
  },

  createPart(vehicleId, formData) {
    return requestJson(`/api/vehicles/${vehicleId}/parts`, {
      method: "POST",
      body: formData,
    });
  },

  updatePart(partId, formData) {
    return requestJson(`/api/parts/${partId}`, {
      method: "PUT",
      body: formData,
    });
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

