/**
 * 共享 Modal / 抽屜焦點管理（無障礙 a11y）
 *
 * 提供三件事：
 *  1. 開啟時把焦點移進對話框（預設移到第一個可聚焦元素，或指定元素）
 *  2. 按下 Esc 關閉「最上層」開啟中的對話框（堆疊式，支援燈箱疊在 Modal 上）
 *  3. 關閉時把焦點還原回開啟前聚焦的元素（例如觸發按鈕）
 *
 * 用法：
 *   import { registerModal, openModal, closeModal } from "./focusManager.js";
 *   // 於 init 時登記本模組的關閉函式
 *   registerModal(document.getElementById("record-modal"), closeRecordModal);
 *   // 開啟 / 關閉時改用 openModal / closeModal（內部會移除 / 加上 hidden class）
 *   openModal(el, () => document.getElementById("f-date"));
 *   closeModal(el);
 */

// 開啟中的對話框元素，依開啟順序堆疊（最後一個 = 最上層）
const openStack = [];
// el -> closeFn（各模組自己的完整關閉邏輯，含狀態清理）
const closeRegistry = new Map();

// 預設第一個可聚焦元素選擇器
const FOCUSABLE_SELECTOR =
  "input:not([disabled]):not([type=hidden]), select:not([disabled]), textarea:not([disabled]), button:not([disabled]), [tabindex]:not([tabindex='-1'])";

/** 登記對話框的關閉函式，讓全域 Esc 能呼叫回該模組的完整關閉邏輯。 */
export function registerModal(el, closeFn) {
  if (el && typeof closeFn === "function") {
    closeRegistry.set(el, closeFn);
  }
}

/**
 * 開啟對話框：記錄開啟前的焦點、加入堆疊、移除 hidden、移動焦點。
 * @param {Element} el 對話框根元素（含 .hidden 的那個）
 * @param {Element|function|null} firstFocus 要聚焦的要素，或回傳該元素的函式
 */
export function openModal(el, firstFocus = null) {
  if (!el) return;
  const wasOpen = openStack.indexOf(el) !== -1;
  if (wasOpen) {
    // 已開啟：只把它移到最上層，不重複記錄「開啟前焦點」
    openStack.splice(openStack.indexOf(el), 1);
  } else {
    el._lastFocusedEl = document.activeElement;
  }
  openStack.push(el);
  el.classList.remove("hidden");
  if (!el.hasAttribute("tabindex")) el.setAttribute("tabindex", "-1");

  const target =
    (typeof firstFocus === "function" ? firstFocus() : firstFocus) ||
    el.querySelector(FOCUSABLE_SELECTOR) ||
    el;
  // 延到下一幀再聚焦，確保元素已真實可見
  requestAnimationFrame(() => {
    if (typeof target.focus === "function") target.focus();
  });
}

/**
 * 關閉對話框：移出堆疊、加上 hidden、把焦點還原回開啟前聚焦的元素。
 */
export function closeModal(el) {
  if (!el) return;
  const i = openStack.indexOf(el);
  if (i !== -1) openStack.splice(i, 1);
  el.classList.add("hidden");
  const prev = el._lastFocusedEl;
  if (i !== -1 && prev && document.contains(prev) && typeof prev.focus === "function") {
    prev.focus();
  }
  el._lastFocusedEl = null;
}

// 全域 Esc 與 Tab 焦點鎖定：只回應「最上層」開啟中的對話框
document.addEventListener("keydown", (e) => {
  if (openStack.length === 0) return;
  const top = openStack[openStack.length - 1];

  if (e.key === "Escape") {
    const closeFn = closeRegistry.get(top);
    if (typeof closeFn === "function") {
      closeFn();
    }
    return;
  }

  if (e.key === "Tab") {
    const focusables = Array.from(top.querySelectorAll(FOCUSABLE_SELECTOR)).filter(
      (el) => el.offsetParent !== null
    );
    if (!focusables.length) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (e.shiftKey) {
      if (document.activeElement === first || !top.contains(document.activeElement)) {
        e.preventDefault();
        last.focus();
      }
    } else {
      if (document.activeElement === last || !top.contains(document.activeElement)) {
        e.preventDefault();
        first.focus();
      }
    }
  }
});