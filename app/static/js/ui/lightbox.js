/**
 * 多張照片全螢幕檢視燈箱 (Lightbox Gallery)
 */

import { registerModal, openModal, closeModal } from "./focusManager.js";

let currentUrls = [];
let currentIndex = 0;
let currentCaption = "";

const modalEl = () => document.getElementById("lightbox-modal");
const imgEl = () => document.getElementById("lightbox-img");
const counterEl = () => document.getElementById("lightbox-counter");
const captionEl = () => document.getElementById("lightbox-caption");
const rawLinkEl = () => document.getElementById("lightbox-open-raw");
const thumbsEl = () => document.getElementById("lightbox-thumbs");
const prevBtn = () => document.getElementById("lightbox-prev");
const nextBtn = () => document.getElementById("lightbox-next");

function renderCurrentSlide() {
  if (!currentUrls.length) return;
  const url = currentUrls[currentIndex];
  imgEl().src = url;
  rawLinkEl().href = url;
  counterEl().textContent = `${currentIndex + 1} / ${currentUrls.length}`;
  captionEl().textContent = currentCaption;

  const showNav = currentUrls.length > 1;
  prevBtn().classList.toggle("hidden", !showNav);
  nextBtn().classList.toggle("hidden", !showNav);

  const container = thumbsEl();
  container.innerHTML = "";
  if (showNav) {
    currentUrls.forEach((u, idx) => {
      const thumb = document.createElement("img");
      thumb.src = u;
      thumb.className = `lightbox-thumb ${idx === currentIndex ? "active" : ""}`;
      thumb.alt = `縮圖 ${idx + 1}`;
      thumb.addEventListener("click", () => {
        currentIndex = idx;
        renderCurrentSlide();
      });
      container.appendChild(thumb);
    });
  }
}

export function openLightbox(urls, startIndex = 0, caption = "") {
  if (!urls || !urls.length) return;
  currentUrls = [...urls];
  currentIndex = Math.max(0, Math.min(startIndex, currentUrls.length - 1));
  currentCaption = caption;

  openModal(modalEl(), () => document.getElementById("lightbox-close"));
  renderCurrentSlide();
}

export function closeLightbox() {
  closeModal(modalEl());
  imgEl().src = "";
}

export function initLightbox() {
  // 登記焦點管理：開啟移焦點、Esc 關閉（由 focusManager 統一處理）、關閉還原焦點
  registerModal(modalEl(), closeLightbox);

  document.getElementById("lightbox-close")?.addEventListener("click", closeLightbox);

  prevBtn()?.addEventListener("click", () => {
    if (!currentUrls.length) return;
    currentIndex = (currentIndex - 1 + currentUrls.length) % currentUrls.length;
    renderCurrentSlide();
  });

  nextBtn()?.addEventListener("click", () => {
    if (!currentUrls.length) return;
    currentIndex = (currentIndex + 1) % currentUrls.length;
    renderCurrentSlide();
  });

  modalEl()?.addEventListener("click", (e) => {
    if (e.target === modalEl() || e.target.classList.contains("lightbox-stage")) {
      closeLightbox();
    }
  });

  document.addEventListener("keydown", (e) => {
    if (modalEl()?.classList.contains("hidden")) return;
    // Esc 關閉由 focusManager 統一處理（只關最上層）
    if (e.key === "ArrowLeft" && currentUrls.length > 1) {
      currentIndex = (currentIndex - 1 + currentUrls.length) % currentUrls.length;
      renderCurrentSlide();
    }
    if (e.key === "ArrowRight" && currentUrls.length > 1) {
      currentIndex = (currentIndex + 1) % currentUrls.length;
      renderCurrentSlide();
    }
  });
}

