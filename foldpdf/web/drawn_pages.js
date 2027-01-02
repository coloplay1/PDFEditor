/* The page lists show pages as they will be saved. What is drawn on a page is not part of the document while it can
   still be changed, so the server draws the thumbnails of such pages once more. */
window.FoldPDFDrawnPages = function ({ state, Editor, token, tab }) {
  const made = new Map();  // Page id to { key, url }
  let timer = 0, running = false, again = false;

  // Page id to its pictures in the lists on screen. Looked up once for all pages: once for each takes seconds in a long document.
  function images() {
    const found = new Map();
    for (const img of document.querySelectorAll(".thumb-item[data-uid] .thumb-img-wrap img, .org-card[data-uid] .org-thumb img")) {
      if (!img.offsetParent) continue;
      const { uid } = img.closest("[data-uid]").dataset;
      if (found.has(uid)) found.get(uid).push(img);
      else found.set(uid, [img]);
    }
    return found;
  }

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
      const drawn = Editor()?.drawnByPage?.() || new Map(), doc = state.doc, pages = doc.pages || [], here = new Set(pages.map((page) => page.uid));
      for (const uid of [...made.keys()]) if (!here.has(uid)) forget(uid);
      let lists = images();
      for (const page of pages) {
        const items = drawn.get(page.page_number - 1), shown = lists.get(page.uid) || [];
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
          if (state.doc !== doc) {  // Changed or left meanwhile
            again = true;
            break;
          }
          lists = images();  // They may have been drawn anew.
        }
        (lists.get(page.uid) || []).forEach((img) => show(img, made.get(page.uid).url));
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
