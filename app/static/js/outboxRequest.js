/**
 * 離線待傳項目 → HTTP 請求 的共用組裝
 *
 * 頁面端（api.js）與 Service Worker 端（sw.js）兩邊都會上傳 outbox，
 * 各 type 的 endpoint 與欄位組裝集中在此，避免兩份複製走樣
 * （加欄位只改一邊時，另一邊路徑會靜默漏欄位）。
 *
 * 回傳 { url, method, body, headers? }：
 *   - 含照片的 type 用 FormData（headers 缺省，瀏覽器自動帶 boundary）
 *   - 純 JSON 的 type 帶 Content-Type: application/json
 * 未知 type 會 throw，由呼叫端決定處理方式。
 */

function appendPhotos(fd, photos) {
  for (const ph of photos || []) {
    if (ph && ph.blob) {
      fd.append("photos", ph.blob, ph.name || "photo.jpg");
    }
  }
}

export function buildOutboxRequest(item) {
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
    appendPhotos(fd, photos);
    return { url: `/api/vehicles/${vehicle_id}/records`, method: "POST", body: fd };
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
    appendPhotos(fd, photos);
    return { url: `/api/records/${payload.record_id}`, method: "PUT", body: fd };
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
    appendPhotos(fd, photos);
    return { url: `/api/vehicles/${vehicle_id}/parts`, method: "POST", body: fd };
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
    appendPhotos(fd, photos);
    return { url: `/api/parts/${payload.part_id}`, method: "PUT", body: fd };
  }
  if (type === "adjust_stock") {
    return {
      url: `/api/parts/${payload.part_id}/stock`,
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ delta: payload.delta, client_uuid }),
    };
  }
  if (type === "update_odometer") {
    return {
      url: `/api/vehicles/${vehicle_id}/odometer`,
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ odometer: payload.odometer }),
    };
  }
  throw new Error(`未知的待傳類型：${type}`);
}
