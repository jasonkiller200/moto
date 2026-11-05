/**
 * API 封裝模組：負責與後端 Flask REST API 通訊
 */

async function requestJson(url, options = {}) {
  const res = await fetch(url, options);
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

  sendAiChat(payload) {
    return requestJson("/api/ai/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  startAiChatAsync(payload) {
    return requestJson("/api/ai/chat/async", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  getAiChatJobStatus(jobId) {
    return requestJson(`/api/ai/chat/job/${encodeURIComponent(jobId)}`);
  },
};

