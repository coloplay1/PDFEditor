/* The page lists show pages as they will be saved. What is drawn on a page is not part of the document while it can
   still be changed, so the server draws the thumbnails of such pages once more. */
window.FoldPDFDrawnPages = function ({ state, Editor, token, tab }) {
  const made = new Map();  // Page id to { key, url }
  let timer = 0, running = false, again = false;

  const images = (uid) => [...document.querySelectorAll(
    `.thumb-item[data-uid="${uid}"] .thumb-img-wrap img, .org-card[data-uid="${uid}"] .org-thumb img`)].filter((img) => img.offsetParent);

  function show(img, url) {
    const src = img.getAttribute("src");
    if (!src.startsWith("blob:")) img.dataset.plain = src;  // The lists set it anew when the size or the page changes.
    const next = url || img.dataset.plain;
    if (next && next !== src) img.setAttribute("src", next);
  }

  function forget(uid) {
    URL.revokeObjectURL(made.get(uid)?.url);
    made.delete(uid);
  }

  async function run() {
    if (running) {
      again = true;
      return;
    }
    running = true;
    try {
      const drawn = Editor()?.drawnByPage?.() || new Map(), pages = state.doc.pages || [], here = new Set(pages.map((page) => page.uid));
      for (const uid of [...made.keys()]) if (!here.has(uid)) forget(uid);
      for (const page of pages) {
        const items = drawn.get(page.page_number - 1), shown = images(page.uid);
        if (!items) {
          shown.forEach((img) => show(img));
          forget(page.uid);
          continue;
        }
        if (!shown.length) continue;
        const scale = Math.max(...shown.map((img) => Number(/scale=([\d.]+)/.exec(img.dataset.plain || img.getAttribute("src"))?.[1]) || 0.4));
        const key = JSON.stringify([page.rotation, scale, items], (name, value) => (name === "image_base64" ? value.length + value.slice(-60) : value));
        if (made.get(page.uid)?.key !== key) {
          const response = await fetch("/api/doc/page/drawn", { method: "POST",
            headers: { "Content-Type": "application/json", "X-FoldPDF-Token": token, "X-FoldPDF-Tab": tab() || "" },
            body: window.objectLayout.asBody({ uid: page.uid, scale, annotations: items }) });
          if (!response.ok) continue;
          const url = URL.createObjectURL(await response.blob());
          forget(page.uid);
          made.set(page.uid, { key, url });
        }
        images(page.uid).forEach((img) => show(img, made.get(page.uid).url));
      }
    } catch { /* The plain page stays. */ } finally {
      running = false;
      if (again) {
        again = false;
        sync();
      }
    }
  }

  function sync(now = false) {
    clearTimeout(timer);
    timer = setTimeout(run, now ? 0 : 400);
  }
  window.addEventListener("pointerup", () => sync());  // Something may have been moved.
  return { sync };
};
