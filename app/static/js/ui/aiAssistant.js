/**
 * AI 汽機車維修助手 UI 模組 (aiAssistant.js)
 * 串接後端 SDK 模式 (google-antigravity Python SDK + 車庫資料庫工具呼叫 + 多模態圖片/文件辨識 + SQLite 對話紀錄持久化)
 */

import { api } from "../api.js";
import { icon } from "../icons.js";
import { state, getActiveVehicle } from "../state.js";
import { escapeHtml, showToast } from "./toast.js";
import { openLightbox } from "./lightbox.js";
import { registerModal, openModal, closeModal } from "./focusManager.js";

// 依車輛 ID 保存「對話清單 (sessions)」、「當前選中的 sessionId」與「當前顯示的訊息陣列」
const vehicleChatState = new Map();

// 待發送的圖片 / 文件暫存陣列 (File objects)
let stagedFiles = [];

// 本頁建立的 blob object URL（暫存預覽 + 樂觀附件），訊息清空時統一釋放，避免洩漏
const liveBlobUrls = new Set();

function createTrackedBlobUrl(file) {
  const url = URL.createObjectURL(file);
  liveBlobUrls.add(url);
  return url;
}

// 釋放一組訊息中仍被本頁持有的 object URL（只處理本頁建立的 blob:）
function releaseMessageBlobUrls(messages) {
  (messages || []).forEach((m) => {
    (m.attachments || []).forEach((att) => {
      if (att.url && liveBlobUrls.has(att.url)) {
        URL.revokeObjectURL(att.url);
        liveBlobUrls.delete(att.url);
      }
    });
  });
}

// 清空待發送暫存檔並釋放其預覽 URL
function clearStagedFiles() {
  stagedFiles.forEach((f) => {
    if (f._previewUrl) {
      URL.revokeObjectURL(f._previewUrl);
      liveBlobUrls.delete(f._previewUrl);
    }
  });
  stagedFiles = [];
}

let aiConfig = {
  has_api_key: false,
  masked_api_key: "",
  engine_mode: "sdk",
  model: "gemini-3.8-flash",
  sdk_version: "0.1.23",
  cli_available: true,
};
let isSending = false;

const QUICK_PROMPTS = {
  health_check:
    "請根據這台車目前的最新里程數與歷次保養紀錄，幫我做一份完整的「保養健檢報告」：列出機油、齒輪油、空濾、火星塞、傳動/皮帶、煞車等各項目距今已跑幾公里，以及接下來最優先建議施作的保養項目與預估費用。",
  symptom_diag:
    "我想請教這台車的異常症狀排查：請根據這台車的車型、車齡（出廠年月）與歷史保養紀錄，列出這台車目前里程階段最常見的通病、異音、抖動或電系老化的自我檢查重點。",
  parts_lookup:
    "請幫我整理這台車目前已建檔的「常用原廠零件庫」與歷史用油/零件規格，並補充這台車日常保養常見耗材（機油量、齒輪油、空濾、火星塞、皮帶、電瓶等）的建議規格與注意事項。",
  cost_analysis:
    "請幫我分析這台車的歷史保養花費結構：統計總花費、平均每次保養金額、花費最高的項目，以及未來一年的養車預算與省錢 DIY 保養建議。",
};

function getVehicleState(vehicleId) {
  const key = Number(vehicleId || 0);
  if (!vehicleChatState.has(key)) {
    vehicleChatState.set(key, {
      sessions: [],
      activeSessionId: null,
      conversationId: null,
      messages: [],
      loadedOnce: false,
    });
  }
  return vehicleChatState.get(key);
}

function isImageFile(fileOrName) {
  const name = typeof fileOrName === "string" ? fileOrName : fileOrName?.name || "";
  const type = typeof fileOrName === "object" ? fileOrName?.type || "" : "";
  if (type.startsWith("image/")) return true;
  return /\.(jpe?g|png|webp|bmp)$/i.test(name);
}

/**
 * 渲染待發送的圖片 / 文件暫存區
 */
function renderStagedAttachments() {
  const wrap = document.getElementById("ai-staged-attachments");
  if (!wrap) return;

  if (!stagedFiles.length) {
    wrap.innerHTML = "";
    wrap.classList.add("hidden");
    return;
  }

  wrap.classList.remove("hidden");
  wrap.innerHTML = stagedFiles
    .map((file, idx) => {
      const isImg = isImageFile(file);
      if (isImg) {
        // 每個 File 只建一次 blob URL，重繪預覽時重複使用（移除或清空時才釋放）
        if (!file._previewUrl) file._previewUrl = createTrackedBlobUrl(file);
        const blobUrl = file._previewUrl;
        return `
          <div class="ai-staged-item ai-staged-img-item" title="${escapeHtml(file.name)}">
            <img src="${blobUrl}" alt="${escapeHtml(file.name)}" />
            <span class="ai-staged-name">${escapeHtml(file.name)}</span>
            <button type="button" class="ai-staged-remove" data-remove-idx="${idx}" aria-label="移除">✕</button>
          </div>
        `;
      }
      return `
        <div class="ai-staged-item ai-staged-doc-item" title="${escapeHtml(file.name)}">
          <span class="ai-staged-doc-icon">${icon("file", 16)}</span>
          <span class="ai-staged-name">${escapeHtml(file.name)}</span>
          <button type="button" class="ai-staged-remove" data-remove-idx="${idx}" aria-label="移除">✕</button>
        </div>
      `;
    })
    .join("");

  wrap.querySelectorAll("[data-remove-idx]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idx = Number(btn.getAttribute("data-remove-idx"));
      const removed = stagedFiles.splice(idx, 1)[0];
      if (removed && removed._previewUrl) {
        URL.revokeObjectURL(removed._previewUrl);
        liveBlobUrls.delete(removed._previewUrl);
      }
      renderStagedAttachments();
    });
  });
}

function addFilesToStaging(fileList) {
  const incoming = Array.from(fileList || []);
  if (!incoming.length) return;

  for (const f of incoming) {
    stagedFiles.push(f);
  }
  renderStagedAttachments();

  const inputEl = document.getElementById("ai-chat-input");
  if (inputEl && !inputEl.value.trim()) {
    inputEl.placeholder = "已附加檔案，可直接按「發送」由 AI 自動辨識，或補充想詢問的重點...";
  }
  inputEl?.focus();
}

/**
 * 輕量安全 Markdown 轉 HTML 渲染器（支援表格、標題、清單、粗體、程式碼區塊）
 */
function renderMarkdown(rawText) {
  if (!rawText) return "";
  let html = escapeHtml(String(rawText));

  // 程式碼區塊 ```...```：先以唯一佔位元取代，避免多行程式碼被下方逐行 <p> 包裝拆散
  const codeBlocks = [];
  html = html.replace(/```[a-zA-Z0-9_-]*\n?([\s\S]*?)```/g, (_m, code) => {
    codeBlocks.push(`<pre class="ai-code-block"><code>${code.replace(/\s+$/, "")}</code></pre>`);
    return `\n%%AICODE${codeBlocks.length - 1}%%\n`;
  });

  // Markdown 表格轉換
  const lines = html.split("\n");
  const out = [];
  let inTable = false;
  let tableRows = [];

  const flushTable = () => {
    if (!tableRows.length) return;
    let tHtml = `<div class="ai-table-wrap"><table class="ai-md-table">`;
    tableRows.forEach((r, idx) => {
      const cells = r
        .replace(/^\||\|$/g, "")
        .split("|")
        .map((c) => c.trim());
      if (idx === 0) {
        tHtml += `<thead><tr>${cells.map((c) => `<th>${formatInline(c)}</th>`).join("")}</tr></thead><tbody>`;
      } else {
        tHtml += `<tr>${cells.map((c) => `<td>${formatInline(c)}</td>`).join("")}</tr>`;
      }
    });
    tHtml += `</tbody></table></div>`;
    out.push(tHtml);
    tableRows = [];
    inTable = false;
  };

  for (let i = 0; i < lines.length; i++) {
    const trimmed = lines[i].trim();
    const codeRef = trimmed.match(/^%%AICODE(\d+)%%$/);
    if (codeRef) {
      out.push(codeBlocks[Number(codeRef[1])]);
      continue;
    }
    if (trimmed.startsWith("|") && trimmed.endsWith("|")) {
      if (/^\|[\s\-:|]+\|$/.test(trimmed)) {
        inTable = true;
        continue;
      }
      inTable = true;
      tableRows.push(trimmed);
      continue;
    } else if (inTable) {
      flushTable();
    }

    if (/^###\s+(.+)/.test(trimmed)) {
      out.push(`<h4 class="ai-md-h4">${formatInline(trimmed.replace(/^###\s+/, ""))}</h4>`);
    } else if (/^##\s+(.+)/.test(trimmed)) {
      out.push(`<h3 class="ai-md-h3">${formatInline(trimmed.replace(/^##\s+/, ""))}</h3>`);
    } else if (/^#\s+(.+)/.test(trimmed)) {
      out.push(`<h3 class="ai-md-h3">${formatInline(trimmed.replace(/^#\s+/, ""))}</h3>`);
    } else if (/^[-*]\s+(.+)/.test(trimmed)) {
      out.push(`<div class="ai-md-li">• ${formatInline(trimmed.replace(/^[-*]\s+/, ""))}</div>`);
    } else if (/^\d+\.\s+(.+)/.test(trimmed)) {
      const m = trimmed.match(/^(\d+\.)\s+(.+)/);
      out.push(`<div class="ai-md-li"><strong>${m[1]}</strong> ${formatInline(m[2])}</div>`);
    } else if (trimmed === "---" || trimmed === "***") {
      out.push(`<hr class="ai-md-hr" />`);
    } else if (trimmed === "") {
      out.push(`<div class="ai-md-spacer"></div>`);
    } else {
      out.push(`<p class="ai-md-p">${formatInline(lines[i])}</p>`);
    }
  }
  if (inTable) flushTable();

  return out.join("");
}

function formatInline(str) {
  const links = [];
  let text = str.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/gi, (_match, label, url) => {
    const token = `%%AILINK${links.length}%%`;
    links.push(`<a href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`);
    return token;
  });

  text = text.replace(/\bhttps?:\/\/[^\s<]+/gi, (candidate) => {
    const trailing = candidate.match(/(?:[.,!?;:，。！？；：)\]]|&gt;)+$/iu)?.[0] || "";
    const url = trailing ? candidate.slice(0, -trailing.length) : candidate;
    if (!url) return candidate;
    const token = `%%AILINK${links.length}%%`;
    links.push(`<a href="${url}" target="_blank" rel="noopener noreferrer">${url}</a>`);
    return token + trailing;
  });

  text = text
    .replace(/&lt;br\s*\/?&gt;/gi, "<br />")
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, "$1<em>$2</em>")
    .replace(/`([^`]+)`/g, `<code class="ai-inline-code">$1</code>`);

  return text.replace(/%%AILINK(\d+)%%/g, (_match, index) => links[Number(index)] || "");
}

function formatShortTime(tsStr) {
  if (!tsStr) return "";
  const m = String(tsStr).match(/^\d{4}-(\d{2})-(\d{2})\s+(\d{2}:\d{2})/);
  if (m) return `${m[1]}/${m[2]} ${m[3]}`;
  return tsStr;
}

function renderEngineStatusBadge() {
  const badgeEl = document.getElementById("ai-engine-badge");
  const hintEl = document.getElementById("ai-key-status-hint");
  if (!badgeEl) return;

  if (aiConfig.engine_mode === "sdk" && aiConfig.has_api_key) {
    badgeEl.innerHTML = `${icon("bot", 13)} Antigravity SDK v${escapeHtml(aiConfig.sdk_version || "")}`;
    badgeEl.className = "ai-engine-badge sdk-ready";
  } else if (aiConfig.engine_mode === "sdk" && !aiConfig.has_api_key && aiConfig.cli_available) {
    badgeEl.innerHTML = `${icon("bot", 13)} SDK (CLI OAuth 免金鑰備援)`;
    badgeEl.className = "ai-engine-badge cli-fallback";
  } else if (aiConfig.engine_mode === "cli") {
    badgeEl.innerHTML = `${icon("bot", 13)} AGY CLI (OAuth 模式)`;
    badgeEl.className = "ai-engine-badge cli-fallback";
  } else {
    badgeEl.innerHTML = `${icon("alert", 13)} 待設定 API Key`;
    badgeEl.className = "ai-engine-badge need-key";
  }

  if (hintEl) {
    if (aiConfig.has_api_key) {
      hintEl.innerHTML = `${icon("check", 14)} 已綁定金鑰：<code>${escapeHtml(aiConfig.masked_api_key)}</code>（SDK 模式：Python 原生工具呼叫已啟用）`;
    } else {
      hintEl.innerHTML = `${icon("bulb", 14)} 尚未儲存 Gemini API Key。輸入金鑰後即可啟用 <strong>google-antigravity SDK 原生工具呼叫</strong>（未填時將自動使用本機已登入之 <code>agy.exe</code> OAuth 備援）。`;
    }
  }
}

function renderSessionSelector() {
  const selectEl = document.getElementById("ai-session-select");
  const delBtn = document.getElementById("btn-delete-ai-session");
  if (!selectEl) return;

  const vehicle = getActiveVehicle();
  const vState = getVehicleState(vehicle?.id);
  const sessions = vState.sessions || [];

  const optionsHtml = [
    `<option value="" ${!vState.activeSessionId ? "selected" : ""}>新對話（點擊下方問題或上傳圖片開始）</option>`,
    ...sessions.map((s) => {
      const selected = Number(s.id) === Number(vState.activeSessionId) ? "selected" : "";
      const timeTag = formatShortTime(s.updated_at);
      const countTag = s.message_count ? ` (${s.message_count} 則)` : "";
      return `<option value="${s.id}" ${selected}>[${escapeHtml(timeTag)}] ${escapeHtml(s.title)}${countTag}</option>`;
    }),
  ];

  selectEl.innerHTML = optionsHtml.join("");

  if (delBtn) {
    delBtn.classList.toggle("hidden", !vState.activeSessionId);
  }
}

async function loadSessionsForActiveVehicle(forceSelectSessionId = undefined) {
  const vehicle = getActiveVehicle();
  if (!vehicle) {
    renderSessionSelector();
    renderMessages();
    return;
  }
  await loadSessionsForVehicle(vehicle.id, forceSelectSessionId);
}

async function loadSessionsForVehicle(vehicleId, forceSelectSessionId = undefined) {
  const vState = getVehicleState(vehicleId);
  try {
    const res = await api.listAiSessions(vehicleId);
    vState.sessions = res.sessions || [];

    if (forceSelectSessionId !== undefined) {
      vState.activeSessionId = forceSelectSessionId;
    } else if (!vState.loadedOnce) {
      vState.activeSessionId = vState.sessions.length ? vState.sessions[0].id : null;
      vState.loadedOnce = true;
    } else if (
      vState.activeSessionId &&
      !vState.sessions.some((s) => Number(s.id) === Number(vState.activeSessionId))
    ) {
      vState.activeSessionId = vState.sessions.length ? vState.sessions[0].id : null;
    }

    if (vState.activeSessionId) {
      await loadSessionMessages(vehicleId, vState.activeSessionId);
    } else {
      vState.conversationId = null;
      releaseMessageBlobUrls(vState.messages);
      vState.messages = [];
    }
  } catch (_) {
    // ignore transient error
  }

  renderSessionSelector();
  renderMessages();
}

async function loadSessionMessages(vehicleId, sessionId) {
  const vState = getVehicleState(vehicleId);
  // 快速切換對話時，捨棄較早發出但較晚回傳的過期回應，避免內容錯位
  const seq = (vState.loadSeq = (vState.loadSeq || 0) + 1);
  try {
    const res = await api.getAiSessionDetail(sessionId);
    if (seq !== vState.loadSeq) return;
    if (res.session) {
      vState.activeSessionId = res.session.id;
      vState.conversationId = res.session.sdk_conversation_id || null;
      releaseMessageBlobUrls(vState.messages);
      vState.messages = res.session.messages || [];
    }
  } catch (err) {
    if (seq !== vState.loadSeq) return;
    showToast(err.message || "載入對話紀錄失敗", "error");
  }
}

export async function syncAiAssistantVehicleHeader() {
  const vehicle = getActiveVehicle();
  const badge = document.getElementById("ai-vehicle-context-badge");
  if (!badge) return;

  if (!vehicle) {
    badge.textContent = "尚未選擇車輛";
    renderSessionSelector();
    renderMessages();
    return;
  }
  const typeIcon = icon(vehicle.type === "汽車" ? "car" : "bike", 15);
  const plate = vehicle.license_plate ? ` · ${escapeHtml(vehicle.license_plate)}` : "";
  const odo = Number(state.stats?.latest_odometer || 0).toLocaleString();
  badge.innerHTML = `${typeIcon} ${escapeHtml(vehicle.name)}${plate} · ${odo} km`;

  await loadSessionsForActiveVehicle();
}

function renderMessageAttachmentsHtml(attachments) {
  if (!attachments || !attachments.length) return "";
  const itemsHtml = attachments
    .map((att) => {
      const url = att.url || "";
      const name = att.original_name || att.filename || "檔案";
      if (att.is_image && url) {
        return `
          <div class="ai-msg-att-img-wrap" data-lightbox-url="${escapeHtml(url)}" data-lightbox-caption="${escapeHtml(name)}">
            <img src="${escapeHtml(url)}" alt="${escapeHtml(name)}" class="ai-msg-att-img" />
            <span class="ai-msg-att-img-label">${icon("search", 13)} ${escapeHtml(name)}</span>
          </div>
        `;
      }
      const hrefAttr = url ? `href="${escapeHtml(url)}" target="_blank" rel="noopener"` : "";
      return `
        <a ${hrefAttr} class="ai-msg-att-doc">
          <span>${icon("file", 16)}</span>
          <span>${escapeHtml(name)}</span>
        </a>
      `;
    })
    .join("");

  return `<div class="ai-msg-attachments">${itemsHtml}</div>`;
}

function renderMessages() {
  const container = document.getElementById("ai-chat-messages");
  if (!container) return;

  const vehicle = getActiveVehicle();
  const vState = getVehicleState(vehicle?.id);

  if (!vState.messages.length && !isSending) {
    const vName = vehicle ? escapeHtml(vehicle.name) : "您的愛車";
    const odo = Number(state.stats?.latest_odometer || 0).toLocaleString();
    const recCount = Number(state.stats?.total_records || 0);
    const partCount = Number(state.stats?.total_parts || 0);
    const savedCount = (vState.sessions || []).length;
    const savedHint =
      savedCount > 0
        ? `<div class="ai-saved-sessions-hint">${icon("folder", 14)} 本車已有 <strong>${savedCount} 筆</strong>歷史對話紀錄，可隨時由上方「${icon("message", 13)} 對話紀錄」下拉選單切換調閱</div>`
        : "";

    container.innerHTML = `
      <div class="ai-welcome-card">
        <div class="ai-welcome-icon">${icon("wrench", 40)}</div>
        <h4>嗨！我是您的 AI 首席黑手維修技師</h4>
        <p>
          我已透過 <strong>google-antigravity SDK（SDK 模式）</strong> 連線至車庫資料庫，並載入
          <strong>【${vName}】</strong> 的完整履歷：
        </p>
        <div class="ai-context-pills">
          <span class="ai-ctx-pill">${icon("mapPin", 13)} 最新里程：${odo} km</span>
          <span class="ai-ctx-pill">${icon("clipboard", 13)} 歷史保養：${recCount} 筆</span>
          <span class="ai-ctx-pill">${icon("wrench", 13)} 原廠零件庫：${partCount} 項</span>
        </div>
        ${savedHint}
        <p class="ai-welcome-sub">
          您可以點選<strong>「一鍵快捷診斷」</strong>、點擊左下角 <strong>${icon("paperclip", 14)} 上傳維修工單 / 零件料號照片 / 車況相片 / PDF 手冊</strong>（或直接 <code>Ctrl+V</code> 貼上截圖）讓我幫您辨識分析
        </p>
      </div>
    `;
    return;
  }

  container.innerHTML = vState.messages
    .map((m) => {
      if (m.role === "user") {
        const attsHtml = renderMessageAttachmentsHtml(m.attachments);
        return `
          <div class="ai-msg ai-msg-user">
            <div class="ai-msg-bubble">
              ${attsHtml}
              <div>${escapeHtml(m.content)}</div>
            </div>
          </div>
        `;
      }

      const toolsHtml =
        m.tool_calls && m.tool_calls.length
          ? `<div class="ai-tool-calls-bar">
              ${m.tool_calls.map((t) => `<span class="ai-tool-chip">${icon("wrench", 13)} ${escapeHtml(t)}</span>`).join("")}
            </div>`
          : "";

      const timeStr = m.created_at ? `${formatShortTime(m.created_at)} · ` : "";
      const engineTag = m.engine_label
        ? `<span class="ai-msg-meta">${escapeHtml(timeStr + m.engine_label)}</span>`
        : "";

      return `
        <div class="ai-msg ai-msg-assistant">
          <div class="ai-msg-avatar">${icon("wrench", 18)}</div>
          <div class="ai-msg-content-wrap">
            ${toolsHtml}
            <div class="ai-msg-bubble ai-markdown-body">${renderMarkdown(m.content)}</div>
            <div class="ai-msg-footer">${engineTag}</div>
          </div>
        </div>
      `;
    })
    .join("");

  if (isSending) {
    container.innerHTML += `
      <div class="ai-msg ai-msg-assistant" id="ai-thinking-row">
        <div class="ai-msg-avatar">${icon("wrench", 18)}</div>
        <div class="ai-msg-content-wrap">
          <div class="ai-msg-bubble ai-thinking-bubble">
            <span class="ai-dot"></span><span class="ai-dot"></span><span class="ai-dot"></span>
            <span>AI 黑手技師正在辨識檔案與調閱車庫履歷診斷中...</span>
          </div>
        </div>
      </div>
    `;
  }

  // 綁定點擊訊息中的圖片開啟全螢幕燈箱
  container.querySelectorAll("[data-lightbox-url]").forEach((el) => {
    el.addEventListener("click", () => {
      const url = el.getAttribute("data-lightbox-url");
      const cap = el.getAttribute("data-lightbox-caption") || "AI 對話附加圖片";
      if (url) openLightbox([url], 0, cap);
    });
  });

  container.scrollTop = container.scrollHeight;
}

async function waitForJobResult(jobId) {
  const maxWaitMs = 150 * 1000;
  const startMs = Date.now();
  let transientErrors = 0;

  while (Date.now() - startMs < maxWaitMs) {
    await new Promise((resolve) => setTimeout(resolve, 1200));
    try {
      const job = await api.getAiChatJobStatus(jobId);
      transientErrors = 0;
      if (job.status === "done" && job.result) {
        return job.result;
      }
      if (job.status === "error") {
        throw new Error(job.error || "AI 引擎執行失敗");
      }
      // 服務重啟後殘留的 pending job（後端已標記為 lost）
      if (job.status === "lost") {
        throw new Error(job.error || "AI 回覆遺失（服務重啟中斷），請重新提問。");
      }
    } catch (err) {
      if (jobIsFatalError(err)) {
        throw err;
      }
      transientErrors += 1;
      if (transientErrors > 5) {
        throw err;
      }
    }
  }
  throw new Error("AI 技師回應逾時，請稍後再試。");
}

function jobIsFatalError(err) {
  const msg = String(err?.message || "");
  // 網路層暫斷（含 api.js 轉譯後的中文訊息）視為可重試，不立即終止輪詢
  return (
    !msg.includes("Failed to fetch") &&
    !msg.includes("Load failed") &&
    !msg.includes("NetworkError") &&
    !msg.includes("網路連線中斷") &&
    !msg.includes("請求逾時")
  );
}

async function sendPrompt(promptText) {
  const rawText = (promptText || "").trim();
  const filesToSend = [...stagedFiles];

  if ((!rawText && !filesToSend.length) || isSending) return;

  const displayText =
    rawText ||
    "請幫我仔細辨識並分析上傳的圖片／文件內容（擷取關鍵資訊、規格料號或車況診斷建議）。";

  const vehicle = getActiveVehicle();
  // 送出時鎖定車輛 ID：輪詢期間（最長 150s）使用者可能切換車輛，
  // 若回傳後再讀 getActiveVehicle() 會把回應寫入錯誤車輛的對話狀態
  const targetVehicleId = vehicle ? vehicle.id : null;
  const vState = getVehicleState(vehicle?.id);
  const inputEl = document.getElementById("ai-chat-input");
  const sendBtn = document.getElementById("btn-ai-send");
  const fileInputEl = document.getElementById("ai-file-input");

  // 建立樂觀預覽附件（blob URL 納入追蹤，隨訊息清空統一釋放）
  const optimisticAttachments = filesToSend.map((f) => ({
    original_name: f.name,
    is_image: isImageFile(f),
    url: isImageFile(f) ? createTrackedBlobUrl(f) : "",
  }));

  vState.messages.push({
    role: "user",
    content: displayText,
    attachments: optimisticAttachments,
  });

  if (inputEl) {
    inputEl.value = "";
    inputEl.placeholder =
      "詢問 AI 技師，或點左側上傳工單收據/零件照片/PDF手冊（亦可直接 Ctrl+V 貼上截圖）...";
  }
  clearStagedFiles();
  if (fileInputEl) fileInputEl.value = "";
  renderStagedAttachments();

  isSending = true;
  if (sendBtn) sendBtn.disabled = true;
  renderMessages();

  try {
    let requestBody;
    if (filesToSend.length > 0) {
      const fd = new FormData();
      fd.append("message", rawText);
      if (vehicle?.id != null) fd.append("vehicle_id", String(vehicle.id));
      if (vState.activeSessionId != null) fd.append("session_id", String(vState.activeSessionId));
      if (vState.conversationId) fd.append("conversation_id", vState.conversationId);
      filesToSend.forEach((f) => fd.append("attachments", f));
      requestBody = fd;
    } else {
      requestBody = {
        vehicle_id: vehicle ? vehicle.id : null,
        session_id: vState.activeSessionId,
        message: rawText,
        conversation_id: vState.conversationId,
      };
    }

    const startRes = await api.startAiChatAsync(requestBody);

    if (startRes.session_id) {
      vState.activeSessionId = startRes.session_id;
    }

    const res = await waitForJobResult(startRes.job_id);

    if (res.session_id) {
      vState.activeSessionId = res.session_id;
    }
    if (res.conversation_id) {
      vState.conversationId = res.conversation_id;
    }

    await loadSessionsForVehicle(targetVehicleId, vState.activeSessionId);
  } catch (err) {
    vState.messages.push({
      role: "assistant",
      content: `**執行發生錯誤**：${err.message || "無法連線至 AI 引擎"}`,
      tool_calls: [],
      engine_label: "系統提示",
    });
    if (String(err.message || "").includes("API Key") || String(err.message || "").includes("GEMINI_API_KEY")) {
      document.getElementById("ai-settings-panel")?.classList.remove("hidden");
    }
    await loadSessionsForVehicle(targetVehicleId, vState.activeSessionId);
  } finally {
    isSending = false;
    if (sendBtn) sendBtn.disabled = false;
    renderMessages();
    inputEl?.focus();
  }
}

export async function openAiDrawer() {
  const backdrop = document.getElementById("ai-drawer-backdrop");
  if (!backdrop) return;
  openModal(backdrop, () => document.getElementById("ai-chat-input"));
  await syncAiAssistantVehicleHeader();

  try {
    aiConfig = await api.getAiConfig();
    renderEngineStatusBadge();
    syncSettingsForm();
  } catch (_) {
    // ignore
  }

  document.getElementById("ai-chat-input")?.focus();
}

export function closeAiDrawer() {
  closeModal(document.getElementById("ai-drawer-backdrop"));
}

function syncSettingsForm() {
  const modeSelect = document.getElementById("ai-cfg-mode");
  const modelSelect = document.getElementById("ai-cfg-model");
  const keyInput = document.getElementById("ai-cfg-apikey");

  if (modeSelect) modeSelect.value = aiConfig.engine_mode || "sdk";
  if (modelSelect) modelSelect.value = aiConfig.model || "gemini-3.8-flash";
  if (keyInput) {
    keyInput.placeholder = aiConfig.has_api_key
      ? `已儲存 (${aiConfig.masked_api_key})，留空代表保持不變`
      : "貼上您的 Google AI Studio GEMINI_API_KEY...";
    keyInput.value = "";
  }
}

export function initAiAssistant() {
  // 開啟 / 關閉按鈕
  document.getElementById("btn-topbar-ai")?.addEventListener("click", openAiDrawer);
  document.getElementById("btn-hero-ai")?.addEventListener("click", openAiDrawer);
  document.getElementById("btn-fab-ai")?.addEventListener("click", openAiDrawer);
  document.getElementById("btn-close-ai-drawer")?.addEventListener("click", closeAiDrawer);

  const backdrop = document.getElementById("ai-drawer-backdrop");
  backdrop?.addEventListener("click", (e) => {
    if (e.target === backdrop) closeAiDrawer();
  });

  // 登記焦點管理：開啟移焦點、Esc 關閉、關閉還原焦點
  registerModal(backdrop, closeAiDrawer);

  // 切換設定面板
  document.getElementById("btn-toggle-ai-settings")?.addEventListener("click", () => {
    document.getElementById("ai-settings-panel")?.classList.toggle("hidden");
  });

  // 開啟新對話（舊對話完整保留於選單中）
  document.getElementById("btn-clear-ai-chat")?.addEventListener("click", () => {
    const vehicle = getActiveVehicle();
    const vState = getVehicleState(vehicle?.id);
    vState.activeSessionId = null;
    vState.conversationId = null;
    releaseMessageBlobUrls(vState.messages);
    vState.messages = [];
    clearStagedFiles();
    renderStagedAttachments();
    renderSessionSelector();
    renderMessages();
    showToast("已切換至新對話（歷史對話仍保留於下拉選單中）", "success");
  });

  // 下拉選單切換歷史對話紀錄
  document.getElementById("ai-session-select")?.addEventListener("change", async (e) => {
    const vehicle = getActiveVehicle();
    if (!vehicle) return;
    const vState = getVehicleState(vehicle.id);
    const val = e.target.value;

    if (!val) {
      vState.activeSessionId = null;
      vState.conversationId = null;
      releaseMessageBlobUrls(vState.messages);
      vState.messages = [];
      renderSessionSelector();
      renderMessages();
      return;
    }

    const sid = Number(val);
    await loadSessionMessages(vehicle.id, sid);
    renderSessionSelector();
    renderMessages();
  });

  // 刪除當前選中的歷史對話紀錄
  document.getElementById("btn-delete-ai-session")?.addEventListener("click", async () => {
    const vehicle = getActiveVehicle();
    if (!vehicle) return;
    const vState = getVehicleState(vehicle.id);
    if (!vState.activeSessionId) return;

    if (!window.confirm("確定要永久刪除這筆 AI 對話紀錄嗎？")) {
      return;
    }

    try {
      const res = await api.deleteAiSession(vState.activeSessionId);
      vState.activeSessionId = null;
      vState.conversationId = null;
      releaseMessageBlobUrls(vState.messages);
      vState.messages = [];
      await loadSessionsForActiveVehicle();
      showToast(res.message || "已刪除該筆對話紀錄", "success");
    } catch (err) {
      showToast(err.message || "刪除對話紀錄失敗", "error");
    }
  });

  // 儲存引擎與 API Key 設定
  document.getElementById("ai-settings-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const mode = document.getElementById("ai-cfg-mode")?.value || "sdk";
    const model = document.getElementById("ai-cfg-model")?.value || "gemini-3.8-flash";
    const rawKey = document.getElementById("ai-cfg-apikey")?.value.trim();

    const payload = {
      engine_mode: mode,
      model,
    };
    if (rawKey) {
      payload.api_key = rawKey;
    }

    try {
      const res = await api.updateAiConfig(payload);
      aiConfig = res.config;
      renderEngineStatusBadge();
      syncSettingsForm();
      document.getElementById("ai-settings-panel")?.classList.add("hidden");
      showToast(res.message || "已更新 AI 引擎設定", "success");
    } catch (err) {
      showToast(err.message || "儲存設定失敗", "error");
    }
  });

  // 4 個一鍵快捷診斷按鈕
  document.querySelectorAll("[data-ai-quick]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.getAttribute("data-ai-quick");
      const prompt = QUICK_PROMPTS[key];
      if (prompt) sendPrompt(prompt);
    });
  });

  // 點擊「拍工單/零件/文件 AI 辨識」快捷鈕直接觸發檔案選取器
  const fileInputEl = document.getElementById("ai-file-input");
  document.getElementById("btn-ai-quick-upload")?.addEventListener("click", () => {
    fileInputEl?.click();
  });

  fileInputEl?.addEventListener("change", (e) => {
    if (e.target.files?.length) {
      addFilesToStaging(e.target.files);
      e.target.value = "";
    }
  });

  // 支援在輸入框直接 Ctrl+V 貼上剪貼簿圖片/截圖
  document.getElementById("ai-chat-input")?.addEventListener("paste", (e) => {
    const files = e.clipboardData?.files;
    if (files && files.length > 0) {
      addFilesToStaging(files);
    }
  });

  // 表單送出與 Enter 快捷送出
  document.getElementById("ai-chat-form")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const inputEl = document.getElementById("ai-chat-input");
    sendPrompt(inputEl ? inputEl.value : "");
  });

  document.getElementById("ai-chat-input")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      const inputEl = document.getElementById("ai-chat-input");
      sendPrompt(inputEl ? inputEl.value : "");
    }
  });
}
