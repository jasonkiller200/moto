/**
 * AI 汽機車維修助手 UI 模組 (aiAssistant.js)
 * 串接後端方案 B (google-antigravity Python SDK + 車庫資料庫工具呼叫)
 */

import { api } from "../api.js";
import { state, getActiveVehicle } from "../state.js";
import { escapeHtml, showToast } from "./toast.js";

// 依車輛 ID 保存對話紀錄與 SDK conversation_id，切換車輛時自動切換對應對話串
const chatThreadsByVehicle = new Map();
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

function getThread(vehicleId) {
  const key = Number(vehicleId || 0);
  if (!chatThreadsByVehicle.has(key)) {
    chatThreadsByVehicle.set(key, {
      conversationId: null,
      messages: [],
    });
  }
  return chatThreadsByVehicle.get(key);
}

/**
 * 輕量安全 Markdown 轉 HTML 渲染器（支援表格、標題、清單、粗體、程式碼區塊）
 */
function renderMarkdown(rawText) {
  if (!rawText) return "";
  let html = escapeHtml(String(rawText));

  // 程式碼區塊 ```...```
  html = html.replace(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g, (_, _lang, code) => {
    return `<pre class="ai-code-block"><code>${code.trim()}</code></pre>`;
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
    if (trimmed.startsWith("|") && trimmed.endsWith("|")) {
      // 略過 |---|---| 分隔列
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
  return str
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`]+)`/g, `<code class="ai-inline-code">$1</code>`);
}

function renderEngineStatusBadge() {
  const badgeEl = document.getElementById("ai-engine-badge");
  const hintEl = document.getElementById("ai-key-status-hint");
  if (!badgeEl) return;

  if (aiConfig.engine_mode === "sdk" && aiConfig.has_api_key) {
    badgeEl.textContent = `⚡ Antigravity SDK v${aiConfig.sdk_version}`;
    badgeEl.className = "ai-engine-badge sdk-ready";
  } else if (aiConfig.engine_mode === "sdk" && !aiConfig.has_api_key && aiConfig.cli_available) {
    badgeEl.textContent = `🔗 SDK (CLI OAuth 免金鑰備援)`;
    badgeEl.className = "ai-engine-badge cli-fallback";
  } else if (aiConfig.engine_mode === "cli") {
    badgeEl.textContent = `🔗 AGY CLI (OAuth 模式)`;
    badgeEl.className = "ai-engine-badge cli-fallback";
  } else {
    badgeEl.textContent = `⚠️ 待設定 API Key`;
    badgeEl.className = "ai-engine-badge need-key";
  }

  if (hintEl) {
    if (aiConfig.has_api_key) {
      hintEl.innerHTML = `✅ 已綁定金鑰：<code>${escapeHtml(aiConfig.masked_api_key)}</code>（方案 B 原生 SDK + Python 工具呼叫已啟用）`;
    } else {
      hintEl.innerHTML = `💡 尚未儲存 Gemini API Key。輸入金鑰後即可啟用 <strong>google-antigravity SDK 原生工具呼叫</strong>（未填時將自動使用本機已登入之 <code>agy.exe</code> OAuth 備援）。`;
    }
  }
}

export function syncAiAssistantVehicleHeader() {
  const vehicle = getActiveVehicle();
  const badge = document.getElementById("ai-vehicle-context-badge");
  if (!badge) return;

  if (!vehicle) {
    badge.textContent = "尚未選擇車輛";
    return;
  }
  const icon = vehicle.type === "汽車" ? "🚗" : "🏍️";
  const plate = vehicle.license_plate ? ` · ${vehicle.license_plate}` : "";
  const odo = Number(state.stats?.latest_odometer || 0).toLocaleString();
  badge.textContent = `${icon} ${vehicle.name}${plate} · ${odo} km`;

  renderMessages();
}

function renderMessages() {
  const container = document.getElementById("ai-chat-messages");
  if (!container) return;

  const vehicle = getActiveVehicle();
  const thread = getThread(vehicle?.id);

  if (!thread.messages.length) {
    const vName = vehicle ? escapeHtml(vehicle.name) : "您的愛車";
    const odo = Number(state.stats?.latest_odometer || 0).toLocaleString();
    const recCount = Number(state.stats?.total_records || 0);
    const partCount = Number(state.stats?.total_parts || 0);

    container.innerHTML = `
      <div class="ai-welcome-card">
        <div class="ai-welcome-icon">🧑‍🔧</div>
        <h4>嗨！我是您的 AI 首席黑手維修技師</h4>
        <p>
          我已透過 <strong>google-antigravity SDK (方案 B)</strong> 連線至車庫資料庫，並載入
          <strong>【${vName}】</strong> 的完整履歷：
        </p>
        <div class="ai-context-pills">
          <span class="ai-ctx-pill">📍 最新里程：${odo} km</span>
          <span class="ai-ctx-pill">📋 歷史保養：${recCount} 筆</span>
          <span class="ai-ctx-pill">🔩 原廠零件庫：${partCount} 項</span>
        </div>
        <p class="ai-welcome-sub">
          您可以直接點選下方<strong>「一鍵快捷診斷」</strong>，或輸入任何問題（例如：<em>「上次換齒輪油跟火星塞是什麼時候？」、「起步抖動可能是什麼原因？」、「幫我查全車隊誰最久沒換機油」</em>）！
        </p>
      </div>
    `;
    return;
  }

  container.innerHTML = thread.messages
    .map((m) => {
      if (m.role === "user") {
        return `
          <div class="ai-msg ai-msg-user">
            <div class="ai-msg-bubble">${escapeHtml(m.content)}</div>
          </div>
        `;
      }

      const toolsHtml =
        m.tool_calls && m.tool_calls.length
          ? `<div class="ai-tool-calls-bar">
              ${m.tool_calls.map((t) => `<span class="ai-tool-chip">🔧 ${escapeHtml(t)}</span>`).join("")}
            </div>`
          : "";

      const engineTag = m.engine_label
        ? `<span class="ai-msg-meta">${escapeHtml(m.engine_label)}</span>`
        : "";

      return `
        <div class="ai-msg ai-msg-assistant">
          <div class="ai-msg-avatar">🧑‍🔧</div>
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
        <div class="ai-msg-avatar">🧑‍🔧</div>
        <div class="ai-msg-content-wrap">
          <div class="ai-msg-bubble ai-thinking-bubble">
            <span class="ai-dot"></span><span class="ai-dot"></span><span class="ai-dot"></span>
            <span>AI 黑手技師正在調閱車庫保養履歷與診斷中...</span>
          </div>
        </div>
      </div>
    `;
  }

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
    } catch (err) {
      // 若為確定性的後端任務錯誤，直接拋出
      if (jobIsFatalError(err)) {
        throw err;
      }
      // 手機螢幕短暫休眠或 Wi-Fi 瞬斷時允許自動重試最多 5 次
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
  return (
    !msg.includes("Failed to fetch") &&
    !msg.includes("Load failed") &&
    !msg.includes("NetworkError")
  );
}

async function sendPrompt(promptText) {
  const text = (promptText || "").trim();
  if (!text || isSending) return;

  const vehicle = getActiveVehicle();
  const thread = getThread(vehicle?.id);
  const inputEl = document.getElementById("ai-chat-input");
  const sendBtn = document.getElementById("btn-ai-send");

  thread.messages.push({
    role: "user",
    content: text,
  });

  if (inputEl) inputEl.value = "";
  isSending = true;
  if (sendBtn) sendBtn.disabled = true;
  renderMessages();

  try {
    const startRes = await api.startAiChatAsync({
      vehicle_id: vehicle ? vehicle.id : null,
      message: text,
      conversation_id: thread.conversationId,
    });

    const res = await waitForJobResult(startRes.job_id);

    if (res.conversation_id) {
      thread.conversationId = res.conversation_id;
    }

    thread.messages.push({
      role: "assistant",
      content: res.reply || "(AI 未回傳文字內容)",
      tool_calls: res.tool_calls || [],
      engine_label: res.engine_label || "",
    });
  } catch (err) {
    thread.messages.push({
      role: "assistant",
      content: `⚠️ **執行發生錯誤**：${err.message || "無法連線至 AI 引擎"}`,
      tool_calls: [],
      engine_label: "系統提示",
    });
    // 若是因為尚未設定 API Key，自動展開設定面板方便使用者填寫
    if (String(err.message || "").includes("API Key") || String(err.message || "").includes("GEMINI_API_KEY")) {
      document.getElementById("ai-settings-panel")?.classList.remove("hidden");
    }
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
  backdrop.classList.remove("hidden");
  syncAiAssistantVehicleHeader();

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
  document.getElementById("ai-drawer-backdrop")?.classList.add("hidden");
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

  // 切換設定面板
  document.getElementById("btn-toggle-ai-settings")?.addEventListener("click", () => {
    document.getElementById("ai-settings-panel")?.classList.toggle("hidden");
  });

  // 清除當前車輛對話
  document.getElementById("btn-clear-ai-chat")?.addEventListener("click", () => {
    const vehicle = getActiveVehicle();
    chatThreadsByVehicle.set(Number(vehicle?.id || 0), {
      conversationId: null,
      messages: [],
    });
    renderMessages();
    showToast("🧹 已開啟全新 AI 維修諮詢對話", "success");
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
      showToast(res.message || "✅ 已更新 AI 引擎設定", "success");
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

  // 表單送出與 Enter 快捷送出
  document.getElementById("ai-chat-form")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const inputEl = document.getElementById("ai-chat-input");
    if (inputEl) sendPrompt(inputEl.value);
  });

  document.getElementById("ai-chat-input")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      const inputEl = document.getElementById("ai-chat-input");
      if (inputEl) sendPrompt(inputEl.value);
    }
  });
}

