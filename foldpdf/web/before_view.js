/* FoldPDF – how the pages looked before a step, such as a compression. Only the pictures of the pages are covered:
   the document, its history, saving and printing stay as they are. */
"use strict";

window.createBeforeView = function createBeforeView({ state, tabId, pageUrl, toast, onEnd }) {
  let shown = null;  // { tab, step, drawer, label }

  // The step before is known, and nothing else was done since.
  const possible = (step) => state.doc.has_document && state.doc.step === step &&
    (state.doc.history || []).some((entry) => entry.step === step && entry.index > 0);
  const fits = () => shown.tab === tabId() && possible(shown.step) && state.centerView === "reader" && state.activeDrawer === shown.drawer;

  function end() {
    if (!shown) return;
    shown = null;
    document.querySelectorAll(".before-view").forEach((el) => el.remove());
    onEnd();
  }

  function start(step, label) {
    if (!possible(step)) return false;
    shown = { tab: tabId(), step, drawer: state.activeDrawer, label };
    sync();
    return Boolean(shown);
  }

  // Called whenever the pages on screen, their size, the document or the panel may have changed.
  function sync() {
    if (!shown) return;
    if (!fits()) return end();
    const pages = new Map(state.doc.pages.map((page) => [page.uid, page]));
    for (const item of document.querySelectorAll("#reader-pages-stack .reader-page-item")) {
      const page = pages.get(item.dataset.uid), wrap = item.querySelector(".preview-canvas-wrap");
      if (!page || !wrap) continue;
      const scale = Math.min(3, Math.max(0.5, Math.ceil((wrap.clientWidth * window.devicePixelRatio / page.width) * 4) / 4));
      const source = `${pageUrl(page.uid, scale, page.rotation)}&before=${shown.step}`;
      let cover = wrap.querySelector(".before-view");
      if (cover?.dataset.source === source) continue;
      if (!cover) {
        cover = document.createElement("div");
        cover.className = "scan-preview before-view";
        cover.append(new Image(), document.createElement("span"));
        cover.firstChild.loading = "lazy";  // Long documents
        cover.firstChild.alt = cover.lastChild.textContent = shown.label;
        cover.firstChild.onerror = () => {
          if (!cover.isConnected) return;
          toast(`無法顯示${shown.label}的內容。`, "error");
          end();
        };
        wrap.append(cover);
      }
      cover.dataset.source = source;
      cover.firstChild.src = source;
    }
  }

  return { start, end, sync, possible, shown: () => Boolean(shown) };
};
