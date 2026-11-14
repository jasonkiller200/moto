/**
 * 頂級黑手智慧車庫 — Service Worker
 *
 * 由 Flask `/sw.js` 路由提供：伺服器會自動注入
 *   __CACHE_VERSION__  依 static/ 與 index.html 的檔案內容計算的雜湊（任何前端檔案變更 → 版本自動更新）
 *   __PRECACHE_URLS__  App Shell 清單（/、所有 css/js/fonts/icons）
 *
 * 快取策略：
 *   App Shell（/ 與 /static/*）   Cache-First（版本雜湊保證更新）
 *   GET 資料 API（bootstrap / dashboard / AI 對話紀錄）  Network-First（逾時）→ 快取回退
 *   /media/*                       Stale-While-Revalidate（LRU 上限）
 *   其他（寫入、AI 對話、備份、CSV、列印、health）  不攔截，直接走網路
 */

const CACHE_VERSION = "__CACHE_VERSION__";
const PRECACHE_URLS = __PRECACHE_URLS__;

const SHELL_CACHE = `garage-shell-${CACHE_VERSION}`;
const DATA_CACHE = "garage-data-v1";
const MEDIA_CACHE = "garage-media-v1";
const MEDIA_MAX_ENTRIES = 300;
const NETWORK_TIMEOUT_MS = 4000;

// 允許離線回退的 GET API（其餘 /api/* 一律直通網路）
const DATA_API_PATTERNS = [
  /^\/api\/bootstrap$/,
  /^\/api\/vehicles\/\d+\/dashboard$/,
  /^\/api\/vehicles\/\d+\/ai\/sessions$/,
  /^\/api\/ai\/sessions\/\d+$/,
  /^\/api\/ai\/config$/,
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(SHELL_CACHE);
      // cache: "reload" 繞過 HTTP 快取，確保抓到最新檔案
      await cache.addAll(PRECACHE_URLS.map((u) => new Request(u, { cache: "reload" })));
      await self.skipWaiting();
    })()
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const keep = new Set([SHELL_CACHE, DATA_CACHE, MEDIA_CACHE]);
      const keys = await caches.keys();
      await Promise.all(keys.filter((k) => k.startsWith("garage-") && !keep.has(k)).map((k) => caches.delete(k)));
      await self.clients.claim();
    })()
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;

  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  const path = url.pathname;

  // 頁面導覽：一律回 App Shell（支援 /?action=... 捷徑參數）
  if (req.mode === "navigate" && path === "/") {
    event.respondWith(shellFirst(new Request("/")));
    return;
  }

  if (path.startsWith("/static/") || path === "/favicon.svg" || path === "/favicon.ico" || path === "/manifest.webmanifest") {
    event.respondWith(shellFirst(req));
    return;
  }

  if (DATA_API_PATTERNS.some((re) => re.test(path))) {
    event.respondWith(networkFirstData(req));
    return;
  }

  if (path.startsWith("/media/")) {
    event.respondWith(staleWhileRevalidateMedia(event, req));
    return;
  }
  // 其他請求不攔截
});

// ---------- App Shell：Cache-First（忽略 ?v= 查詢字串） ----------
async function shellFirst(req) {
  const cache = await caches.open(SHELL_CACHE);
  const hit = await cache.match(req, { ignoreSearch: true });
  if (hit) return hit;
  try {
    const res = await fetch(req);
    if (res.ok) cache.put(req, res.clone());
    return res;
  } catch (err) {
    return new Response("離線中，且此資源尚未快取", { status: 503, headers: { "Content-Type": "text/plain; charset=utf-8" } });
  }
}

// ---------- 資料 API：Network-First，逾時或失敗改用快取 ----------
function fetchWithTimeout(req, ms) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), ms);
  return fetch(req, { signal: ctrl.signal }).finally(() => clearTimeout(timer));
}

async function networkFirstData(req) {
  const cache = await caches.open(DATA_CACHE);
  try {
    const res = await fetchWithTimeout(req, NETWORK_TIMEOUT_MS);
    if (res.ok) {
      // 存入快取時附上時間戳，離線回退時讓前端顯示「資料更新於」
      const body = await res.clone().arrayBuffer();
      const headers = new Headers(res.headers);
      headers.set("X-SW-Cached-At", new Date().toISOString());
      await cache.put(req, new Response(body, { status: res.status, statusText: res.statusText, headers }));
    }
    return res;
  } catch (err) {
    const hit = await cache.match(req);
    if (hit) {
      const headers = new Headers(hit.headers);
      headers.set("X-SW-From-Cache", "1");
      const body = await hit.arrayBuffer();
      return new Response(body, { status: hit.status, statusText: hit.statusText, headers });
    }
    return new Response(JSON.stringify({ error: "離線中，且此資料尚未快取（請在連上車庫主機時先開啟一次）", offline: true }), {
      status: 503,
      headers: { "Content-Type": "application/json; charset=utf-8", "X-SW-Offline": "1" },
    });
  }
}

// ---------- 照片：Stale-While-Revalidate + LRU 上限 ----------
async function staleWhileRevalidateMedia(event, req) {
  const cache = await caches.open(MEDIA_CACHE);
  const hit = await cache.match(req);
  const update = fetch(req)
    .then(async (res) => {
      if (res.ok) {
        await cache.put(req, res.clone());
        await trimCache(cache, MEDIA_MAX_ENTRIES);
      }
      return res;
    })
    .catch(() => null);

  if (hit) {
    event.waitUntil(update);
    return hit;
  }
  const res = await update;
  return res || new Response("", { status: 504 });
}

async function trimCache(cache, maxEntries) {
  const keys = await cache.keys();
  const excess = keys.length - maxEntries;
  for (let i = 0; i < excess; i++) {
    await cache.delete(keys[i]); // keys() 依加入順序，先刪最舊
  }
}

self.addEventListener("message", (event) => {
  if (event.data === "GET_VERSION" && event.ports && event.ports[0]) {
    event.ports[0].postMessage(CACHE_VERSION);
  }
});

// ---------- Android Background Sync（App 在背景或關閉時嘗試自動上傳離線佇列） ----------
self.addEventListener("sync", (event) => {
  if (event.tag === "garage-outbox-sync") {
    event.waitUntil(handleBackgroundSync());
  }
});

async function handleBackgroundSync() {
  const winClients = await self.clients.matchAll({ type: "window", includeUncontrolled: false });
  if (winClients.length > 0) {
    // 若 App 視窗開著，交由前景頁面的 syncOutbox 執行（避免雙重執行並即時更新畫面）
    winClients.forEach((c) => c.postMessage({ type: "TRIGGER_OUTBOX_SYNC" }));
    return;
  }

  // App 視窗已關閉：由 Service Worker 直接讀取 IndexedDB 並上傳
  const healthOk = await fetchWithTimeout(new Request("/api/health", { cache: "no-store" }), 2500)
    .then((r) => r.ok)
    .catch(() => false);
  if (!healthOk) {
    throw new Error("車庫主機尚未開機，稍後由瀏覽器重試");
  }

  const db = await new Promise((resolve, reject) => {
    const req = indexedDB.open("garage_offline_db", 1);
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });

  const items = await new Promise((resolve, reject) => {
    if (!db.objectStoreNames.contains("outbox")) {
      resolve([]);
      return;
    }
    const tx = db.transaction("outbox", "readonly");
    const req = tx.objectStore("outbox").getAll();
    req.onsuccess = () => resolve(req.result || []);
    req.onerror = () => reject(req.error);
  });

  items.sort((a, b) => (a.created_at < b.created_at ? -1 : a.created_at > b.created_at ? 1 : 0));

  for (const item of items) {
    if (item.status === "failed") continue;
    const res = await sendOutboxItemFromSw(item);
    if (res.ok) {
      await new Promise((resolve) => {
        const tx = db.transaction("outbox", "readwrite");
        tx.objectStore("outbox").delete(item.client_uuid);
        tx.oncomplete = () => resolve();
        tx.onerror = () => resolve();
      });
    } else if (res.status >= 400 && res.status < 500) {
      let errText = "資料驗證失敗";
      try {
        const d = await res.json();
        if (d && d.error) errText = d.error;
      } catch (_) {}
      await new Promise((resolve) => {
        const tx = db.transaction("outbox", "readwrite");
        const store = tx.objectStore("outbox");
        item.status = "failed";
        item.error = errText;
        store.put(item);
        tx.oncomplete = () => resolve();
        tx.onerror = () => resolve();
      });
    } else {
      db.close();
      throw new Error("上傳暫時失敗，等待下次重試");
    }
  }
  db.close();
}

function sendOutboxItemFromSw(item) {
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
      if (ph && ph.blob) fd.append("photos", ph.blob, ph.name || "photo.jpg");
    }
    return fetch(`/api/vehicles/${vehicle_id}/records`, { method: "POST", body: fd });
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
      if (ph && ph.blob) fd.append("photos", ph.blob, ph.name || "photo.jpg");
    }
    return fetch(`/api/records/${payload.record_id}`, { method: "PUT", body: fd });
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
      if (ph && ph.blob) fd.append("photos", ph.blob, ph.name || "photo.jpg");
    }
    return fetch(`/api/vehicles/${vehicle_id}/parts`, { method: "POST", body: fd });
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
      if (ph && ph.blob) fd.append("photos", ph.blob, ph.name || "photo.jpg");
    }
    return fetch(`/api/parts/${payload.part_id}`, { method: "PUT", body: fd });
  }
  if (type === "adjust_stock") {
    return fetch(`/api/parts/${payload.part_id}/stock`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ delta: payload.delta, client_uuid }),
    });
  }
  if (type === "update_odometer") {
    return fetch(`/api/vehicles/${vehicle_id}/odometer`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ odometer: payload.odometer }),
    });
  }
  return Promise.resolve(new Response("", { status: 400 }));
}
